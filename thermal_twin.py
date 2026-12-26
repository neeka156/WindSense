#!/usr/bin/env python3
"""
Grey-box thermal digital twin of generator and gearbox temperatures.

Usage
    python3 thermal_twin.py --data /path/to/folder --out results_twin

Each temperature sensor is a lumped thermal node:

    dT/dt = a1*u1 + a2*u2 - b*(T - Tref)

    u1, u2  normalised heat sources (speed, power or current squared)
    Tref    what the node loses heat to (nacelle air or gear oil)
    b       cooling rate, 1/hours (UA/C). Absolute UA needs C, which SCADA cannot give.

An extended Kalman filter estimates [T, a1, a2, b] every 10 minutes.

Health measure: dT_star = (a1*u1_ref + a2*u2_ref) / b, the temperature rise above
Tref the node would settle at under a fixed reference load. It is far better
determined than a1, a2 or b individually, and is in plain degrees C.

Detection compares each turbine's daily dT_star with the fleet median, which
cancels season and weather, then applies one fixed alarm rule.

Validation
    - innovation consistency (NIS should be close to 1)
    - free-run prediction on the last 30% of the data, with frozen early parameters
    - passive cooldown time constants measured during stops
    - synthetic fault injection, compared with a plain temperature-difference baseline
"""
import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scada_pipeline import GRID, INK, MUTED, RATED_KW, SERIES, SURFACE, attribute, load_all, markdown_table  # noqa: E402

DT_H = 1 / 6
GEN_RPM_RATED = 1800.0
INIT_DAYS = 30        # parameters are initialised from this early period only
BASELINE_DAYS = 45    # alarm scale is set from this early period only
PARAM_DRIFT = 0.10    # allowed parameter random walk: 10% per 30 days (1 sigma)
MEAS_SD = 0.05        # temperature sensor noise, degC
ALARM_Z = 5.0         # alarm rule, fixed before fault injection was run
ALARM_DAYS = 5
FAULT_SIZES = [1.0, 2.0, 4.0]       # steady rise in degC at rated speed
FAULT_ONSETS = [75, 105, 135, 300, 500, 700]  # days from start; only those that fit the data are used
FAULT_RAMP_DAYS = 14
SEED = 42

# "Front/Rear bearing" are undocumented; they are treated as gearbox bearings because
# their temperature tracks gear oil closely (Spearman 0.86-0.93 after removing weather).
NODES = {
    "gen_bearing_front": ("t_gen_front", "t_nacelle", "speed", "power", (1.0, 0.8)),
    "gen_bearing_rear": ("t_gen_rear", "t_nacelle", "speed", "power", (1.0, 0.8)),
    "stator": ("t_stator", "t_nacelle", "current2", "speed", (0.64, 1.0)),
    "gearbox_bearing_front": ("t_front_bearing", "t_gear_oil", "speed", "power", (1.0, 0.8)),
    "gearbox_bearing_rear": ("t_rear_bearing", "t_gear_oil", "speed", "power", (1.0, 0.8)),
}


def prepare(frames):
    """Normalised inputs and the mask of intervals in normal, generating operation."""
    current = {t: f[["i_l1", "i_l2", "i_l3"]].mean(axis=1) for t, f in frames.items()}
    i_scale = float(pd.concat(current.values()).quantile(0.99))
    out = {}
    for t, f in frames.items():
        d = pd.DataFrame(index=f.index)
        d["speed"] = (f["gen_rpm"] / GEN_RPM_RATED).astype(float)
        d["power"] = (f["power"] / RATED_KW).astype(float)
        d["current2"] = ((current[t] / i_scale) ** 2).astype(float)
        for tag in {n[0] for n in NODES.values()} | {n[1] for n in NODES.values()}:
            d[tag] = f[tag].astype(float)
        d["valid"] = (f["state"] == "normal").values & (d["power"] > 0.05).values & (d["speed"] > 0.3).values
        d["idle"] = (f["rotor_rpm"] < 1).values & (f["power"] <= 0.01 * RATED_KW).values
        out[t] = d
    return out


def node_arrays(d, node):
    tag, ref, s1, s2, _ = NODES[node]
    T, R, u1, u2 = (d[c].values for c in (tag, ref, s1, s2))
    ok = d["valid"].values & np.isfinite(T) & np.isfinite(R) & np.isfinite(u1) & np.isfinite(u2)
    return T, R, u1, u2, ok


