#!/usr/bin/env python3
"""
Profile and categorise every column in the Penmanshiel Greenbyte SCADA exports.

Usage
    python3 sensor_inventory.py --data DATA_ALL --out results_all

Reads every 10th row of every Turbine_Data file (all turbines and years), then for
each column measures missing share (overall and per year), how often it takes its
single most common value, how many turbines never report it, and its closest
near-duplicate (|Pearson r| >= 0.995). Columns are grouped into categories and
given a recommendation:

    drop      empty, constant, a cumulative counter that repeats an interval
              column, or a vendor-calculated KPI (not a measurement)
    optional  min/max/std summary of a signal that is already kept
    keep      a measurement worth modelling (near-duplicates are kept on purpose:
              redundant sensors are what residual fault detection relies on)

Output: sensor_inventory.csv and sensor_inventory.md in --out.
"""
import argparse
import glob
import os
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scada_pipeline import header_info, markdown_table, norm  # noqa: E402

STRIDE = 10
DUP_R = 0.995

CATEGORIES = [  # first match wins; patterns are matched against the column name
    ("Vendor KPI: lost production & energy budget", r"lost production|energy budget|compensated|virtual production|energy theoretical"),
    ("Vendor KPI: availability & performance", r"avail|iec b\.|capacity factor|production factor|performance index|equivalent full load|ape-2"),
    ("Vendor KPI: potential power", r"potential power|cascading"),
    ("Energy totals & counters", r"energy (export|import)|reactive energy"),
    ("Wind speed", r"wind speed|long term wind"),
    ("Wind direction & yaw", r"wind direction|nacelle position|vane|yaw|cable windings"),
    ("Power output & control", r"^power|setpoint|available capacity|apparent power|reactive power"),
    ("Grid electrical", r"voltage|current l|grid current|grid frequency|power factor"),
    ("Rotor & drivetrain speed", r"rpm"),
    ("Pitch system", r"blade angle|motor axis|motor current axis"),
    ("Lubrication & wear", r"pressure|metal particle"),
    ("Drivetrain temperatures", r"gear oil|bearing|rotor bearing|stator"),
    ("Electrical & cabinet temperatures", r"transformer|converter|top box|cpu"),
    ("Environment temperatures", r"ambient|nacelle temperature|hub temperature"),
    ("Vibration", r"acceleration"),
]
# Vendor KPIs worth keeping as validation references, not as model inputs
# Recalculations of other columns (|r| = 1.000 in the data, or derived per PROGRESS.md section 4).
# Harmful in residual fault detection: they give trivially perfect "relations".
DERIVED = {"Grid current (A)": "mean of the three phase currents",
           "Grid voltage (V)": "combination of the three phase voltages",
           "Apparent power (kVA)": "calculated from voltage x current",
           "Density adjusted wind speed (m/s)": "wind speed corrected for air density",
           "Wind direction (°)": "nacelle position + vane angle, not an independent sensor",
           "Energy Export (kWh)": "interval energy = power / 6",
           "Long Term Wind (m/s)": "monthly site reference value (12 distinct values), not a measurement"}
KEEP_KPIS = {"Lost Production Total (kWh)", "Potential power reference turbines (kW)"}
SUMMARY = re.compile(r",\s*(min|max|minimum|maximum|std|stddev|standard deviation)\b", re.I)
KEEP_SUMMARY = re.compile(r"tower acceleration|wind speed, standard deviation|power, standard deviation", re.I)


def category(col):
    c = col.lower()
    for name, pat in CATEGORIES:
        if re.search(pat, c):
            return name
    return "Other"


