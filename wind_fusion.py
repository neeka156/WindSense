#!/usr/bin/env python3
"""
Wind sensor fusion for the Penmanshiel turbines: one best estimate of each turbine's
wind speed from four independent sources, with an adaptive Kalman filter that learns
how much to trust each source and drops a source that starts to misbehave.

Usage
    python3 wind_fusion.py --data DATA_ALL --out results_fusion

Sources (all calibrated on 2019 to the turbine's reported wind speed)
    anem1      nacelle anemometer 1
    anem2      nacelle anemometer 2
    neighbour  median wind of the other turbines, mapped per 30-degree nacelle sector
    virtual    "virtual anemometer": the turbine's own power curve inverted (power -> wind);
               only defined in partial load (5-90% of rated power) in normal operation

Filter
    State: wind speed v (random walk). Each source is a noisy measurement of v.
    Starting noise of each source: three-cornered hat, i.e. least squares on
    var(z_i - z_j) = R_i + R_j over all pairs (robust variances, 2019 data).
    Adaptive version: each source is checked against the combined estimate of the other
    sources (leave-one-out, before any update). A source more than 3 sigma away is rejected
    for that step, and its noise R_i is re-estimated from that leave-one-out disagreement
    (6-hour forgetting), so a drifting or frozen sensor is outvoted, loses weight, and
    regains it once it agrees again. Fixed version: same filter, R fixed at the 2019 values.

Evaluation (2020 - mid 2021; no ground-truth wind exists, so three indirect tests)
    1. Synthetic sensor faults in 24 h windows: error each fault adds to each method's
       estimate (estimate with fault minus the same method without it).
    2. Power prediction: wind estimate -> 2019 power curve -> predicted power, compared
       with measured power. Uses the 3-source filter (no virtual anemometer) so power
       does not leak into its own prediction.
    3. Logged anemometer and icing episodes: how each source's trust changes.
"""
import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scada_pipeline as sp  # noqa: E402

TRAIN_END = pd.Timestamp("2020-01-01")
EXTRA = {"pf": "Power factor (cosphi)", "gb_rpm": "Gearbox speed (RPM)", "nacelle_pos": "Nacelle position (°)"}
SOURCES = ["anem1", "anem2", "neighbour", "virtual"]
SECTOR = 30
GATE = 9.0                  # chi-square(1) at 3 sigma
ALPHA = 1 / 36              # 6-hour forgetting for the adaptive noise estimate
WINDOW = 144                # 24-hour fault windows
INJECTIONS = 20             # per fault type per turbine
HEALTHY_MARGIN = pd.Timedelta(days=3)
SEED = 7
FAULTS = {
    "anem1 drift +2 m/s over 24 h": ("drift", ["anem1"]),
    "anem1 frozen": ("stuck", ["anem1"]),
    "anem1 reads 15% low": ("scale", ["anem1"]),
    "anem2 drift +2 m/s over 24 h": ("drift", ["anem2"]),
    "anem2 frozen": ("stuck", ["anem2"]),
    "anem2 reads 15% low": ("scale", ["anem2"]),
    "both anemometers iced (-30%)": ("ice", ["anem1", "anem2"]),
}


# ---------------------------------------------------------------- sources
def linfit(x, y):
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 200:
        return 0.0, 1.0
    b, a = np.polyfit(x[ok], y[ok], 1)
    return a, b