def transition_rows(T, R, u1, u2, ok, last=None):
    """Consecutive valid pairs. Inputs are the mean of both ends, since samples are 10-min means."""
    k = np.where(ok[:-1] & ok[1:])[0]
    if last is not None:
        k = k[k < last]
    du = (T[k + 1] - T[k]) / DT_H
    m1, m2, mr = (u1[k] + u1[k + 1]) / 2, (u2[k] + u2[k + 1]) / 2, (R[k] + R[k + 1]) / 2
    return k, du, np.c_[m1, m2, -(T[k] - mr)]


def initial_params(T, R, u1, u2, ok):
    """Batch least squares on the first INIT_DAYS only, so later data never leaks in."""
    _, du, X = transition_rows(T, R, u1, u2, ok, last=INIT_DAYS * 144)
    if len(du) < 200:
        return None
    theta = np.linalg.lstsq(X, du, rcond=None)[0]
    if theta[2] <= 0.02:  # cooling must be positive; refit with a nominal value
        theta[2] = 0.5
        theta[:2] = np.linalg.lstsq(X[:, :2], du - X[:, 2] * theta[2], rcond=None)[0]
    resid_var = float(np.var((du - X @ theta) * DT_H))
    return theta, resid_var


def run_ekf(T, R, u1, u2, ok, theta0, resid_var, ref):
    n = len(T)
    a1_out, a2_out, b_out, star, star_var, nis = (np.full(n, np.nan) for _ in range(6))
    r = MEAS_SD ** 2
    per_step = PARAM_DRIFT / np.sqrt(30 * 144)
    q = np.array([max(resid_var - r, 1e-4)] + [(per_step * max(abs(v), 0.05)) ** 2 for v in theta0])
    Q = np.diag(q)
    a1, a2, b = map(float, theta0)
    P = np.diag([r, *[(0.5 * max(abs(v), 0.05)) ** 2 for v in theta0]])
    F = np.eye(4)
    idx = np.where(ok[:-1] & ok[1:])[0]
    prev, x_t = -2, 0.0
    for k in idx:
        if k != prev + 1:  # a gap or stop: restart the temperature state, keep parameters
            x_t = T[k]
            P[0, :] = 0.0
            P[:, 0] = 0.0
            P[0, 0] = r
        prev = k
        m1, m2, mr = (u1[k] + u1[k + 1]) / 2, (u2[k] + u2[k + 1]) / 2, (R[k] + R[k + 1]) / 2
        # Exact solution over the step: some nodes respond faster than the 10-min sample,
        # where a simple Euler step would be numerically unstable.
        phi = np.exp(-b * DT_H)
        heat = a1 * m1 + a2 * m2
        rise = heat / b
        pred = mr + rise * (1 - phi) + (x_t - mr) * phi
        F[0, 0] = phi
        F[0, 1], F[0, 2] = m1 * (1 - phi) / b, m2 * (1 - phi) / b
        F[0, 3] = -rise * (1 - phi) / b + rise * DT_H * phi - (x_t - mr) * DT_H * phi
        P = F @ P @ F.T + Q
        S = P[0, 0] + r
        K = P[:, 0] / S
        innovation = T[k + 1] - pred
        x_t = pred + K[0] * innovation
        a1 += K[1] * innovation
        a2 += K[2] * innovation
        b = max(b + K[3] * innovation, 0.02)
        P = P - np.outer(K, P[0, :])
        P = (P + P.T) / 2
        i = k + 1
        a1_out[i], a2_out[i], b_out[i] = a1, a2, b
        s = (a1 * ref[0] + a2 * ref[1]) / b
        g = np.array([ref[0] / b, ref[1] / b, -s / b])
        star[i], star_var[i], nis[i] = s, g @ P[1:, 1:] @ g, innovation ** 2 / S
    return pd.DataFrame({"a1": a1_out, "a2": a2_out, "b": b_out, "dT_star": star, "dT_star_var": star_var, "nis": nis})


def daily_summary(index, res):
    res = res.set_index(index)
    res["n"] = res["dT_star"].notna().astype(float)
    return res.resample("D").agg({"a1": "median", "a2": "median", "b": "median", "dT_star": "median",
                                  "dT_star_var": "median", "nis": "mean", "n": "sum"})


def baseline_daily(d, T, R, ok):
    """The plain comparator: T - Tref on loaded intervals, same fleet and alarm logic."""
    use = ok & (d["power"].values > 0.6) & (d["power"].values < 1.0)
    s = pd.Series(np.where(use, T - R, np.nan), index=d.index)
    return s.resample("D").median()


