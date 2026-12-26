#!/usr/bin/env python3
"""
Icing early warning for the Penmanshiel turbines: fuse SCADA with historical site weather
to predict that the turbine controller will log icing within the next 3 hours.

Usage
    python3 icing_detection.py --data DATA_ALL --out results_icing

Labels
    Status-log Stop/Warning messages containing "Icing" (anemometer icing, icing stop,
    icing detected from electrical power), merged into episodes per turbine (12 h gap).
    They exist only for January - April 2021 (43 episodes): the controller did not log
    icing in 2019 or 2020. So no winter can be held out; the test is time-based.

Target
    For each 10-minute interval outside an icing episode: does an icing episode start at
    this turbine within the next 3 hours?

Split
    train: 1 Nov 2020 - 31 Jan 2021        test: 1 Feb - 30 Apr 2021

Models (same rows, same split)
    temperature only        logistic regression on nacelle temperature
    weather only            logistic regression on air temperature, humidity, dew-point gap, low cloud
    SCADA only              gradient boosting on turbine signals
    SCADA + weather fusion  gradient boosting on both

Metrics
    ROC-AUC and PR-AUC on test intervals (base rate shown, since positives are rare);
    event level: the threshold that gives a 1% false-alarm rate on training negatives is
    applied to the test period, then episode recall, median warning time before the log,
    and false alarms per turbine-week. Episode recall has a bootstrap 90% interval.

Weather: Open-Meteo historical archive (ERA5-based), hourly, at 55.904 N 2.298 W
(an approximate site location; the archive snaps to its nearest grid cell).
"""
import argparse
import json
import sys
import urllib.request
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scada_pipeline as sp  # noqa: E402

LAT, LON = 55.904, -2.298
WEATHER_VARS = ["temperature_2m", "relative_humidity_2m", "dew_point_2m", "precipitation", "snowfall",
                "cloud_cover_low", "surface_pressure", "wind_speed_100m"]
HORIZON = 18                   # 3 hours of 10-min steps
EPISODE_GAP = pd.Timedelta(hours=12)
SEASON = (pd.Timestamp("2020-11-01"), pd.Timestamp("2021-04-30 23:50"))
TEST_START = pd.Timestamp("2021-02-01")
WARN_WINDOW = pd.Timedelta(hours=6)
SEED = 3

SCADA_FEATURES = ["t_ambient", "t_ambient_6h", "t_nacelle", "wind", "wind_vs_nbr_1h", "anem_gap_1h", "anem_ratio_1h",
                  "power_ratio_own_1h", "power_ratio_nbr_1h", "rotor_rpm", "pitch", "running"]
WEATHER_FEATURES = ["temperature_2m", "relative_humidity_2m", "dewpoint_gap", "precipitation", "snowfall",
                    "cloud_cover_low", "surface_pressure", "wind_speed_100m", "rh_6h", "cloud_low_6h", "temp_drop_6h"]


def get_weather(cache):
    if cache.exists():
        raw = json.loads(cache.read_text())
    else:
        url = ("https://archive-api.open-meteo.com/v1/archive?latitude=%s&longitude=%s&start_date=2019-01-01"
               "&end_date=2021-06-30&hourly=%s&timezone=UTC" % (LAT, LON, ",".join(WEATHER_VARS)))
        with urllib.request.urlopen(url, timeout=60) as r:
            raw = json.loads(r.read())
        cache.write_text(json.dumps(raw))
    w = pd.DataFrame(raw["hourly"])
    w.index = pd.to_datetime(w.pop("time"))
    w["dewpoint_gap"] = w.temperature_2m - w.dew_point_2m
    w["rh_6h"] = w.relative_humidity_2m.rolling(6, min_periods=3).mean()
    w["cloud_low_6h"] = w.cloud_cover_low.rolling(6, min_periods=3).mean()
    w["temp_drop_6h"] = w.temperature_2m - w.temperature_2m.shift(6)
    return w, (raw.get("latitude"), raw.get("longitude"), raw.get("elevation"))


