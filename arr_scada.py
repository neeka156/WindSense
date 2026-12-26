#!/usr/bin/env python3
"""
Analytical-redundancy residuals + CUSUM on the full Penmanshiel SCADA set.

Implements the next steps listed in PROGRESS.md:
    1. train on a full healthy year (2019) on all 14 turbines,
    2. add neighbour-turbine residuals,
    3. validate against the Status event logs (2020 - mid 2021).

Usage
    python3 arr_scada.py --data DATA_ALL --out results_arr

Residuals (each fitted per turbine on 2019 normal operation)
    speed_ratio   generator rpm vs rotor rpm               (gearbox ratio)
    speed_dup     generator rpm vs gearbox-speed sensor     (duplicate speed sensors)
    pitch_ab/ac/bc   blade pitch angles against each other
    power_elec    active power vs mean(V) * mean(I)  (power factor omitted: its sign flips)
    current_12/13 phase currents against each other
    wind_dup      anemometer 1 vs anemometer 2
    wind_nbr      wind speed vs median of the other turbines, per 30-degree nacelle sector
    power_nbr     power vs median power of the other running turbines, per sector

Detector: two-sided CUSUM on robust z-scores (k = 0.5, z clipped to +-6, reset at gaps).
Departures from the paper, both needed on a year of real SCADA:
    * each residual has its own trailing 7-day median subtracted (past data only, so it works online);
      slow healthy drift otherwise accumulates in the CUSUM and pushes thresholds out of reach.
      The cost: faults that develop over many days are partly absorbed.
    * the z-score scale is max(1.4826*MAD, central-95%-range / 3.92), because quantised signals such as
      pitch differences have a MAD near zero.
Threshold h per turbine and residual = 99th percentile of the CUSUM statistic in 2019,
so the false-positive rate (FPR) is fixed in training and measured out of sample.

Evaluation
    * FPR on 2020-21 periods with no fault or sensor stop within 3 days
    * synthetic 12-hour faults injected into 2020-21 (recall, event detection, delay, signature)
    * real logged anemometer, pitch-measurement and speed-sensor events (hit rate vs random windows)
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
K, Z_CLIP, H_QUANTILE = 0.5, 6.0, 0.99
SECTOR_DEG = 30
WINDOW = 72                 # 12 h of 10-min samples
INJECTIONS = 15             # per fault type, per turbine
HEALTHY_MARGIN = pd.Timedelta(days=3)
BASELINE = 7 * 144          # trailing window for the adaptive baseline (7 days of 10-min samples)
SEED = 42
EXTRA = {"pf": "Power factor (cosphi)", "gb_rpm": "Gearbox speed (RPM)", "nacelle_pos": "Nacelle position (°)"}
RESIDUALS = ["speed_ratio", "speed_dup", "pitch_ab", "pitch_ac", "pitch_bc", "power_elec",
             "current_12", "current_13", "wind_dup", "wind_nbr", "power_nbr"]
FAULTS = {  # name: (columns, how)
    "pitch_A_stuck": (["pitch_a"], "stuck"),
    "gen_speed_x0.95": (["gen_rpm"], 0.95),
    "power_x1.10": (["power"], 1.10),
    "anemometer1_x0.90": (["wind_s1", "wind"], 0.90),
    "current_L1_x1.10": (["i_l1"], 1.10),
}
LOGGED = {  # logged message pattern: residuals that should react
    "anemometer": ("anemometer", ["wind_dup", "wind_nbr"]),
    "pitch_measurement": ("Pitch measuring system|Set point><actual value axis|Pitch current asymmetry|Limit switch error 95",
                          ["pitch_ab", "pitch_ac", "pitch_bc"]),
    "speed_sensor": ("Implausible gear speed", ["speed_ratio", "speed_dup"]),
}


# ---------------------------------------------------------------- residual definitions
def make_xy(f, nbr):
    """name -> (y, x, condition, sector). Purely element-wise, so slices give the same values."""
    run = f["rotor_rpm"] > 3
    gen = f["power"] > 50
    sector = (f["nacelle_pos"] // SECTOR_DEG).where(f["nacelle_pos"].notna())
    v = f[["v_l1", "v_l2", "v_l3"]].mean(axis=1)
    i = f[["i_l1", "i_l2", "i_l3"]].mean(axis=1)
    return {
        "speed_ratio": (f["gen_rpm"], f["rotor_rpm"], run, None),
        "speed_dup": (f["gen_rpm"], f["gb_rpm"], run, None),
        "pitch_ab": (f["pitch_a"], f["pitch_b"], run, None),
        "pitch_ac": (f["pitch_a"], f["pitch_c"], run, None),
        "pitch_bc": (f["pitch_b"], f["pitch_c"], run, None),
        # not V*I*pf: the power-factor sign flips with reactive-power direction during the year
        "power_elec": (f["power"], v * i, gen, None),
        "current_12": (f["i_l1"], f["i_l2"], gen, None),
        "current_13": (f["i_l1"], f["i_l3"], gen, None),
        "wind_dup": (f["wind_s1"], f["wind_s2"], run, None),
        "wind_nbr": (f["wind"], nbr["wind"], run & nbr["wind"].notna(), sector),
        "power_nbr": (f["power"], nbr["power"], run & nbr["power"].notna(), sector),
    }


def fit_line(x, y):
    keep = np.isfinite(x) & np.isfinite(y)
    x, y = x[keep], y[keep]
    if len(x) < 200:
        return np.nan, np.nan
    if np.ptp(x) == 0:  # constant input: fall back to a pure offset
        return float(np.median(y - x)), 1.0
    for _ in range(2):  # least squares, then refit without gross outliers
        b, a = np.polyfit(x, y, 1)
        r = y - (a + b * x)
        mad = 1.4826 * np.median(np.abs(r - np.median(r))) + 1e-9
        ok = np.abs(r - np.median(r)) < 4 * mad
        x, y = x[ok], y[ok]
    return a, b


def fit_map(x, y):
    """Binned median curve, for the non-linear power-vs-neighbour relation."""
    keep = np.isfinite(x) & np.isfinite(y)
    d = pd.DataFrame({"x": x[keep], "y": y[keep]})
    d["bin"] = (d.x / 50).round() * 50
    g = d.groupby("bin").y.agg(["median", "size"])
    g = g[g["size"] >= 30]
    return (g.index.values.astype(float), g["median"].values) if len(g) >= 5 else None


def fit_all(xy, train):
    params = {}
    for name, (y, x, cond, sector) in xy.items():
        m = (train & cond.fillna(False)).values
        if name == "power_nbr" or name == "wind_nbr":
            p = {}
            fitter = fit_map if name == "power_nbr" else (lambda xx, yy: fit_line(xx, yy))
            glob_fit = fitter(x.values[m], y.values[m])
            for s in range(360 // SECTOR_DEG):
                ms = m & (sector.values == s)
                p[s] = fitter(x.values[ms], y.values[ms]) if ms.sum() >= 300 else glob_fit
            params[name] = (p, glob_fit)
        else:
            params[name] = fit_line(x.values[m], y.values[m])
    return params


def predict(name, param, x, sector):
    if name in ("wind_nbr", "power_nbr"):
        per, glob_fit = param
        out = np.full(len(x), np.nan)
        sec = sector.values
        for s in range(360 // SECTOR_DEG):
            ms = sec == s
            p = per.get(s, glob_fit)
            if p is None or not ms.any():
                continue
            out[ms] = np.interp(x.values[ms], *p) if name == "power_nbr" else p[0] + p[1] * x.values[ms]
        return out
    a, b = param
    return a + b * x.values


def residuals(xy, params):
    return {n: pd.Series(np.where(cond.fillna(False).values, y.values - predict(n, params[n], x, sector), np.nan), index=y.index)
            for n, (y, x, cond, sector) in xy.items()}


def cusum_from(z, sp_, sn):
    """Two-sided CUSUM statistic max(S+, S-) from a given state; resets to zero across missing values."""
    out = np.full(len(z), np.nan)
    for i, v in enumerate(z):
        if v != v:
            sp_ = sn = 0.0
            continue
        sp_ = max(0.0, sp_ + v - K)
        sn = max(0.0, sn - v - K)
        out[i] = max(sp_, sn)
    return out


def split_cusum(z):
    """Also return S+ and S- separately, needed to restart from a clean state during injection."""
    n = len(z)
    pos, neg = np.zeros(n), np.zeros(n)
    sp_, sn = 0.0, 0.0
    for i, v in enumerate(z):
        if v != v:
            sp_ = sn = 0.0
        else:
            sp_ = max(0.0, sp_ + v - K)
            sn = max(0.0, sn - v - K)
        pos[i], neg[i] = sp_, sn
    return pos, neg


# ---------------------------------------------------------------- per-turbine work
def turbine_job(t, f, nbr, healthy):
    rng = np.random.default_rng(SEED + int(t))
    train = pd.Series(f.index < TRAIN_END, index=f.index) & (f["state"] == "normal")
    xy = make_xy(f, nbr)
    params = fit_all(xy, train)
    res = residuals(xy, params)
    scale, stat, alarm, pos_neg, fit_rows = {}, {}, {}, {}, []
    trend = {}
    for n, r in res.items():
        trend[n] = r.rolling(BASELINE, min_periods=144).median().shift(1)
        r = r - trend[n]
        base = r[train.values].dropna()
        if len(base) < 500:
            continue
        med = float(base.median())
        q = np.quantile(base, [0.025, 0.975])
        sc = max(1.4826 * float(np.median(np.abs(base - med))), (q[1] - q[0]) / 3.92, 1e-6)
        z = ((r - med) / sc).clip(-Z_CLIP, Z_CLIP).values
        pos, neg = split_cusum(z)
        c = np.where(np.isnan(z), np.nan, np.maximum(pos, neg))
        h = float(np.nanquantile(c[train.values & ~np.isnan(c)], H_QUANTILE))
        scale[n], stat[n], pos_neg[n] = (med, sc, h), c, (pos, neg)
        alarm[n] = np.where(np.isnan(c), False, c > h)
        y, x, cond, sector = xy[n]
        # R² uses the raw relation, before the adaptive baseline is removed
        for period, m in (("2019 train", train.values), ("2020-21 test", (f.index >= TRAIN_END) & (f["state"] == "normal").values)):
            mm = m & cond.fillna(False).values & np.isfinite(y.values)
            if mm.sum() > 100:
                pred = predict(n, params[n], x, sector)[mm]
                ss = np.nansum((y.values[mm] - np.nanmean(y.values[mm])) ** 2)
                fit_rows.append({"turbine": t, "residual": n, "period": period, "r2": 1 - np.nansum((y.values[mm] - pred) ** 2) / ss})
    al = pd.DataFrame(alarm, index=f.index)
    # false-positive rate on presumed-healthy 2020-21
    hv = healthy.values & (f.index >= TRAIN_END)
    fpr = {n: float(al[n].values[hv & ~np.isnan(stat[n])].mean()) for n in al}
    defined = pd.DataFrame({n: ~np.isnan(stat[n]) for n in al}, index=f.index)
    running = (f["rotor_rpm"] > 3).values
    fpr["any"] = float(al.values[hv & running].any(axis=1).mean())

    # synthetic faults
    inj = []
    starts = np.where((f.index >= TRAIN_END) & healthy.values)[0]
    starts = starts[starts < len(f) - WINDOW]
    run_share = pd.Series(running.astype(float)).rolling(WINDOW).mean().shift(-WINDOW + 1).values
    starts = starts[run_share[starts] >= 0.6]
    for fault, (cols, how) in FAULTS.items():
        for s0 in rng.choice(starts, size=min(INJECTIONS, len(starts)), replace=False):
            seg = f.iloc[s0:s0 + WINDOW].copy()
            for c in cols:
                seg[c] = seg[c].iloc[0] if how == "stuck" else seg[c] * how
            xy_s = make_xy(seg, nbr.iloc[s0:s0 + WINDOW])
            r_s = residuals(xy_s, params)
            fired = np.zeros(WINDOW, bool)
            row = {"turbine": t, "fault": fault, "start": f.index[s0]}
            for n in scale:
                med, sc, h = scale[n]
                z = ((r_s[n] - trend[n].iloc[s0:s0 + WINDOW].values - med) / sc).clip(-Z_CLIP, Z_CLIP).values
                p0, n0 = (pos_neg[n][0][s0 - 1], pos_neg[n][1][s0 - 1]) if s0 > 0 else (0.0, 0.0)
                c = cusum_from(z, p0, n0)
                a = np.where(np.isnan(c), False, c > h)
                row[f"share_{n}"] = a.mean()
                fired |= a
            ok = running[s0:s0 + WINDOW]
            row["recall"] = fired[ok].mean() if ok.any() else np.nan
            row["detected"] = bool(fired.any())
            row["delay_h"] = np.argmax(fired) / 6 if fired.any() else np.nan
            row["alarm_before_injection"] = bool(al.values[max(0, s0 - 6):s0].any())
            inj.append(row)
    return t, al, defined, fpr, inj, fit_rows


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="results_arr")
    a = ap.parse_args()
    out = Path(a.out)
    (out / "cache").mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore")

    sp.SIGNALS.update(EXTRA)  # three extra columns the main pipeline does not load
    print("1/5 Loading")
    frames, status = sp.load_all(a.data, out / "cache")
    if len(frames) < 3:
        raise SystemExit("Neighbour residuals need at least 3 turbines.")
    print("2/5 Labelling operating states")
    for t in frames:
        frames[t] = sp.attribute(frames[t], status[t])
    turbines = list(frames)
    idx = frames[turbines[0]].index
    for t in turbines[1:]:
        idx = idx.union(frames[t].index)
    frames = {t: f.reindex(idx) for t, f in frames.items()}
    wind = pd.DataFrame({t: f["wind"] for t, f in frames.items()})
    power = pd.DataFrame({t: f["power"].where(f["rotor_rpm"] > 3) for t, f in frames.items()})

    healthy = {}
    for t in turbines:
        st = status[t]
        bad = st[(st.status == "Stop") & st.cause.isin(["stop_fault", "stop_sensor"])]
        h = np.ones(len(idx), bool)
        for s0 in bad.start:
            h &= ~((idx >= s0 - HEALTHY_MARGIN) & (idx <= s0 + HEALTHY_MARGIN))
        healthy[t] = pd.Series(h & (frames[t]["state"] == "normal").values, index=idx)

    print("3/5 Fitting residuals, CUSUM and fault injection (parallel)")
    jobs = []
    for t in turbines:
        others = [o for o in turbines if o != t]
        nbr = pd.DataFrame({"wind": wind[others].median(axis=1).where(wind[others].notna().sum(axis=1) >= 3),
                            "power": power[others].median(axis=1).where(power[others].notna().sum(axis=1) >= 3)})
        jobs.append(delayed(turbine_job)(t, frames[t], nbr, healthy[t]))
    results = Parallel(n_jobs=-1)(jobs)

    alarms, defined, fprs, inj, fits = {}, {}, [], [], []
    for t, al, df_, fpr, rows, fr in results:
        alarms[t], defined[t] = al, df_
        fprs.append({"turbine": t, **fpr})
        inj += rows
        fits += fr
    fit = pd.DataFrame(fits)
    fit.to_csv(out / "relation_fit.csv", index=False)
    fpr = pd.DataFrame(fprs)
    fpr.to_csv(out / "false_positive_rate.csv", index=False)
    inj = pd.DataFrame(inj)
    inj.to_csv(out / "injections.csv", index=False)
    # alarm periods (runs of CUSUM above threshold), for the WindSense console
    periods = []
    for t in turbines:
        for n in alarms[t]:
            d = np.diff(np.r_[0, alarms[t][n].values.astype(np.int8), 0])
            for i, j in zip(np.where(d == 1)[0], np.where(d == -1)[0]):
                periods.append({"turbine": t, "residual": n, "start": idx[i], "end": idx[j - 1] + pd.Timedelta(minutes=10)})
    pd.DataFrame(periods).to_csv(out / "alarm_periods.csv", index=False)

    print("4/5 Real logged events")
    rng = np.random.default_rng(SEED)
    ev_rows = []
    for t in turbines:
        st = status[t]
        st = st[(st.start >= TRAIN_END) & st.status.isin(["Stop", "Warning"])]
        al, df_ = alarms[t], defined[t]
        healthy_idx = np.where(healthy[t].values)[0]
        for group, (pattern, res_names) in LOGGED.items():
            res_names = [r for r in res_names if r in al]
            if not res_names:
                continue
            e = st[st.message.astype(str).str.contains(pattern, regex=True)].sort_values("start")
            e = e[e.start.diff().fillna(pd.Timedelta(days=99)) > pd.Timedelta(hours=6)]  # one per episode
            for r in e.itertuples():
                lo, hi = r.start - pd.Timedelta(hours=6), r.start + pd.Timedelta(hours=2)
                m = (idx >= lo) & (idx <= hi)
                cover = df_.loc[m, res_names].any(axis=1).mean() if m.any() else 0
                hit = bool(al.loc[m, res_names].values.any())
                first = al.loc[m, res_names].any(axis=1)
                lead = (r.start - first[first].index[0]).total_seconds() / 3600 if hit else np.nan
                # base rate: same-length windows at random presumed-healthy times on the same turbine
                rnd = rng.choice(healthy_idx, size=50) if len(healthy_idx) else []
                base = np.mean([al.iloc[i:i + 48][res_names].values.any() for i in rnd]) if len(rnd) else np.nan
                ev_rows.append({"turbine": t, "group": group, "message": r.message, "status": r.status, "start": r.start,
                                "residual_data_share": cover, "detected": hit, "lead_h": lead, "random_window_rate": base})
    ev = pd.DataFrame(ev_rows)
    ev.to_csv(out / "real_event_validation.csv", index=False)

    print("5/5 Summaries")
    fault_tab = inj.groupby("fault").agg(trials=("turbine", "size"), event_detected=("detected", "mean"),
                                         sample_recall=("recall", "mean"), median_delay_h=("delay_h", "median"),
                                         already_alarming_before=("alarm_before_injection", "mean")).reset_index()
    signature = inj.groupby("fault")[[c for c in inj if c.startswith("share_")]].mean()
    signature.columns = [c.replace("share_", "") for c in signature.columns]
    signature.to_csv(out / "signature_matrix.csv")
    fault_tab.to_csv(out / "injection_summary.csv", index=False)
    real_tab = pd.DataFrame()
    if not ev.empty:
        with_data = ev[ev.residual_data_share > 0.3]
        real_tab = ev.groupby("group").agg(episodes=("turbine", "size"), turbines=("turbine", "nunique")).join(
            with_data.groupby("group").agg(with_data=("turbine", "size"), detected=("detected", "mean"),
                                           random_rate=("random_window_rate", "mean"),
                                           median_lead_h=("lead_h", "median"))).reset_index()
        real_tab["lift"] = real_tab.detected / real_tab.random_rate
        real_tab.to_csv(out / "real_event_summary.csv", index=False)
    fit_tab = fit.groupby(["residual", "period"]).r2.median().unstack()
    fpr_tab = fpr.drop(columns="turbine").median().rename("median_fpr").to_frame()

    figure(signature, out)
    lines = ["# ARR + CUSUM on Penmanshiel SCADA\n",
             f"Turbines {', '.join(turbines)}; trained on 2019, tested on {TRAIN_END.date()} to {idx[-1].date()}.\n",
             "## Relation fit (median R² across turbines)\n", sp.markdown_table(fit_tab.reset_index(), 20),
             "## False-positive rate on presumed-healthy 2020-21 (median across turbines)\n", sp.markdown_table(fpr_tab.reset_index(), 20),
             "## Synthetic faults\n", sp.markdown_table(fault_tab, 10),
             "## Signature matrix (share of fault window each residual alarms)\n", sp.markdown_table(signature.round(2).reset_index(), 10),
             "## Real logged events\n", sp.markdown_table(real_tab, 10)]
    (out / "arr_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Done. See {out / 'arr_report.md'}")


def figure(signature, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("seq", ["#f0efec", sp.SERIES[0]])
    fig, ax = plt.subplots(figsize=(10, 3.6))
    fig.patch.set_facecolor(sp.SURFACE)
    im = ax.imshow(signature.values, cmap=cmap, vmin=0, vmax=1, aspect="auto")
    ax.set_xticks(range(signature.shape[1]), [c.replace("_", " ") for c in signature.columns], rotation=35, ha="right", fontsize=9, color=sp.MUTED)
    ax.set_yticks(range(signature.shape[0]), signature.index, fontsize=9, color=sp.MUTED)
    for i in range(signature.shape[0]):
        for j in range(signature.shape[1]):
            v = signature.values[i, j]
            ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=8, color="white" if v > 0.55 else sp.INK)
    ax.set_title("Fault signatures: share of each 12 h fault window flagged", loc="left", fontsize=12, fontweight="bold", color=sp.INK)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.colorbar(im, ax=ax, shrink=0.8, label="Share flagged")
    fig.tight_layout()
    fig.savefig(out / "signature_matrix.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