def alarms_from_wide(wide, z_limit=ALARM_Z):
    """Rule: 5-day rolling median of fleet deviation beyond 5 robust sigma for 5 valid days."""
    dev = wide.sub(wide.median(axis=1), axis=0)
    dev = dev.rolling(5, min_periods=3).median()
    out = {}
    for t in dev:
        base = dev[t].iloc[:BASELINE_DAYS].dropna()
        if len(base) < 15:
            out[t] = pd.Series(False, index=dev.index)
            continue
        scale = max(1.4826 * np.median(np.abs(base - base.median())), 0.05)
        z = (dev[t] - base.median()) / scale
        hot = z.abs().ge(z_limit).astype(float).where(z.notna())
        count = hot.fillna(0).rolling(ALARM_DAYS).sum().ge(ALARM_DAYS)
        count.iloc[:BASELINE_DAYS] = False
        out[t] = count
    return pd.DataFrame(out)


def inject(T, u_speed, ok, b, size, onset_day):
    """Add a physically-shaped heat source: ramps up, scales with speed, cools at rate b."""
    onset, ramp = onset_day * 144, FAULT_RAMP_DAYS * 144
    delta = np.zeros(len(T))
    for k in range(onset, len(T) - 1):
        level = min((k - onset) / ramp, 1.0)
        heat = size * b * level * (u_speed[k] if ok[k] else 0.0)
        phi = np.exp(-b * DT_H)
        delta[k + 1] = heat / b * (1 - phi) + delta[k] * phi
    return T + delta


def fault_trial(d, turbine, node, size, onset, params, clean_star, clean_base, clean_alarm_star, clean_alarm_base, matched_z):
    T, R, u1, u2, ok = node_arrays(d, node)
    theta, var = params
    faulty = inject(T, np.nan_to_num(d["speed"].values), ok, float(theta[2]), size, onset)
    res = run_ekf(faulty, R, u1, u2, ok, theta, var, NODES[node][4])
    star = daily_summary(d.index, res)["dT_star"]
    plain = baseline_daily(d, faulty, R, ok)
    row = {"turbine": turbine, "node": node, "size_C": size, "onset_day": onset}
    start = d.index[0].normalize() + pd.Timedelta(days=onset)
    matched_clean = alarms_from_wide(clean_star, matched_z)
    for name, wide, new, clean_alarm, z_limit in (("ekf", clean_star, star, clean_alarm_star, ALARM_Z), ("ekf_matched", clean_star, star, matched_clean, matched_z),
                                                  ("plain", clean_base, plain, clean_alarm_base, ALARM_Z)):
        w = wide.copy()
        w[turbine] = new.reindex(w.index)
        al = alarms_from_wide(w, z_limit)[turbine]
        fresh = al & ~clean_alarm[turbine].reindex(al.index, fill_value=False)
        hits = fresh[(fresh.index >= start) & fresh]
        row[f"{name}_delay_days"] = (hits.index[0] - start).days if len(hits) else np.nan
    return row


def free_run_check(d, node, theta):
    """Frozen early parameters predict the last 30%, restarting only at the start of each run."""
    T, R, u1, u2, ok = node_arrays(d, node)
    a1, a2, b = theta
    split = int(len(T) * 0.7)
    err, hold = [], []
    x, first = None, None
    for k in range(split, len(T) - 1):
        if not (ok[k] and ok[k + 1]):
            x = None
            continue
        if x is None:
            x, first = T[k], T[k]
        mr = (R[k] + R[k + 1]) / 2
        phi = np.exp(-b * DT_H)
        x = mr + (a1 * (u1[k] + u1[k + 1]) / 2 + a2 * (u2[k] + u2[k + 1]) / 2) / b * (1 - phi) + (x - mr) * phi
        err.append(T[k + 1] - x)
        hold.append(T[k + 1] - first)
    if len(err) < 200:
        return np.nan, np.nan
    return float(np.sqrt(np.mean(np.square(err)))), float(np.sqrt(np.mean(np.square(hold))))


def cooldown_tau(d, node):
    """Passive time constant from stopped periods of at least 3 hours."""
    tag, ref, *_ = NODES[node]
    rise = (d[tag] - d[ref]).values
    idle = d["idle"].values & np.isfinite(rise)
    ids = np.cumsum(np.r_[True, idle[1:] != idle[:-1]])
    taus = []
    for i in np.unique(ids[idle]):
        seg = rise[ids == i]
        if len(seg) < 18 or seg[0] < 5 or (seg <= 0.5).any():
            continue
        t = np.arange(len(seg)) * DT_H
        slope = np.polyfit(t, np.log(seg), 1)[0]
        if slope < 0:
            taus.append(-1 / slope)
    return (float(np.median(taus)), len(taus)) if taus else (np.nan, 0)