def episodes(status):
    rows = []
    for t, st in status.items():
        s = st[st.status.isin(["Stop", "Warning"]) & st.message.astype(str).str.contains("Icing", case=False)].sort_values("start")
        if s.empty:
            continue
        ep = (s.start.diff() > EPISODE_GAP).cumsum()
        for _, g in s.groupby(ep):
            end = g.end.fillna(g.start).max()
            rows.append({"turbine": t, "start": g.start.min(), "end": max(end, g.start.min() + pd.Timedelta(minutes=10)),
                         "messages": "; ".join(pd.unique(g.message))})
    return pd.DataFrame(rows)


def features(f, nbr_wind, curve):
    d = pd.DataFrame(index=f.index)
    d["t_ambient"] = f.t_ambient
    d["t_ambient_6h"] = f.t_ambient.rolling(36, min_periods=6).mean()
    d["t_nacelle"] = f.t_nacelle
    d["wind"] = f.wind
    d["wind_vs_nbr_1h"] = (f.wind / nbr_wind.where(nbr_wind > 2)).rolling(6, min_periods=3).median()
    d["anem_gap_1h"] = (f.wind_s1 - f.wind_s2).abs().rolling(6, min_periods=3).mean()
    d["anem_ratio_1h"] = (f.wind_s1 / f.wind_s2.where(f.wind_s2 > 2)).rolling(6, min_periods=3).median()
    cv, cp = curve
    exp_own = pd.Series(np.interp(f.wind, cv, cp), index=f.index)
    exp_nbr = pd.Series(np.interp(nbr_wind, cv, cp), index=f.index)
    d["power_ratio_own_1h"] = (f.power / exp_own.where(exp_own > 0.1 * sp.RATED_KW)).rolling(6, min_periods=3).median()
    d["power_ratio_nbr_1h"] = (f.power / exp_nbr.where(exp_nbr > 0.1 * sp.RATED_KW)).rolling(6, min_periods=3).median()
    d["rotor_rpm"] = f.rotor_rpm
    d["pitch"] = f[["pitch_a", "pitch_b", "pitch_c"]].mean(axis=1)
    d["running"] = (f.rotor_rpm > 3).astype(float)
    return d


def power_curve(f):
    m = (f.state == "normal") & (f.index < pd.Timestamp("2020-01-01"))
    d = pd.DataFrame({"v": f.wind[m], "p": f.power[m]}).dropna()
    d["bin"] = (d.v * 2).round() / 2
    g = d.groupby("bin").p.agg(["median", "size"])
    g = g[g["size"] >= 50]
    return g.index.values.astype(float), np.maximum.accumulate(g["median"].values)