def build_sources(f, nbr_wind, train):
    """Return a DataFrame of calibrated sources and the 2019 power curve."""
    ref = f["wind"].values
    run = ((f["rotor_rpm"] > 3) & (f["state"] == "normal")).values
    m = train & run
    Z = pd.DataFrame(index=f.index)
    for name, col in (("anem1", "wind_s1"), ("anem2", "wind_s2")):
        a, b = linfit(f[col].values[m], ref[m])
        Z[name] = a + b * f[col].values
    sector = (f["nacelle_pos"] // SECTOR).values
    nb = np.full(len(f), np.nan)
    xa, xb = linfit(nbr_wind.values[m], ref[m])
    for s in range(360 // SECTOR):
        ms = m & (sector == s)
        a, b = linfit(nbr_wind.values[ms], ref[ms]) if ms.sum() >= 300 else (xa, xb)
        sel = sector == s
        nb[sel] = a + b * nbr_wind.values[sel]
    Z["neighbour"] = nb
    # power curve from 2019: median power per 0.5 m/s of reported wind, made monotone
    d = pd.DataFrame({"v": ref[m], "p": f["power"].values[m]}).dropna()
    d["bin"] = (d.v * 2).round() / 2
    g = d.groupby("bin").p.agg(["median", "size"])
    g = g[g["size"] >= 50]
    curve_v, curve_p = g.index.values.astype(float), np.maximum.accumulate(g["median"].values)
    lo, hi = 0.05 * sp.RATED_KW, 0.90 * sp.RATED_KW
    part = (curve_p > lo) & (curve_p < hi)
    pv, pp = curve_v[part], curve_p[part]
    keep = np.r_[True, np.diff(pp) > 1.0]  # strictly increasing so it can be inverted
    pv, pp = pv[keep], pp[keep]
    p = f["power"].values
    pitch = f[["pitch_a", "pitch_b", "pitch_c"]].mean(axis=1).values
    ok = run & (p > lo) & (p < hi) & (pitch < 5)
    Z["virtual"] = np.where(ok, np.interp(p, pp, pv), np.nan)
    return Z, (curve_v, curve_p)


def three_cornered_hat(Z, mask):
    """Each source's noise variance from robust variances of all pairwise differences."""
    names = list(Z.columns)
    rows, rhs = [], []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            dlt = (Z[names[i]] - Z[names[j]]).values[mask]
            dlt = dlt[np.isfinite(dlt)]
            if len(dlt) < 500:
                continue
            row = np.zeros(len(names)); row[i] = row[j] = 1
            rows.append(row)
            rhs.append((1.4826 * np.median(np.abs(dlt - np.median(dlt)))) ** 2)
    R = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)[0]
    return np.maximum(R, 0.005)


# ---------------------------------------------------------------- filter
def kalman(Z, q, R0, adaptive, start=None):
    """Scalar Kalman filter over sources. Returns estimate, trust weights and the per-step state."""
    n, k = Z.shape
    est = np.full(n, np.nan)
    W = np.full((n, k), np.nan)
    Rs = np.full((n, k), np.nan)
    Ps = np.full(n, np.nan)
    if start is None:
        x, P, R = np.nan, 1.0, R0.copy()
    else:
        x, P, R = start[0], start[1], start[2].copy()
    for t in range(n):
        z = Z[t]
        avail = np.isfinite(z)
        if not avail.any():
            P += q
            if P > 25:
                x = np.nan
            Ps[t] = P
            Rs[t] = R
            continue
        if not np.isfinite(x):
            x, P = float(np.nanmedian(z)), 1.0
        P += q
        idx = np.where(avail)[0]
        accept = np.ones(k, bool)
        if adaptive and len(idx) >= 2:
            # Leave-one-out consistency: test each source against the combined estimate of the
            # others (before any update), so one bad sensor is outvoted instead of pulling the state.
            Rcur = R.copy()
            for i in idx:
                o = idx[idx != i]
                wo = 1 / Rcur[o]
                xo = float(np.sum(wo * z[o]) / wo.sum())
                vo = 1 / wo.sum()
                e2 = (z[i] - xo) ** 2
                if e2 / (Rcur[i] + vo) > GATE:
                    accept[i] = False
                # cap one sample's influence: a single spike is rejected but cannot wreck trust for
                # hours; a persistent fault still raises R about 20% per step (2x in ~40 min)
                e2 = min(e2, GATE * (Rcur[i] + vo))
                R[i] = min(max((1 - ALPHA) * R[i] + ALPHA * (e2 - vo), 0.5 * R0[i]), 400 * R0[i])
        used = np.zeros(k, bool)
        for i in idx:
            if not accept[i]:
                continue
            S = P + R[i]
            K = P / S
            x += K * (z[i] - x)
            P *= 1 - K
            used[i] = True
        est[t], Ps[t], Rs[t] = x, P, R
        w = np.where(used, 1 / R, 0.0)
        W[t] = w / w.sum() if w.sum() > 0 else 0.0
    return est, W, (Ps, Rs)


# ---------------------------------------------------------------- per turbine
def inject(Z, kind, cols, s0):
    Zf = Z.copy()
    ramp = np.linspace(0, 1, WINDOW)
    for c in cols:
        seg = Zf[c].values[s0:s0 + WINDOW].copy()
        if kind == "drift":
            seg = seg + 2.0 * ramp
        elif kind == "stuck":
            first = seg[np.isfinite(seg)]
            seg[:] = first[0] if len(first) else np.nan
        elif kind == "scale":
            seg = seg * 0.85
        elif kind == "ice":
            seg = seg * (1 - 0.3 * np.minimum(1, 2 * ramp))
        Zf.iloc[s0:s0 + WINDOW, Zf.columns.get_loc(c)] = seg
    return Zf


def turbine_job(t, f, nbr_wind, healthy, status_t):
    rng = np.random.default_rng(SEED + int(t))
    train = (f.index < TRAIN_END) & (f["state"] == "normal").values
    Z, (cv, cp) = build_sources(f, nbr_wind, train)
    run = ((f["rotor_rpm"] > 3) & (f["state"] == "normal")).values
    mask = train & run
    R0 = three_cornered_hat(Z, mask)
    dz = np.diff(f["wind"].values)[mask[1:]]
    dz = dz[np.isfinite(dz)]
    q = max((1.4826 * np.median(np.abs(dz))) ** 2 - 2 * R0[:2].mean(), 0.05)

    out = {"turbine": t, "R0": dict(zip(SOURCES, R0)), "q": q}
    Zv = Z[SOURCES].values
    ad_est, ad_W, (ad_P, ad_R) = kalman(Zv, q, R0, True)
    fx_est, _, (fx_P, fx_R) = kalman(Zv, q, R0, False)
    # 3-source filter for the power test (no virtual anemometer -> no leakage)
    Z3 = Z[SOURCES[:3]].values
    R03 = three_cornered_hat(Z[SOURCES[:3]], mask)
    ad3, _, _ = kalman(Z3, q, R03, True)
    fx3, _, _ = kalman(Z3, q, R03, False)

    # 2. power prediction on 2020-21 normal partial-load operation
    test = (f.index >= TRAIN_END) & run & (f["power"].values > 0.05 * sp.RATED_KW) & (f["power"].values < 0.95 * sp.RATED_KW)
    cands = {"reported wind": f["wind"].values, "anemometer 1": Z["anem1"].values, "anemometer 2": Z["anem2"].values,
             "neighbours only": Z["neighbour"].values, "fused, fixed trust": fx3, "fused, adaptive trust": ad3}
    common = test.copy()
    for v in cands.values():
        common &= np.isfinite(v)
    p = f["power"].values
    out["power_rmse"] = {k: float(np.sqrt(np.mean((np.interp(v[common], cv, cp) - p[common]) ** 2))) for k, v in cands.items()}
    out["power_n"] = int(common.sum())

    # 1. synthetic faults
    starts = np.where((f.index >= TRAIN_END) & healthy.values)[0]
    starts = starts[(starts > 10) & (starts < len(f) - WINDOW)]
    share = pd.Series(run.astype(float)).rolling(WINDOW).mean().shift(-WINDOW + 1).values
    starts = starts[share[starts] >= 0.6]
    inj = []
    naive_clean = np.nanmean(Z[["anem1", "anem2"]].values, axis=1)
    for fault, (kind, cols) in FAULTS.items():
        for s0 in rng.choice(starts, size=min(INJECTIONS, len(starts)), replace=False):
            Zf = inject(Z, kind, cols, s0)
            sl = slice(s0, s0 + WINDOW)
            seg = Zf[SOURCES].values[sl]
            a_est, a_W, _ = kalman(seg, q, R0, True, start=(ad_est[s0 - 1], ad_P[s0 - 1], ad_R[s0 - 1]))
            f_est, _, _ = kalman(seg, q, R0, False, start=(fx_est[s0 - 1], fx_P[s0 - 1], fx_R[s0 - 1]))
            naive = np.nanmean(Zf[["anem1", "anem2"]].values[sl], axis=1)
            r = run[sl]

            def err(a, b):
                d = (a - b)[r]
                d = d[np.isfinite(d)]
                return float(np.sqrt(np.mean(d ** 2))) if len(d) else np.nan
            row = {"turbine": t, "fault": fault, "start": f.index[s0],
                   "naive mean of anemometers": err(naive, naive_clean[sl]),
                   "fused, fixed trust": err(f_est, fx_est[sl]),
                   "fused, adaptive trust": err(a_est, ad_est[sl])}
            i = SOURCES.index(cols[0])
            w = a_W[:, i]
            low = np.where(np.isfinite(w) & (w < 0.1))[0]
            row["hours_until_faulty_source_below_10pct"] = low[0] / 6 if len(low) else np.nan
            row["faulty_source_mean_weight"] = float(np.nanmean(w))
            inj.append(row)
    out["injections"] = inj

    # 3. logged anemometer / icing episodes in 2020-21
    st = status_t[(status_t.start >= TRAIN_END) & status_t.status.isin(["Stop", "Warning"])]
    ev = st[st.message.astype(str).str.contains("anemometer|Icing", case=False, regex=True)].sort_values("start")
    ev = ev[ev.start.diff().fillna(pd.Timedelta(days=99)) > pd.Timedelta(hours=12)]
    base_w = np.nanmean(ad_W[(f.index >= TRAIN_END) & healthy.values], axis=0)
    eps = []
    for r in ev.itertuples():
        m = (f.index >= r.start - pd.Timedelta(hours=2)) & (f.index <= r.start + pd.Timedelta(hours=10))
        if np.isfinite(ad_W[m]).any(axis=1).sum() < 6:
            continue
        w = np.nanmean(ad_W[m], axis=0)
        eps.append({"turbine": t, "start": r.start, "message": r.message, "samples_with_estimate": int(np.isfinite(ad_est[m]).sum()),
                    **{f"weight_{s}": w[j] for j, s in enumerate(SOURCES)},
                    **{f"baseline_weight_{s}": base_w[j] for j, s in enumerate(SOURCES)}})
    out["episodes"] = eps
    out["base_weights"] = dict(zip(SOURCES, base_w))
    out["series"] = pd.DataFrame({**{s: Z[s].values for s in SOURCES}, "reported": f["wind"].values, "fused": ad_est,
                                  **{f"w_{s}": ad_W[:, j] for j, s in enumerate(SOURCES)}}, index=f.index).astype("float32")
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="results_fusion")
    ap.add_argument("--cache", default="results_arr/cache", help="reuses the cache built by arr_scada.py")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore")
    sp.SIGNALS.update(EXTRA)
    print("1/4 Loading")
    frames, status = sp.load_all(a.data, a.cache)
    for t in frames:
        frames[t] = sp.attribute(frames[t], status[t])
    turbines = list(frames)
    idx = frames[turbines[0]].index
    for t in turbines[1:]:
        idx = idx.union(frames[t].index)
    frames = {t: f.reindex(idx) for t, f in frames.items()}
    wind = pd.DataFrame({t: f["wind"] for t, f in frames.items()})

    print("2/4 Fusing (parallel)")
    jobs = []
    for t in turbines:
        st = status[t]
        bad = st[(st.status == "Stop") & st.cause.isin(["stop_fault", "stop_sensor"])]
        h = np.ones(len(idx), bool)
        for s0 in bad.start:
            h &= ~((idx >= s0 - HEALTHY_MARGIN) & (idx <= s0 + HEALTHY_MARGIN))
        healthy = pd.Series(h & (frames[t]["state"] == "normal").values, index=idx)
        others = [o for o in turbines if o != t]
        nbr = wind[others].median(axis=1).where(wind[others].notna().sum(axis=1) >= 3)
        jobs.append(delayed(turbine_job)(t, frames[t], nbr, healthy, st))
    res = Parallel(n_jobs=-1)(jobs)

    print("3/4 Summaries")
    noise = pd.DataFrame([{"turbine": r["turbine"], **{s: np.sqrt(v) for s, v in r["R0"].items()}, "q_sd": np.sqrt(r["q"])} for r in res])
    noise.to_csv(out / "source_noise_sd.csv", index=False)
    power = pd.DataFrame([{"turbine": r["turbine"], "n": r["power_n"], **r["power_rmse"]} for r in res])
    power.to_csv(out / "power_prediction_rmse.csv", index=False)
    inj = pd.DataFrame([row for r in res for row in r["injections"]])
    inj.to_csv(out / "fault_injections.csv", index=False)
    eps = pd.DataFrame([row for r in res for row in r["episodes"]])
    eps.to_csv(out / "logged_episodes.csv", index=False)
    weights = pd.DataFrame([{"turbine": r["turbine"], **r["base_weights"]} for r in res])
    weights.to_csv(out / "typical_trust_weights.csv", index=False)
    # 2-hour means of every source, the fused estimate and the trust weights, for the WindSense console
    series = pd.concat({r["turbine"]: r["series"].resample("2h").mean() for r in res}, names=["turbine", "time"])
    series.to_csv(out / "fusion_series_2h.csv.gz", float_format="%.4g")

    methods = ["naive mean of anemometers", "fused, fixed trust", "fused, adaptive trust"]
    inj_tab = inj.groupby("fault")[methods + ["hours_until_faulty_source_below_10pct", "faulty_source_mean_weight"]].median()
    pow_tab = power.drop(columns=["turbine", "n"]).median().rename("median RMSE (kW)").to_frame()

    print("4/4 Figures and report")
    figures(inj, methods, res, eps, out)
    lines = ["# Wind sensor fusion\n",
             f"Turbines {', '.join(turbines)}. Sources calibrated and noise estimated on 2019; tested on 2020 to mid 2021.\n",
             "## Source noise (three-cornered hat, median sd across turbines, m/s)\n", sp.markdown_table(noise.drop(columns="turbine").median().rename("sd").to_frame().reset_index(), 10),
             "## Typical trust weights in healthy 2020-21 operation (median across turbines)\n", sp.markdown_table(weights.drop(columns="turbine").median().rename("weight").to_frame().reset_index(), 10),
             "## Synthetic sensor faults: extra error each fault adds (median RMSE over 24 h, m/s)\n", sp.markdown_table(inj_tab.reset_index(), 10),
             "## Power prediction from each wind estimate (2020-21, partial load)\n", sp.markdown_table(pow_tab.reset_index(), 10),
             "## Logged anemometer and icing episodes (mean trust, 2 h before to 10 h after)\n",
             sp.markdown_table(eps.groupby("message")[[c for c in eps if c.startswith("weight_")]].mean().assign(n=eps.groupby("message").size()).reset_index() if not eps.empty else eps, 20)]
    (out / "fusion_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Done. See {out / 'fusion_report.md'}")