def figures(star_by_node, inj, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "text.color": INK, "axes.labelcolor": MUTED,
                         "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": GRID, "axes.grid": True, "grid.color": GRID,
                         "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
                         "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False})
    nodes = list(star_by_node)
    fig, axes = plt.subplots(len(nodes), 1, figsize=(10, 2.1 * len(nodes) + 1), sharex=True, squeeze=False)
    devs = {n: w.sub(w.median(axis=1), axis=0).rolling(5, min_periods=3).median() for n, w in star_by_node.items()}
    size = pd.concat([d.abs().max() for d in devs.values()], axis=1).max(axis=1).sort_values(ascending=False)
    colour = {t: SERIES[i] for i, t in enumerate(size.index[:8 if len(size) <= 8 else 5])}
    for ax, node in zip(axes[:, 0], nodes):
        dev = devs[node]
        for t in dev:
            if t not in colour:
                ax.plot(dev.index, dev[t], color="#c3c2b7", lw=0.8)
        for t in colour:
            ax.plot(dev.index, dev[t], color=colour[t], lw=1.4, label=f"T{t}")
        ax.set_title(node.replace("_", " ").capitalize()), ax.set_ylabel("°C vs fleet"), ax.grid(axis="x", visible=False)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, ncol=len(labels), loc="lower center")
    fig.tight_layout(rect=(0, 0.04, 1, 1)), fig.savefig(out / "twin_health_vs_fleet.png", dpi=150), plt.close(fig)
    if not inj.empty:
        rate = inj.groupby("size_C")[["ekf_matched_delay_days", "plain_delay_days"]].agg(lambda v: v.notna().mean() * 100)
        x = np.arange(len(rate))
        fig, ax = plt.subplots(figsize=(7.5, 4.2))
        for off, col, name, c in ((-0.17, "ekf_matched_delay_days", "Kalman twin (equal alarm burden)", SERIES[0]), (0.17, "plain_delay_days", "Plain temperature difference", SERIES[1])):
            bars = ax.bar(x + off, rate[col], 0.32, color=c, label=name)
            ax.bar_label(bars, fmt="%.0f%%", fontsize=9, color=INK, padding=2)
        ax.set_xticks(x, [f"{s:g} °C" for s in rate.index]), ax.set_ylim(0, 112)
        ax.set_title("Synthetic faults detected"), ax.set_xlabel("Injected steady temperature rise"), ax.set_ylabel("Detected (%)")
        ax.grid(axis="x", visible=False), ax.set_axisbelow(True), ax.legend(loc="upper left", ncol=2)
        fig.tight_layout(), fig.savefig(out / "fault_detection.png", dpi=150), plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="results_twin")
    ap.add_argument("--no-inject", action="store_true", help="skip the slow fault-injection test")
    a = ap.parse_args()
    out = Path(a.out)
    (out / "cache").mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    print("1/4 Loading and labelling operating states")
    frames, status = load_all(a.data, out / "cache")
    for t in frames:
        frames[t] = attribute(frames[t], status[t])
    data = prepare(frames)
    turbines = list(data)

    print("2/4 Running the Kalman filter")
    params, daily, star_w, base_w, checks = {}, [], {}, {}, []
    for node in NODES:
        star_w[node], base_w[node] = {}, {}
        for t in turbines:
            d = data[t]
            T, R, u1, u2, ok = node_arrays(d, node)
            init = initial_params(T, R, u1, u2, ok)
            if init is None:
                print(f"  skipped {node} on T{t}: too little early data")
                continue
            params[(t, node)] = init
            day = daily_summary(d.index, run_ekf(T, R, u1, u2, ok, *init, NODES[node][4]))
            star_w[node][t], base_w[node][t] = day["dT_star"], baseline_daily(d, T, R, ok)
            daily.append(day.reset_index(names="date").assign(turbine=t, node=node))
            rmse, hold = free_run_check(d, node, init[0])
            tau, n_tau = cooldown_tau(d, node)
            checks.append({"turbine": t, "node": node, "mean_nis": day["nis"].mean(), "free_run_rmse_C": rmse, "hold_start_rmse_C": hold,
                           "operating_tau_h": 1 / day["b"].median(), "passive_cooldown_tau_h": tau, "n_cooldowns": n_tau})
    if not daily:
        raise SystemExit("Not enough data: the twin needs at least several weeks of operation.")
    daily = pd.concat(daily)
    daily.to_csv(out / "twin_daily.csv", index=False)
    checks = pd.DataFrame(checks)
    checks.to_csv(out / "twin_checks.csv", index=False)
    star_w = {n: pd.DataFrame(v) for n, v in star_w.items() if v}
    base_w = {n: pd.DataFrame(v) for n, v in base_w.items() if v}

    print("3/4 Alarms")
    alarm_star = {n: alarms_from_wide(w) for n, w in star_w.items()}
    alarm_base = {n: alarms_from_wide(w) for n, w in base_w.items()}
    rows = []
    for name, set_ in (("ekf", alarm_star), ("plain", alarm_base)):
        for node, al in set_.items():
            for t in al:
                s = al[t].values
                ids = np.cumsum(np.r_[True, s[1:] != s[:-1]])
                for i in np.unique(ids[s]):
                    idx = al.index[ids == i]
                    rows.append({"method": name, "node": node, "turbine": t, "first_alarm_day": idx[0], "last_alarm_day": idx[-1], "days": len(idx)})
    alarms = pd.DataFrame(rows, columns=["method", "node", "turbine", "first_alarm_day", "last_alarm_day", "days"])
    alarms.to_csv(out / "twin_alarms.csv", index=False)

    inj = pd.DataFrame()
    if not a.no_inject and len(turbines) >= 3 and (data[turbines[0]].index[-1] - data[turbines[0]].index[0]).days >= min(FAULT_ONSETS) + 30:
        print("4/4 Synthetic fault injection")
        jobs = [(t, n, s, o) for (t, n) in params for s in FAULT_SIZES for o in FAULT_ONSETS
                if o + 30 <= (data[t].index[-1] - data[t].index[0]).days]
        # Fair comparison: raise the filter's limit until its clean-data alarm days do not exceed the baseline's.
        plain_days = sum(int(v.values.sum()) for v in alarm_base.values())
        burden = {z: sum(int(alarms_from_wide(w, z).values.sum()) for w in star_w.values()) for z in [5, *range(6, 61)]}
        matched_z = next((z for z, days in burden.items() if days <= plain_days), 60)
        print(f"  clean alarm days: plain {plain_days}; filter by limit {burden}; matched limit {matched_z}")
        result = Parallel(n_jobs=-1, verbose=0)(
            delayed(fault_trial)(data[t], t, n, s, o, params[(t, n)], star_w[n], base_w[n], alarm_star[n], alarm_base[n], matched_z) for t, n, s, o in jobs)
        inj = pd.DataFrame(result)
        inj.to_csv(out / "fault_injection.csv", index=False)

    figures(star_w, inj, out)
    summary = checks.groupby("node", as_index=False)[["mean_nis", "free_run_rmse_C", "hold_start_rmse_C", "operating_tau_h", "passive_cooldown_tau_h"]].median()
    lines = ["# Thermal twin report\n", "## Model checks (median across turbines)\n", markdown_table(summary, 10),
             "## Alarms on the unmodified data\n", markdown_table(alarms.groupby(["method", "node"], as_index=False).agg(alarms=("days", "size"), alarm_days=("days", "sum")), 12),
             markdown_table(alarms[alarms.method == "ekf"].sort_values("days", ascending=False), 15)]
    if not inj.empty:
        g = inj.groupby("size_C").agg(trials=("turbine", "size"), ekf_detected=("ekf_delay_days", lambda v: v.notna().mean()), ekf_matched_detected=("ekf_matched_delay_days", lambda v: v.notna().mean()), plain_detected=("plain_delay_days", lambda v: v.notna().mean()),
                                      ekf_median_delay=("ekf_delay_days", "median"), plain_median_delay=("plain_delay_days", "median")).reset_index()
        by = inj.groupby("node").agg(ekf_detected=("ekf_delay_days", lambda v: v.notna().mean()), ekf_matched_detected=("ekf_matched_delay_days", lambda v: v.notna().mean()), plain_detected=("plain_delay_days", lambda v: v.notna().mean())).reset_index()
        lines += [f"## Synthetic fault detection\n\nClean-data alarm days: baseline {plain_days}; filter at the default limit {burden[5]}; filter at matched limit z={matched_z}: {burden[matched_z]}.\n", markdown_table(g, 5), markdown_table(by, 8)]
    (out / "twin_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Done. See {out / 'twin_report.md'}")


if __name__ == "__main__":
    main()
