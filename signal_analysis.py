"""Signal-processing extensions to the Penmanshiel SCADA analysis.

1. Coherence and cross-spectra between pairs of 10-min SCADA channels
   (pooled Welch estimates over gap-free 7-day blocks on all turbines).
   Gives, per time scale, how strongly two signals are linearly linked, and
   for a thermal pair the gain and phase, from which a first-order thermal
   time constant is fitted.
2. STL seasonal-trend decomposition:
   a. daily cycle strength on hourly means (period 24 h);
   b. annual cycle on the weekly fleet-deviation health indicators
      (period 52 weeks), then the trend tests are re-run on the
      deseasonalised series with a Kendall test corrected for lag-1
      autocorrelation.

Usage:
    python signal_analysis.py --cache results_all/cache \
        --weekly results_all/health_indicators_weekly.csv --out results_signal
"""
import argparse
import glob
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import optimize, signal, stats
from statsmodels.tsa.seasonal import STL

FS = 6.0            # samples per hour (10-min data)
BLOCK = 1008        # 7 days of 10-min samples
NPERSEG = 288       # 48 h Welch segments
NOVERLAP = 144      # 50 % overlap

PAIRS = [  # (input, output, label)
    ("wind", "power", "wind → power"),
    ("power", "t_gear_oil", "power → gear oil temp"),
    ("power", "t_transformer", "power → transformer temp"),
    ("t_gear_oil", "p_oil_inlet", "gear oil temp → oil pressure"),
    ("t_ambient", "t_nacelle", "ambient → nacelle temp"),
]
BANDS = [("> 24 h", 0, 1 / 24), ("3–24 h", 1 / 24, 1 / 3), ("1–3 h", 1 / 3, 1), ("20–60 min", 1, 3)]


def bh_fdr(p):
    p = np.asarray(p, float)
    order = np.argsort(p)
    ranked = p[order] * len(p) / (np.arange(len(p)) + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1].clip(max=1)
    out = np.empty(len(p))
    out[order] = q
    return out


def load_frames(cache):
    frames = {}
    for f in sorted(glob.glob(str(Path(cache) / "scada_*.pkl"))):
        frames[Path(f).name.split("_")[1]] = pd.read_pickle(f)
    return frames


# ---------------------------------------------------------------- coherence
def pooled_spectra(frames, x, y):
    """Sum Welch auto- and cross-spectra over every gap-free 7-day block of every turbine."""
    sxx = syy = sxy = 0
    nblocks = 0
    for f in frames.values():
        a, b = f[x].values.astype(float), f[y].values.astype(float)
        for s in range(0, len(a) - BLOCK + 1, BLOCK):
            xa, yb = a[s:s + BLOCK], b[s:s + BLOCK]
            if np.isnan(xa).any() or np.isnan(yb).any() or xa.std() == 0 or yb.std() == 0:
                continue
            kw = dict(fs=FS, window="hann", nperseg=NPERSEG, noverlap=NOVERLAP, detrend="linear")
            fr, pxx = signal.welch(xa, **kw)
            _, pyy = signal.welch(yb, **kw)
            _, pxy = signal.csd(xa, yb, **kw)   # conj(X)·Y: negative phase = y lags x
            sxx, syy, sxy = sxx + pxx, syy + pyy, sxy + pxy
            nblocks += 1
    coh = np.abs(sxy) ** 2 / (sxx * syy)
    h1 = sxy / sxx
    return fr, coh, h1, nblocks


def first_order_fit(fr, h1, coh, fmax=1.0):
    """Fit H(f) = K / (1 + j 2π f τ) to the complex H1 estimate where coherence is usable."""
    m = (fr > 0) & (fr <= fmax) & (coh > 0.3)
    f, h = fr[m], h1[m]

    def resid(p):
        k, tau = p
        model = k / (1 + 1j * 2 * np.pi * f * tau)
        r = (h - model) / np.abs(h)
        return np.r_[r.real, r.imag]

    sol = optimize.least_squares(resid, x0=[np.abs(h[0]), 1.0], bounds=([0, 0.01], [np.inf, 100]))
    return sol.x, m


