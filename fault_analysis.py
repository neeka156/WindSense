#!/usr/bin/env python3
"""
Fault stop analysis: what failed, how much energy it cost, under what conditions,
and which warnings came first.

Usage
    python3 fault_analysis.py --data DATA_ALL --out results_all

Uses the loader and cause attribution from scada_pipeline.py. Output:
    fault_events.csv              one row per fault or sensor stop
    fault_summary_by_message.csv  grouped by fault message
    fault_summary_by_subsystem.csv
    fault_warning_links.csv       warnings seen in the 2 hours before each fault type

SCADA status codes describe what the controller detected, not the physical root
cause. Conditions at onset are compared with each turbine's own normal operation
as percentiles: 50 means typical, above 80 means the fault tends to start under
unusually high values.
"""
import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scada_pipeline import attribute, load_all, overlay  # noqa: E402

FAULT_CAUSES = ("stop_fault", "stop_sensor")
LOOKBACK = pd.Timedelta(hours=1)
WARNING_WINDOW = pd.Timedelta(hours=2)
REPEAT_WINDOW = pd.Timedelta(hours=24)
CONDITIONS = {"wind": "wind", "power": "power", "t_ambient": "ambient_temp", "rotor_rpm": "rotor_rpm"}


def percentile_of(reference, value):
    if not np.isfinite(value) or len(reference) == 0:
        return np.nan
    return 100.0 * np.searchsorted(reference, value) / len(reference)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="results_all")
    a = ap.parse_args()
    out = Path(a.out)
    (out / "cache").mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore")

    frames, status = load_all(a.data, out / "cache")
    rows, links = [], []
    for t in frames:
        f = attribute(frames[t], status[t])
        st = status[t]
        normal = f[f["state"] == "normal"]
        ref = {c: np.sort(normal[c].dropna().values) for c in CONDITIONS}
        stops = st[(st.status == "Stop") & st.end.notna()]
        # Each interval's energy goes to the single stop record covering most of it.
        owner = pd.Series(overlay(f.index, stops, stops.index.values), index=f.index)
        faults = stops[stops.cause.isin(FAULT_CAUSES)].sort_values("start")
        warn = st[st.status == "Warning"]
        last_seen = {}
        for r in faults.itertuples():
            before = f[(f.index >= r.start - LOOKBACK) & (f.index < r.start)]
            row = {"turbine": t, "start": r.start, "end": r.end, "hours": (r.end - r.start).total_seconds() / 3600,
                   "message": r.message, "code": r.code, "category": r.category, "subsystem": r.subsystem, "cause": r.cause,
                   "lost_kwh": f.loc[owner.eq(r.Index).values, "lost_kwh"].sum(),
                   "repeat_within_24h": r.message in last_seen and r.start - last_seen[r.message] <= REPEAT_WINDOW}
            last_seen[r.message] = r.start
            for c, name in CONDITIONS.items():
                v = before[c].mean()
                row[name] = v
                row[f"{name}_pct"] = percentile_of(ref[c], v)
            row["was_generating"] = bool(before["power"].mean() > 50) if len(before) else np.nan
            rows.append(row)
            w = warn[(warn.start >= r.start - WARNING_WINDOW) & (warn.start <= r.start)]
            for m in pd.unique(w.message):
                links.append({"fault": r.message, "warning": m, "turbine": t, "start": r.start})
    ev = pd.DataFrame(rows)
    if ev.empty:
        raise SystemExit("No fault stops found.")
    ev.to_csv(out / "fault_events.csv", index=False)

    def summarise(by):
        g = ev.groupby(by)
        s = g.agg(stops=("turbine", "size"), turbines=("turbine", "nunique"), downtime_h=("hours", "sum"),
                  median_h=("hours", "median"), lost_mwh=("lost_kwh", lambda v: v.sum() / 1000),
                  repeat_rate=("repeat_within_24h", "mean"), generating_share=("was_generating", "mean"),
                  wind=("wind", "median"), wind_pct=("wind_pct", "median"), power_pct=("power_pct", "median"),
                  temp=("ambient_temp", "median"), temp_pct=("ambient_temp_pct", "median"),
                  winter_share=("start", lambda v: v.dt.month.isin([12, 1, 2]).mean()),
                  top_turbine=("turbine", lambda v: v.value_counts().index[0]),
                  top_turbine_share=("turbine", lambda v: v.value_counts().iloc[0] / len(v)))
        return s.sort_values("lost_mwh", ascending=False).reset_index()

    by_msg = summarise("message")
    by_msg.to_csv(out / "fault_summary_by_message.csv", index=False)
    summarise("subsystem").to_csv(out / "fault_summary_by_subsystem.csv", index=False)

    lk = pd.DataFrame(links)
    if not lk.empty:
        n_fault = ev.groupby("message").size()
        lk = lk.drop_duplicates(["fault", "warning", "turbine", "start"]).groupby(["fault", "warning"]).size().rename("n").reset_index()
        lk["share_of_faults"] = lk.n / lk.fault.map(n_fault)
        lk = lk[lk.n >= 3].sort_values(["fault", "share_of_faults"], ascending=[True, False])
    lk.to_csv(out / "fault_warning_links.csv", index=False)
    print(f"{len(ev)} fault/sensor stops on {ev.turbine.nunique()} turbines. Written to {out}.")


if __name__ == "__main__":
    main()