def figures(inj, methods, res, eps, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"figure.facecolor": sp.SURFACE, "axes.facecolor": sp.SURFACE, "text.color": sp.INK, "axes.labelcolor": sp.MUTED,
                         "xtick.color": sp.MUTED, "ytick.color": sp.MUTED, "axes.edgecolor": sp.GRID, "axes.grid": True, "grid.color": sp.GRID,
                         "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
                         "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False})
    # fault robustness
    tab = inj.groupby("fault")[methods].median()
    fig, ax = plt.subplots(figsize=(10, 5.2))
    y = np.arange(len(tab))
    for i, m in enumerate(methods):
        bars = ax.barh(y + (i - 1) * 0.26, tab[m], 0.24, color=sp.SERIES[i], label=m)
        ax.bar_label(bars, fmt="%.2f", fontsize=8, padding=2, color=sp.INK)
    ax.set_yticks(y, tab.index)
    ax.invert_yaxis()
    ax.set_xlabel("Error added by the fault (median RMSE over 24 h, m/s)")
    ax.set_title("How much a faulty sensor corrupts the wind estimate")
    ax.grid(axis="y", visible=False)
    ax.set_axisbelow(True)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=3)
    fig.tight_layout(); fig.savefig(out / "fault_robustness.png", dpi=150); plt.close(fig)
    # case study: the logged episode where anemometer trust fell most
    if eps.empty:
        return
    e = eps.assign(drop=(eps.baseline_weight_anem1 + eps.baseline_weight_anem2) - (eps.weight_anem1 + eps.weight_anem2))
    e = e[e.samples_with_estimate >= 30].sort_values("drop", ascending=False)
    if e.empty:
        return
    pick = e.iloc[0]
    s = next(r["series"] for r in res if r["turbine"] == pick.turbine)
    w = s[(s.index >= pick.start - pd.Timedelta(hours=12)) & (s.index <= pick.start + pd.Timedelta(hours=24))]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 6.2), sharex=True, gridspec_kw={"height_ratios": [3, 2]})
    for i, src in enumerate(["anem1", "anem2", "neighbour", "virtual"]):
        a1.plot(w.index, w[src], color=sp.SERIES[i], lw=1.4, label=src.replace("anem", "anemometer "))
    a1.plot(w.index, w["fused"], color=sp.INK, lw=2.2, label="fused estimate")
    a1.axvline(pick.start, color=sp.MUTED, lw=1, ls="--")
    a1.set_ylabel("Wind speed (m/s)")
    a1.set_title(f"Turbine {pick.turbine}: \"{pick.message}\" logged {pick.start:%d %b %Y %H:%M}")
    a1.legend(ncol=5, loc="upper left", fontsize=9)
    a1.grid(axis="x", visible=False)
    for i, src in enumerate(["anem1", "anem2", "neighbour", "virtual"]):
        a2.plot(w.index, w[f"w_{src}"], color=sp.SERIES[i], lw=1.6)
    a2.axvline(pick.start, color=sp.MUTED, lw=1, ls="--")
    a2.set_ylabel("Trust weight"); a2.set_ylim(-0.02, 1.02)
    a2.grid(axis="x", visible=False)
    fig.autofmt_xdate(); fig.tight_layout(); fig.savefig(out / "case_study.png", dpi=150); plt.close(fig)


if __name__ == "__main__":
    main()