def coherence_analysis(frames, out):
    rows, curves = [], {}
    for x, y, lab in PAIRS:
        fr, coh, h1, nb = pooled_spectra(frames, x, y)
        # Independent Welch averages ≈ blocks × segments per block (50 % Hann overlap ≈ 0.9 equivalent)
        nseg = nb * ((BLOCK - NOVERLAP) // (NPERSEG - NOVERLAP))
        thresh = 1 - 0.05 ** (1 / (0.9 * nseg - 1))
        curves[lab] = (fr, coh, h1)
        row = {"pair": lab, "blocks_7day": nb, "coh_95pct_null": thresh}
        for name, lo, hi in BANDS:
            m = (fr > lo) & (fr <= hi)
            row[f"coh {name}"] = coh[m].mean()
        rows.append(row)
    table = pd.DataFrame(rows)

    # Thermal time constant from the power → transformer temperature transfer function.
    # (Gear oil temperature is not fitted: its coherence with power is too low, see table.)
    fr2, coh2, h2 = curves["power → transformer temp"]
    (k2, tau2), used2 = first_order_fit(fr2, h2, coh2)
    fits = pd.DataFrame([{"pair": "power → transformer temp", "gain_K_per_kW": k2, "tau_h": tau2,
                          "fit_band_cyc_per_h": f"{fr2[used2].min():.3f}–{fr2[used2].max():.3f}",
                          "phase_rmse_deg": np.degrees(np.sqrt(np.mean((np.angle(h2[used2]) - np.angle(
                              k2 / (1 + 1j * 2 * np.pi * fr2[used2] * tau2))) ** 2)))}])
    table.to_csv(out / "coherence_bands.csv", index=False)
    fits.to_csv(out / "thermal_transfer_fit.csv", index=False)
    return table, fits, curves


# ---------------------------------------------------------------- STL
def seasonal_strength(res):
    """Wang–Smith–Hyndman strength: 1 − Var(R)/Var(S+R), clipped to [0,1]."""
    r, s = res.resid, res.seasonal
    return max(0.0, 1 - np.var(r) / np.var(s + r))


def trend_strength(res):
    r, t = res.resid, res.trend
    return max(0.0, 1 - np.var(r) / np.var(t + r))


def daily_stl(frames, out):
    rows = []
    for t, f in frames.items():
        h = f[["t_ambient", "t_gear_oil", "power", "wind"]].resample("h").mean()
        for col in h:
            s = h[col].interpolate(limit=6)
            # STL needs gap-free input: use contiguous runs of at least 30 days
            ok = s.notna()
            run_id = (ok != ok.shift()).cumsum()
            for _, seg in s[ok].groupby(run_id[ok]):
                if len(seg) < 24 * 30:
                    continue
                res = STL(seg.values, period=24, seasonal=31, robust=True).fit()
                rows.append({"turbine": t, "signal": col, "hours": len(seg),
                             "F_daily": seasonal_strength(res),
                             "daily_amp_std": np.std(res.seasonal)})
    d = pd.DataFrame(rows)
    summ = (d.assign(w=d.hours).groupby("signal")
            .apply(lambda g: pd.Series({"F_daily": np.average(g.F_daily, weights=g.w),
                                        "daily_amp_std": np.average(g.daily_amp_std, weights=g.w)})))
    summ.to_csv(out / "stl_daily_strength.csv")
    return summ


def kendall_ar1(x, y):
    """Mann–Kendall/Kendall τ with variance inflated for lag-1 autocorrelation of the detrended series."""
    tau, _ = stats.kendalltau(x, y)
    n = len(y)
    slope, icpt = stats.theilslopes(y, x)[:2]
    e = y - (icpt + slope * x)
    r1 = np.corrcoef(e[:-1], e[1:])[0, 1] if len(e) > 3 else 0.0
    r1 = max(r1, 0.0)
    infl = (1 + r1) / (1 - r1) if r1 < 0.99 else np.inf
    z = 3 * tau * np.sqrt(n * (n - 1)) / np.sqrt(2 * (2 * n + 5)) / np.sqrt(infl)  # large-n Kendall z
    return tau, 2 * stats.norm.sf(abs(z)), slope, r1


def weekly_stl(weekly_csv, out):
    long = pd.read_csv(weekly_csv, parse_dates=["week"], dtype={"turbine": str})
    inds = [c for c in long.columns if c not in ("week", "turbine")]
    rows, examples = [], {}
    for ind in inds:
        wide = long.pivot(index="week", columns="turbine", values=ind)
        dev = wide.sub(wide.median(axis=1), axis=0)
        for t in dev:
            raw, d = wide[t], dev[t]
            if d.notna().mean() < 0.8 or d.dropna().std() == 0:
                continue
            di, ri = d.interpolate(limit_direction="both"), raw.interpolate(limit_direction="both")
            res_d = STL(di.values, period=52, seasonal=999, seasonal_deg=0, robust=True).fit()
            # seasonal=999 with degree 0 = one fixed annual shape: with only ~2.5 years a
            # time-varying seasonal would absorb the trend we want to test.
            res_r = STL(ri.values, period=52, seasonal=999, seasonal_deg=0, robust=True).fit()
            keep = d.notna().values
            x = (d.index - d.index[0]).days.values[keep] / 7
            y0 = d.values[keep]
            y1 = (di.values - res_d.seasonal)[keep]            # deseasonalised
            tau0, p0 = stats.kendalltau(x, y0)
            tau1, p1, slope1, r1 = kendall_ar1(x, y1)
            rows.append({"indicator": ind, "turbine": t,
                         "F_annual_raw": seasonal_strength(res_r), "F_annual_fleetdev": seasonal_strength(res_d),
                         "tau_before": tau0, "p_before": p0,
                         "tau_after": tau1, "p_after_ar1": p1, "lag1_autocorr": r1, "slope_per_week": slope1})
            if (ind, t) in [("power_ratio", "02"), ("pitch_motor_current_spread", "08")]:
                examples[(ind, t)] = (d.index, di.values, res_d)
    r = pd.DataFrame(rows)
    r["q_before"], r["q_after"] = bh_fdr(r.p_before), bh_fdr(r.p_after_ar1)
    r = r.sort_values("q_after")
    r.to_csv(out / "stl_trend_tests.csv", index=False)
    return r, examples


# ---------------------------------------------------------------- figures
def figures(curves, fits, trends, out):
    fig, ax = plt.subplots(3, 1, figsize=(3.45, 6.6), constrained_layout=True,
                           gridspec_kw={"height_ratios": [1.15, 1, 1]})
    cols = ["#1E6B73", "#B4471F", "#7A6A2F", "#4C4C8A", "#888888"]
    for (lab, (fr, coh, _)), c in zip(curves.items(), cols):
        m = fr > 0
        ax[0].semilogx(1 / fr[m], coh[m], color=c, lw=1.1, label=lab)
    ax[0].set_xlabel("Period (h)")
    ax[0].set_ylabel("Coherence")
    ax[0].set_ylim(0, 1.32)
    ax[0].set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax[0].invert_xaxis()
    ax[0].axvline(24, color="k", lw=0.6, ls=":")
    ax[0].legend(fontsize=5.6, frameon=False, loc="upper center", ncol=2, columnspacing=0.8, handlelength=1.4)
    ax[0].set_title("(a) Coherence, pooled over 14 turbines", fontsize=7.5, loc="left")

    fr, coh, h1 = curves["power → transformer temp"]
    k, tau = fits.iloc[0].gain_K_per_kW, fits.iloc[0].tau_h
    m = (fr > 0) & (fr <= 2.5)
    model = k / (1 + 1j * 2 * np.pi * fr[m] * tau)
    ax[1].loglog(fr[m], np.abs(h1[m]) * 1000, color="#1E6B73", lw=1.1, label="gain, measured")
    ax[1].loglog(fr[m], np.abs(model) * 1000, color="#1E6B73", lw=0.8, ls="--", label=f"gain, first order (τ = {tau:.1f} h)")
    ax[1].set_ylabel("Gain (K per MW)")
    ax[1].set_xlabel("Frequency (cycles/h)")
    a2 = ax[1].twinx()
    a2.semilogx(fr[m], np.degrees(np.angle(h1[m])), color="#B4471F", lw=1.0)
    a2.semilogx(fr[m], np.degrees(np.angle(model)), color="#B4471F", lw=0.8, ls="--")
    a2.set_ylabel("Phase (deg)", color="#B4471F")
    a2.set_ylim(-180, 0)
    ax[1].legend(fontsize=5.6, frameon=False, loc="lower left")
    ax[1].set_title("(b) Power → transformer temperature", fontsize=7.5, loc="left")

    g = trends.groupby("indicator")[["F_annual_raw", "F_annual_fleetdev"]].median().sort_values("F_annual_raw")
    y = np.arange(len(g))
    ax[2].barh(y + 0.2, g.F_annual_raw, 0.4, color="#BBBBBB", label="turbine signal")
    ax[2].barh(y - 0.2, g.F_annual_fleetdev, 0.4, color="#1E6B73", label="minus fleet median")
    ax[2].set_yticks(y)
    short = {"pitch_motor_current_spread": "pitch current spread", "gen_bearing_delta": "gen. bearing ΔT",
             "current_imbalance": "current imbal.", "voltage_imbalance": "voltage imbal.",
             "yaw_error_abs": "|yaw error|", "drive_acc": "drive-train acc."}
    ax[2].set_yticklabels([short.get(i, i.replace("_", " ")) for i in g.index], fontsize=5.8)
    ax[2].set_xlabel("$F_S$ (median over turbines)")
    ax[2].set_xlim(0, 0.8)
    ax[2].legend(fontsize=5.6, frameon=False, loc="upper right")
    ax[2].set_title("(c) STL annual-cycle strength", fontsize=7.5, loc="left")
    for a in list(ax) + [a2]:
        a.tick_params(labelsize=6.5)
        a.xaxis.label.set_size(7)
        a.yaxis.label.set_size(7)
    fig.savefig(out / "coherence_stl.png", dpi=300)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default="results_all/cache")
    ap.add_argument("--weekly", default="results_all/health_indicators_weekly.csv")
    ap.add_argument("--out", default="results_signal")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    frames = load_frames(a.cache)

    table, fits, curves = coherence_analysis(frames, out)
    print(table.round(3).to_string(index=False))
    print(fits.to_string(index=False))
    daily = daily_stl(frames, out)
    print(daily.round(3))
    trends, examples = weekly_stl(a.weekly, out)
    sig0, sig1 = (trends.q_before < 0.05).sum(), (trends.q_after < 0.05).sum()
    print(f"trend tests: {len(trends)} series; q<0.05 before {sig0}, after STL + AR(1) {sig1}")
    print("median F_annual raw", trends.F_annual_raw.median().round(3),
          "fleet-dev", trends.F_annual_fleetdev.median().round(3))
    print(trends.head(12).round(4).to_string(index=False))
    figures(curves, fits, trends, out)


if __name__ == "__main__":
    main()