def event_eval(score, thr, rows, eps_test):
    """Episode recall, warning time, and false alarms per turbine-week in the test period."""
    hits, leads, false_alarms, weeks = [], [], 0, 0.0
    for t, g in rows.groupby("turbine"):
        g = g.sort_index()
        s = pd.Series(score[g["_i"].values], index=g.index)
        alarm = s > thr
        onsets = eps_test[eps_test.turbine == t].start
        for o in onsets:
            w = alarm[(alarm.index >= o - WARN_WINDOW) & (alarm.index < o)]
            hit = bool(w.any())
            hits.append(hit)
            if hit:
                leads.append((o - w[w].index[0]).total_seconds() / 3600)
        rising = alarm & ~alarm.shift(1, fill_value=False)
        for ts in rising[rising].index:
            if not ((onsets > ts) & (onsets <= ts + WARN_WINDOW)).any():
                false_alarms += 1
        weeks += len(g) / (6 * 24 * 7)
    hits = np.array(hits)
    rng = np.random.default_rng(SEED)
    boot = [rng.choice(hits, len(hits)).mean() for _ in range(2000)] if len(hits) else [np.nan]
    return {"episodes": len(hits), "episode_recall": hits.mean() if len(hits) else np.nan,
            "recall_90ci": f"{np.quantile(boot, 0.05):.2f}-{np.quantile(boot, 0.95):.2f}",
            "median_warning_h": float(np.median(leads)) if leads else np.nan,
            "false_alarms_per_turbine_week": false_alarms / weeks if weeks else np.nan}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="results_icing")
    ap.add_argument("--cache", default="results_all/cache")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore")

    print("1/5 Loading SCADA and weather")
    frames, status = sp.load_all(a.data, a.cache)
    for t in frames:
        frames[t] = sp.attribute(frames[t], status[t])
    weather, cell = get_weather(out / "weather_raw.json")
    eps = episodes(status)
    eps.to_csv(out / "icing_episodes.csv", index=False)
    print(f"  {len(eps)} icing episodes, {eps.start.min():%b %Y} to {eps.start.max():%b %Y}; weather grid cell {cell}")

    print("2/5 Building features")
    turbines = list(frames)
    idx = frames[turbines[0]].index
    wind = pd.DataFrame({t: frames[t].wind for t in turbines})
    wx = weather.reindex(idx, method="ffill")  # hourly values held across each hour (past data only)
    parts = []
    for t in turbines:
        f = frames[t]
        others = [o for o in turbines if o != t]
        nbr = wind[others].median(axis=1)
        d = features(f, nbr, power_curve(f)).join(wx[WEATHER_FEATURES])
        d["turbine"] = t
        on = eps[eps.turbine == t]
        inside = np.zeros(len(d), bool)
        y = np.zeros(len(d), bool)
        for r in on.itertuples():
            inside |= (d.index >= r.start - pd.Timedelta(minutes=10)) & (d.index <= r.end)
            y |= (d.index >= r.start - pd.Timedelta(hours=3)) & (d.index < r.start - pd.Timedelta(minutes=10))
        d["y"] = y & ~inside
        d["inside"] = inside
        parts.append(d)
    data = pd.concat(parts)
    season = data[(data.index >= SEASON[0]) & (data.index <= SEASON[1]) & ~data.inside].copy()
    season["_i"] = np.arange(len(season))
    train = season[season.index < TEST_START]
    test = season[season.index >= TEST_START]
    eps_test = eps[eps.start >= TEST_START]
    print(f"  train {len(train):,} rows ({int(train.y.sum())} positive), test {len(test):,} rows ({int(test.y.sum())} positive)")

    print("3/5 Training and testing")
    models = {
        "temperature only": (["t_ambient"], "logistic"),
        "weather only": (["temperature_2m", "relative_humidity_2m", "dewpoint_gap", "cloud_cover_low"], "logistic"),
        "SCADA only": (SCADA_FEATURES, "boost"),
        "SCADA + weather fusion": (SCADA_FEATURES + WEATHER_FEATURES, "boost"),
    }
    rows, scores = [], {}
    for name, (cols, kind) in models.items():
        if kind == "logistic":
            mdl = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=1000))
            Xtr, Xte = train[cols].fillna(train[cols].median()), test[cols].fillna(train[cols].median())
        else:
            mdl = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.05, max_leaf_nodes=15, l2_regularization=1.0,
                                                 class_weight="balanced", random_state=SEED)
            Xtr, Xte = train[cols], test[cols]
        mdl.fit(Xtr, train.y)
        s_tr = mdl.predict_proba(Xtr)[:, 1]
        s_te = mdl.predict_proba(Xte)[:, 1]
        thr = np.quantile(s_tr[~train.y.values], 0.99)
        full = np.full(len(season), np.nan)
        full[test["_i"].values] = s_te
        ev = event_eval(full, thr, test, eps_test)
        rows.append({"model": name, "ROC_AUC": roc_auc_score(test.y, s_te), "PR_AUC": average_precision_score(test.y, s_te),
                     "base_rate": test.y.mean(), **ev})
        scores[name] = (mdl, cols, kind, thr)
    res = pd.DataFrame(rows)
    res.to_csv(out / "model_comparison.csv", index=False)

    print("4/5 Feature importance and unlabelled winters")
    from sklearn.inspection import permutation_importance
    mdl, cols, _, thr = scores["SCADA + weather fusion"]
    sub = test.sample(min(len(test), 40000), random_state=SEED)
    pi = permutation_importance(mdl, sub[cols], sub.y, scoring="average_precision", n_repeats=5, random_state=SEED)
    imp = pd.DataFrame({"feature": cols, "PR_AUC_drop": pi.importances_mean}).sort_values("PR_AUC_drop", ascending=False)
    imp.to_csv(out / "feature_importance.csv", index=False)
    # earlier winters had no icing logging: how often would the fused model have warned?
    winters = []
    for lab, lo, hi in (("Nov 2019 - Apr 2020", "2019-11-01", "2020-04-30"), ("Jan - Apr 2019", "2019-01-01", "2019-04-30"),
                        ("Nov 2020 - Apr 2021 (logged)", "2020-11-01", "2021-04-30")):
        w = data[(data.index >= lo) & (data.index <= hi) & ~data.inside]
        s = mdl.predict_proba(w[cols])[:, 1]
        alarm_hours = (s > thr).sum() / 6 / w.turbine.nunique()
        winters.append({"winter": lab, "alarm_hours_per_turbine": alarm_hours,
                        "hours_below_1C_per_turbine": (w.t_ambient < 1).sum() / 6 / w.turbine.nunique()})
    winters = pd.DataFrame(winters)
    winters.to_csv(out / "unlabelled_winters.csv", index=False)
    # when the fused model warns (score above the 1% training false-alarm threshold), for the WindSense console.
    # Scored on every interval outside a logged episode; Nov 2020 - Jan 2021 is the training period (in sample).
    periods = []
    for t, g in data[~data.inside].groupby("turbine"):
        g = g.sort_index()
        a = (mdl.predict_proba(g[cols])[:, 1] > thr).astype(np.int8)
        d = np.diff(np.r_[0, a, 0])
        for i, j in zip(np.where(d == 1)[0], np.where(d == -1)[0]):
            periods.append({"turbine": t, "start": g.index[i], "end": g.index[j - 1] + pd.Timedelta(minutes=10)})
    pd.DataFrame(periods).to_csv(out / "icing_alarm_periods.csv", index=False)

    print("5/5 Figure and report")
    figure(test, scores, eps_test, out)
    lines = ["# Icing early warning\n",
             f"{len(eps)} logged icing episodes ({eps.start.min():%d %b %Y} to {eps.start.max():%d %b %Y}); none were logged in 2019 or 2020.",
             f"Train Nov 2020 - Jan 2021 ({int((eps.start < TEST_START).sum())} episodes), test Feb - Apr 2021 ({len(eps_test)} episodes).",
             f"Target: an icing episode starts within 3 h. Weather grid cell {cell}.\n",
             "Label structure (read before the results): training episodes fall on "
             f"{eps[eps.start < TEST_START].start.dt.date.nunique()} distinct days (farm-wide events); test episodes by turbine: "
             f"{eps_test.turbine.value_counts().to_dict()}. The test therefore mostly measures one turbine's recurring "
             "power-based icing logs, not icing in general.\n",
             "## Model comparison (test period)\n", sp.markdown_table(res, 10),
             "## What the fused model relies on (permutation importance, drop in PR-AUC)\n", sp.markdown_table(imp, 12),
             "## Winters without icing logs\n", sp.markdown_table(winters, 5)]
    (out / "icing_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Done. See {out / 'icing_report.md'}")