def profile_file(path):
    turbine, skip = header_info(path)
    year = re.search(r"_(\d{4})-\d\d-\d\d_-_", os.path.basename(path)).group(1)
    df = pd.read_csv(path, skiprows=lambda i: i < skip or (i > skip and (i - skip) % STRIDE != 0),
                     low_memory=False, encoding="utf-8", encoding_errors="replace")
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]  # trailing commas in the Excel-re-saved file
    num = df.iloc[:, 1:].apply(pd.to_numeric, errors="coerce").astype("float32")
    num["turbine"], num["year"] = turbine, year
    return num


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="results_all")
    a = ap.parse_args()
    warnings.filterwarnings("ignore")
    files = sorted(glob.glob(os.path.join(a.data, "**", "Turbine_Data_*.csv"), recursive=True))
    parts = Parallel(n_jobs=-1)(delayed(profile_file)(f) for f in files)
    # Line columns up by normalised name (the re-saved file has different symbols)
    canon = {}
    for p in parts:
        for c in p.columns:
            canon.setdefault(norm(c), c)
    parts = [p.rename(columns={c: canon[norm(c)] for c in p.columns}) for p in parts]
    d = pd.concat(parts, ignore_index=True)
    cols = [c for c in d.columns if c not in ("turbine", "year")]
    print(f"{len(files)} files, {d.turbine.nunique()} turbines, {len(d):,} sampled rows, {len(cols)} columns")

    rows = []
    for c in cols:
        v = d[c]
        nn = v.dropna()
        miss_year = v.isna().groupby(d.year).mean()
        top = nn.round(6).value_counts(normalize=True).iloc[0] if len(nn) else np.nan
        dead_turbines = int((v.notna().groupby(d.turbine).sum() == 0).sum())
        rows.append({"column": c, "category": category(c), "missing": v.isna().mean(),
                     **{f"missing_{y}": m for y, m in miss_year.items()},
                     "most_common_value_share": top, "unique_values": nn.nunique(),
                     "turbines_never_reporting": dead_turbines})
    inv = pd.DataFrame(rows)

    # near-duplicates on columns that actually vary
    live = [c for c, top, m in zip(inv.column, inv.most_common_value_share, inv.missing) if m < 0.95 and top < 0.999]
    corr = d[live].astype("float64").corr(min_periods=1000).abs()
    np.fill_diagonal(corr.values, np.nan)
    best = corr.idxmax(axis=1)
    inv["closest_duplicate"] = inv.column.map(lambda c: best.get(c) if c in corr and corr.loc[c].max() >= DUP_R else "")
    inv["duplicate_r"] = inv.column.map(lambda c: corr.loc[c].max() if c in corr else np.nan)

    def recommend(r):
        if r.missing >= 0.95:
            return "drop", "empty (≥95% missing)"
        if r.most_common_value_share >= 0.99 and "metal particle" not in r.column.lower():
            return "drop", "dead or constant (one value ≥99% of the time)"
        base = re.split(r",\s*", r.column)[0].strip()
        for d, why in DERIVED.items():
            if r.column == d or base == re.split(r"\s*\(", d)[0].strip():
                return "drop", f"derived: {why}"
        if "counter" in r.column.lower() and "metal particle" not in r.column.lower():
            return "drop", "cumulative counter; the interval column carries the same information"
        if r.category.startswith("Vendor KPI"):
            if r.column in KEEP_KPIS:
                return "keep", "vendor calculation kept only as a validation reference"
            return "drop", "vendor-calculated KPI, derived from power and wind, not a measurement"
        if SUMMARY.search(r.column) and not KEEP_SUMMARY.search(r.column):
            return "optional", "min/max/std of a signal that is already kept"
        note = "not recorded in 2019" if r.get("missing_2019", 0) >= 0.95 else ""
        if r.missing >= 0.3 and not note:
            note = f"{r.missing:.0%} missing"
        return "keep", note
    inv[["recommendation", "reason"]] = inv.apply(lambda r: pd.Series(recommend(r)), axis=1)
    inv = inv.sort_values(["category", "recommendation", "column"])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    inv.to_csv(out / "sensor_inventory.csv", index=False)

    summary = inv.pivot_table(index="category", columns="recommendation", values="column", aggfunc="count", fill_value=0)
    summary["total"] = summary.sum(axis=1)
    lines = ["# Sensor inventory\n", f"{len(files)} files, {d.turbine.nunique()} turbines, every {STRIDE}th row.\n",
             "## Columns by category\n", markdown_table(summary.reset_index(), 30),
             "## Recommended drops\n", markdown_table(inv[inv.recommendation == "drop"][["category", "column", "reason"]], 300)]
    (out / "sensor_inventory.md").write_text("\n".join(lines), encoding="utf-8")
    print(summary.to_string())


if __name__ == "__main__":
    main()