def figure(test, scores, eps_test, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import precision_recall_curve
    plt.rcParams.update({"figure.facecolor": sp.SURFACE, "axes.facecolor": sp.SURFACE, "text.color": sp.INK, "axes.labelcolor": sp.MUTED,
                         "xtick.color": sp.MUTED, "ytick.color": sp.MUTED, "axes.edgecolor": sp.GRID, "axes.grid": True, "grid.color": sp.GRID,
                         "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
                         "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False})
    fig, ax = plt.subplots(figsize=(7.5, 5))
    for i, (name, (mdl, cols, kind, _)) in enumerate(scores.items()):
        X = test[cols].fillna(test[cols].median()) if kind == "logistic" else test[cols]
        p, r, _ = precision_recall_curve(test.y, mdl.predict_proba(X)[:, 1])
        ax.plot(r, p, color=sp.SERIES[i], lw=2, label=name)
    ax.axhline(test.y.mean(), color=sp.MUTED, lw=1, ls="--", label="chance (base rate)")
    ax.set_xlabel("Recall (share of pre-icing intervals flagged)")
    ax.set_ylabel("Precision")
    ax.set_yscale("log")  # positives are ~0.1% of intervals, so precision spans orders of magnitude
    ax.set_xlim(0, 1); ax.set_ylim(max(test.y.mean() / 3, 1e-4), 1)
    ax.set_title("Predicting an icing log within 3 h, Feb - Apr 2021")
    ax.legend(loc="upper right")
    fig.tight_layout(); fig.savefig(out / "precision_recall.png", dpi=150); plt.close(fig)


if __name__ == "__main__":
    main()
