#!/usr/bin/env python3
"""
Wind-turbine SCADA analysis for the Penmanshiel (Senvion MM82) Greenbyte exports.

Usage
    python3 scada_pipeline.py --data /path/to/folder --out results
    python3 scada_pipeline.py --data /path/to/300sample-f52.xlsx --out results_sample

--data may be a folder (all Turbine_Data*/Status*.csv, any number of turbines and
years; files for one turbine are stitched together) or a single csv/xlsx file.

What it answers
    1. Why was power not generated?  Every 10-min interval gets one cause
       (events.csv, lost_energy_by_cause.csv).
    2. Which sensors behave abnormally once weather and load are removed?
       Normal-behaviour models trained on OTHER turbines (nbm_alarms.csv).
    3. Which turbine is drifting away from the fleet? (fleet_drift.csv)
    4. SHM indicators: gearbox debris, tower/drivetrain vibration, fatigue proxy,
       resonance speed.
    5. What is correlated once the wind is removed, and what precedes a fault?
       (correlations_*.csv, precursors.csv, status_sequences.csv, reliability.csv)

Only needs numpy, pandas, scipy, scikit-learn and matplotlib.
"""
import argparse
import glob
import os
import re
import warnings
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.decomposition import PCA
from sklearn.ensemble import HistGradientBoostingRegressor, IsolationForest

# ---------------------------------------------------------------- configuration
RATED_KW = 2050.0
CUT_IN = 3.5
CUT_OUT = 25.0
STEP_S = 600
MAX_TRAIN_ROWS = 200_000   # cap on model training rows, keeps runtime flat on huge sets
MIN_TRAIN_ROWS = 2_000     # below this the statistical models are skipped
SEED = 42

# short name -> exact Greenbyte header (matched ignoring case, spaces and symbols)
SIGNALS = {
    "wind": "Wind speed (m/s)", "wind_adj": "Density adjusted wind speed (m/s)",
    "wind_s1": "Wind speed Sensor 1 (m/s)", "wind_s2": "Wind speed Sensor 2 (m/s)",
    "vane": "Vane position 1+2 (°)", "power": "Power (kW)",
    "power_std": "Power, Standard deviation (kW)", "setpoint": "Turbine Power setpoint (kW)",
    "pot_default": "Potential power default PC (kW)",
    "pot_ref": "Potential power reference turbines (kW)",
    "gb_lost_total": "Lost Production Total (kWh)",
    "rotor_rpm": "Rotor speed (RPM)", "gen_rpm": "Generator RPM (RPM)",
    "pitch_a": "Blade angle (pitch position) A (°)", "pitch_b": "Blade angle (pitch position) B (°)",
    "pitch_c": "Blade angle (pitch position) C (°)",
    "t_ambient": "Nacelle ambient temperature (°C)", "t_nacelle": "Nacelle temperature (°C)",
    "t_gear_oil": "Gear oil temperature (°C)", "t_gear_inlet": "Gear oil inlet temperature (°C)",
    "t_front_bearing": "Front bearing temperature (°C)", "t_rear_bearing": "Rear bearing temperature (°C)",
    "t_gen_front": "Generator bearing front temperature (°C)",
    "t_gen_rear": "Generator bearing rear temperature (°C)",
    "t_rotor_bearing": "Rotor bearing temp (°C)", "t_stator": "Stator temperature 1 (°C)",
    "t_transformer": "Transformer temperature (°C)", "t_hub": "Hub temperature (°C)",
    "t_pitch_1": "Temperature motor axis 1 (°C)", "t_pitch_2": "Temperature motor axis 2 (°C)",
    "t_pitch_3": "Temperature motor axis 3 (°C)",
    "p_oil_inlet": "Gear oil inlet pressure (bar)", "p_oil_pump": "Gear oil pump pressure (bar)",
    "i_l1": "Current L1 / U (A)", "i_l2": "Current L2 / V (A)", "i_l3": "Current L3 / W (A)",
    "v_l1": "Voltage L1 / U (V)", "v_l2": "Voltage L2 / V (V)", "v_l3": "Voltage L3 / W (V)",
    "i_pitch_1": "Motor current axis 1 (A)", "i_pitch_2": "Motor current axis 2 (A)",
    "i_pitch_3": "Motor current axis 3 (A)",
    "metal_counter": "Metal particle count counter",
    "drive_acc": "Drive train acceleration (mm/ss)",
    "tower_x_std": "Tower Acceleration X, StdDev (mm/ss)",
    "tower_y_std": "Tower Acceleration Y, StdDev (mm/ss)",
    "tower_x_min": "Tower Acceleration X, Min (mm/ss)", "tower_x_max": "Tower Acceleration X, Max (mm/ss)",
    "tower_y_min": "Tower Acceleration Y, Min (mm/ss)", "tower_y_max": "Tower Acceleration Y, Max (mm/ss)",
}

# Sensors predicted by the normal-behaviour models. Drivers deliberately exclude
# sibling temperatures, otherwise a fault that heats both would hide itself.
NBM_TARGETS = ["t_gear_oil", "t_gear_inlet", "t_front_bearing", "t_rear_bearing", "t_gen_front",
               "t_gen_rear", "t_rotor_bearing", "t_stator", "t_transformer", "t_hub", "t_pitch_1",
               "t_pitch_2", "t_pitch_3", "p_oil_inlet", "p_oil_pump", "drive_acc",
               "tower_x_std", "tower_y_std"]
NBM_DRIVERS = ["power", "wind", "rotor_rpm", "pitch", "t_ambient", "power_1h", "power_6h", "t_ambient_6h"]

NO_LOSS_STATES = {"normal", "low_wind", "data_gap", "log_conflict"}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


# ---------------------------------------------------------------- loading
def header_info(path):
    """Return (turbine id, number of comment lines before the column header)."""
    turbine, skip = None, 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            line = line.strip('"\n\r ')
            m = re.match(r"# Turbine:\s*(.*?)[,\"]*$", line)
            if m:
                turbine = m.group(1).replace("Penmanshiel", "").strip() or m.group(1)
            if line.startswith("# Date and time") or line.startswith("Timestamp start"):
                return turbine, i
            if i > 50:
                break
    raise ValueError(f"No header row found in {path}")


def parse_times(s):
    """Accept ISO text, Excel-resaved dd/mm/yyyy, and Excel serial numbers."""
    numeric = pd.to_numeric(s, errors="coerce")
    if numeric.notna().mean() > 0.9:
        t = pd.Timestamp("1899-12-30") + pd.to_timedelta(numeric, unit="D")
    elif s.astype(str).str.match(r"^\d{2}/\d{2}/\d{4}").mean() > 0.5:
        t = pd.to_datetime(s, dayfirst=True, errors="coerce", format="mixed")
    else:
        t = pd.to_datetime(s, errors="coerce", format="mixed")
    return t.dt.round("s")


def read_xlsx(path):
    """Minimal first-sheet reader so the sample works without openpyxl."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si"):
                shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
        rows = []
        for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(ns + "row"):
            vals = {}
            for c in row.findall(ns + "c"):
                col = 0
                for ch in re.match(r"[A-Z]+", c.get("r")).group():
                    col = col * 26 + ord(ch) - 64
                v = c.find(ns + "v")
                if v is not None:
                    vals[col - 1] = shared[int(v.text)] if c.get("t") == "s" else v.text
            rows.append(vals)
    head = next(i for i, r in enumerate(rows) if str(r.get(0, "")).startswith("# Date and time"))
    turbine = next((re.sub(r".*Turbine:\s*(Penmanshiel)?\s*", "", r[0]).strip()
                    for r in rows[:head] if "# Turbine:" in str(r.get(0, ""))), "sample")
    cols = [rows[head].get(i, f"col{i}") for i in range(max(rows[head]) + 1)]
    return turbine, pd.DataFrame([[r.get(i) for i in range(len(cols))] for r in rows[head + 1:]], columns=cols)


def tidy_scada(raw):
    """Rename to short names, drop the other ~250 columns, use float32."""
    lookup = {norm(c): c for c in raw.columns}
    out = {"time": parse_times(raw[raw.columns[0]])}
    for short, full in SIGNALS.items():
        col = lookup.get(norm(full))
        out[short] = pd.to_numeric(raw[col], errors="coerce").astype("float32") if col else np.nan
    return pd.DataFrame(out).dropna(subset=["time"])


def read_scada_csv(path, skip):
    head = pd.read_csv(path, skiprows=skip, nrows=0, encoding="utf-8", encoding_errors="replace")
    wanted = {norm(v) for v in SIGNALS.values()}
    use = [head.columns[0]] + [c for c in head.columns[1:] if norm(c) in wanted]
    chunks = pd.read_csv(path, skiprows=skip, usecols=use, chunksize=50_000, low_memory=False,
                         encoding="utf-8", encoding_errors="replace")
    return pd.concat(tidy_scada(c) for c in chunks)


def discover(data):
    """Group input files by turbine."""
    if os.path.isfile(data):
        files = [data]
    else:
        files = sorted(glob.glob(os.path.join(data, "**", "*.csv"), recursive=True))
        if not files:  # the sample xlsx is only used when no full CSVs exist
            files = sorted(glob.glob(os.path.join(data, "*.xlsx")))
    found = {}
    for f in files:
        name = os.path.basename(f)
        if f.endswith(".xlsx"):
            found.setdefault("xlsx", []).append(f)
            continue
        if not name.startswith(("Turbine_Data", "Status")):
            continue
        turbine, skip = header_info(f)
        if turbine is None:  # e.g. the grid meter's status file
            continue
        kind = "status" if name.startswith("Status") else "scada"
        found.setdefault(turbine, {"scada": [], "status": []})[kind].append((f, skip))
    return found


def load_all(data, cache_dir):
    found = discover(data)
    frames, status = {}, {}
    for f in found.pop("xlsx", []):
        t, raw = read_xlsx(f)
        frames[t] = regularise(tidy_scada(raw))
        status[t] = empty_status()
    for t, parts in sorted(found.items()):
        if not parts["scada"]:
            continue
        stamp = "_".join(str(int(os.path.getmtime(f))) for f, _ in parts["scada"])
        cache = Path(cache_dir) / f"scada_{t}_{zlib.crc32((stamp + str(sorted(SIGNALS.items()))).encode()):08x}.pkl"
        if cache.exists():
            frames[t] = pd.read_pickle(cache)
        else:
            frames[t] = regularise(pd.concat(read_scada_csv(f, s) for f, s in parts["scada"]))
            frames[t].to_pickle(cache)
        status[t] = load_status(parts["status"])
        print(f"  turbine {t}: {len(frames[t]):,} intervals, {len(status[t]):,} status records")
    if not frames:
        raise SystemExit("No SCADA data found.")
    return frames, status


def regularise(df):
    """One row per 10 minutes; gaps become explicit NaN rows."""
    df = df.sort_values("time").drop_duplicates("time", keep="last").set_index("time")
    grid = pd.date_range(df.index.min().floor("10min"), df.index.max().ceil("10min"), freq="10min")
    return df.groupby(df.index.round("10min")).last().reindex(grid)


def empty_status():
    return pd.DataFrame(columns=["start", "end", "status", "code", "message", "category", "iec", "cause", "subsystem"])


# ---------------------------------------------------------------- status log
def stop_cause(category, iec, message):
    c, i, m = str(category).lower(), str(iec).lower(), str(message).lower()
    if "sensor error" in c: return "stop_sensor"
    if any(k in c for k in ("mechanical", "generator and converter", "pitch error", "repeated", "safety stop")):
        return "stop_fault"
    if "grid" in c: return "stop_grid"
    if "manual stop" in c or "remote stop" in c: return "stop_maintenance"
    if "operating states" in c or "test brake" in m: return "stop_routine"
    if "climate" in c or "low wind" in c or "environmental" in i: return "stop_weather"
    if "forced outage" in i: return "stop_fault"
    if "scheduled" in i: return "stop_maintenance"
    return "stop_other"


def subsystem(message):
    m = str(message).lower()
    table = [("pitch", ("pitch", "axis", "battery", "bp ", "bp5", "limit switch")),
             ("brake_hydraulic", ("brake", "hydraulic", "accumulator")),
             ("generator_converter", ("generator", "converter", "brushes")),
             ("gearbox_oil", ("gear", "oil")), ("yaw", ("yaw", "cable", "direction", "winddirection")),
             ("wind_sensors", ("anemometer", "vane", "timeout b sensor")), ("icing", ("icing",)),
             ("tower", ("tower",)), ("safety_smoke", ("smoke",)), ("grid_external", ("externally", "grid")),
             ("manual", ("manual",)), ("wind_limit", ("max. wind",))]
    return next((name for name, keys in table if any(k in m for k in keys)), "other")


def load_status(parts):
    if not parts:
        return empty_status()
    s = pd.concat(pd.read_csv(f, skiprows=skip, encoding="utf-8", encoding_errors="replace") for f, skip in parts)
    # Duration can exceed 24h ("905:59:53"), so derive it from the timestamps instead.
    out = pd.DataFrame({
        "start": parse_times(s["Timestamp start"]),
        "end": parse_times(s["Timestamp end"].replace("-", np.nan)),
        "status": s["Status"], "code": s["Code"], "message": s["Message"],
        "category": s["Service contract category"], "iec": s["IEC category"]})
    out = out.dropna(subset=["start"]).drop_duplicates().sort_values("start").reset_index(drop=True)
    out["cause"] = [stop_cause(c, i, m) if st == "Stop" else None
                    for st, c, i, m in zip(out.status, out.category, out.iec, out.message)]
    out["subsystem"] = out.message.map(subsystem)
    return out


def overlay(index, events, labels, min_cover=0.5):
    """For each 10-min bin return the label of the event covering most of it."""
    bin_start = index.values.astype("datetime64[s]").astype("int64")
    bin_end = bin_start + STEP_S
    best = np.zeros(len(index))
    result = np.empty(len(index), dtype=object)
    if events.empty:
        return result
    starts = events.start.values.astype("datetime64[s]").astype("int64")
    ends = events.end.values.astype("datetime64[s]").astype("int64")
    for s, e, lab in zip(starts, ends, labels):
        a, b = np.searchsorted(bin_end, s, "right"), np.searchsorted(bin_start, e, "left")
        if a >= b:
            continue
        cover = (np.minimum(e, bin_end[a:b]) - np.maximum(s, bin_start[a:b])) / STEP_S
        take = (cover >= min_cover) & (cover > best[a:b])
        best[a:b][take] = cover[take]
        result[a:b][take] = lab
    return result


# ---------------------------------------------------------------- power curve + attribution
def fit_power_curve(df, usable):
    """Robust IEC-style binned curve: median per 0.5 m/s bin, after trimming outliers twice."""
    w = df["wind_adj"].fillna(df["wind"])
    x = pd.DataFrame({"w": w[usable], "p": df["power"][usable]}).dropna()
    x = x[x.p > 0]
    if x.empty:
        return np.array([]), np.array([]), np.array([])
    x["bin"] = (x.w * 2).round() / 2
    for _ in range(2):
        g = x.groupby("bin").p
        med, mad = g.transform("median"), g.transform(lambda v: (v - v.median()).abs().median())
        x = x[(x.p - med).abs() <= 3.5 * 1.4826 * mad.clip(lower=RATED_KW * 0.01)]
    g = x.groupby("bin").p.agg(["median", "size", lambda v: 1.4826 * (v - v.median()).abs().median()])
    g.columns = ["median", "size", "spread"]
    g = g[g["size"] >= max(3, len(x) // 5000)]
    return g.index.values.astype(float), g["median"].cummax().values, g["spread"].values


def attribute(df, st):
    """Assign exactly one cause to every interval (highest priority wins)."""
    stops = st[(st.status == "Stop") & st.end.notna()]
    df["stop_cause"] = overlay(df.index, stops, stops.cause.values)
    touched = pd.Series(overlay(df.index, stops, stops.cause.values, min_cover=0.05), index=df.index, dtype=object)
    icing = st[st.end.notna() & st.message.astype(str).str.contains("Icing|Anemometer defect|Vane defect", regex=True)]
    wind_unreliable = pd.Series(overlay(df.index, icing, np.ones(len(icing), dtype=object), min_cover=0.05) == 1, index=df.index)
    low = st[st.message.astype(str).str.contains("Wind < start wind|Absence of wind", regex=True) & st.end.notna()]
    wind_low_log = overlay(df.index, low, np.ones(len(low), dtype=object)) == 1
    # Only warnings that really limit output count; many others run for weeks harmlessly.
    der = st[(st.status == "Warning") & st.end.notna() &
             st.message.astype(str).str.contains("externally reduced|dev. electr", regex=True)]
    derate = overlay(df.index, der, np.ones(len(der), dtype=object)) == 1

    df["pitch"] = df[["pitch_a", "pitch_b", "pitch_c"]].mean(axis=1)
    has_stop = df["stop_cause"].notna()
    usable = ~has_stop & ~derate & df["pitch"].fillna(0).lt(45) & df["wind"].gt(0)
    bins, curve, spread = fit_power_curve(df, usable)
    w = df["wind_adj"].fillna(df["wind"]).values
    if len(bins) >= 8:
        exp = np.interp(w, bins, curve, left=0.0)
        exp[np.isnan(w)] = np.nan
        scatter = np.interp(w, bins, spread)
    else:  # too little data to learn a curve (e.g. the 300-row sample)
        exp = df["pot_default"].values.astype(float)
        scatter = np.zeros(len(df))
    exp = pd.Series(exp, index=df.index, dtype="float32")
    exp[(df["wind"] < CUT_IN) | (df["wind"] > CUT_OUT)] = 0
    # An iced or faulty nacelle anemometer misreports wind, so use the neighbours' estimate.
    bad_wind = df["stop_cause"].eq("stop_sensor") | df["wind"].isna() | wind_unreliable
    exp = exp.where(~bad_wind, df["pot_ref"])
    df["expected"] = exp

    p = df["power"]
    idle = p < 0.01 * RATED_KW
    material = exp > 0.05 * RATED_KW
    # Real shortfall only: beyond both 20% and the normal scatter of that wind-speed bin.
    short = p < exp - np.maximum(0.2 * exp, 3.5 * np.nan_to_num(scatter))
    # A logged Stop while the turbine plainly generates is a log error, not lost power.
    conflict = has_stop & (p > 0.5 * exp) & (exp > 0.1 * RATED_KW)
    df.loc[conflict, "stop_cause"] = None
    partial = df["stop_cause"].isna() & touched.notna() & idle & material
    df.loc[partial, "stop_cause"] = touched[partial]
    has_stop = df["stop_cause"].notna()
    after_stop = has_stop.shift(1, fill_value=False).rolling(3, min_periods=1).max().astype(bool)
    vane_1h = df["vane"].abs().rolling(6, min_periods=3).median()
    s = pd.Series("normal", index=df.index, dtype=object)
    choices = [  # applied lowest priority first so later lines override earlier ones
        (short & (exp > 0.1 * RATED_KW), "underperf_unknown"),
        (short & (exp > 0.1 * RATED_KW) & ((df.wind_s1 - df.wind_s2).abs() > 2), "underperf_wind_sensor"),
        (short & (exp > 0.1 * RATED_KW) & (vane_1h > 15), "underperf_yaw_misalignment"),
        (short & (exp > 0.1 * RATED_KW) & (df.t_ambient < 2), "underperf_icing_suspect"),
        # Controller told to stay well below what the wind allows, and the turbine obeyed.
        ((df["setpoint"] < 0.8 * exp) & (p < 0.8 * exp) & (p <= df["setpoint"] + 0.05 * RATED_KW) & (exp > 0.1 * RATED_KW), "curtailed"),
        (short & after_stop, "restart_ramp"),  # the setpoint also ramps up after every stop
        (idle & material, "unlogged_stop"),
        (pd.Series(derate, index=df.index) & (p < 0.9 * exp), "derated"),
        (idle & (df.wind > CUT_OUT), "high_wind"),
        (idle & ((df.wind < CUT_IN) | pd.Series(wind_low_log, index=df.index)), "low_wind"),
    ]
    for mask, name in choices:
        s[mask.fillna(False).astype(bool)] = name
    s[has_stop] = df["stop_cause"][has_stop]
    s[conflict] = "log_conflict"
    s[p.isna()] = "data_gap"
    df["state"] = s.astype("category")
    df["lost_kwh"] = ((exp - p).clip(lower=0) / 6).astype("float32")
    # Half of healthy points sit below a median curve by definition; that is not loss.
    df.loc[s.isin(["normal", "low_wind", "log_conflict"]), "lost_kwh"] = 0
    df.loc[p.isna(), "lost_kwh"] = np.nan
    return df


def mark_farmwide_curtailment(frames, share=0.5):
    """Curtailment on at least half the reporting turbines at once is a farm-level limit."""
    if len(frames) < 3:
        return
    states = pd.DataFrame({t: f["state"].astype(str) for t, f in frames.items()})
    reporting = pd.DataFrame({t: f["power"].notna() for t, f in frames.items()}).sum(axis=1)
    curtailed = states == "curtailed"
    farmwide = curtailed.sum(axis=1) >= np.maximum(3, share * reporting)
    for t, f in frames.items():
        s = f["state"].astype(str)
        hit = farmwide.reindex(f.index, fill_value=False) & s.eq("curtailed")
        f["state"] = s.where(~hit, "curtailed_farmwide").astype("category")


def build_events(df, st, turbine):
    """Merge runs of one state into events and attach the logged messages."""
    rows = []
    for state in set(df["state"].astype(str)) - {"normal", "low_wind"}:
        mask = (df["state"] == state).values
        # bridge a single-interval gap inside an event
        bridged = pd.Series(mask).rolling(3, center=True, min_periods=1).sum().ge(2).values & ~mask
        run = mask | bridged
        ids = np.cumsum(np.r_[True, run[1:] != run[:-1]])
        for _, idx in pd.Series(np.arange(len(df)))[run].groupby(ids[run]):
            a, b = idx.iloc[0], idx.iloc[-1]
            if state.startswith("underperf") and b - a + 1 < 3:
                continue
            seg = df.iloc[a:b + 1]
            t0, t1 = seg.index[0], seg.index[-1] + pd.Timedelta(seconds=STEP_S)
            log = st[(st.status != "Informational") & (st.start < t1) & (st.end.fillna(st.start) >= t0)]
            rows.append({"turbine": turbine, "start": t0, "end": t1, "hours": (t1 - t0).total_seconds() / 3600,
                         "cause": state, "mean_wind": seg["wind"].mean(), "mean_power": seg["power"].mean(),
                         "lost_kwh": seg["lost_kwh"].sum(), "logged_messages": "; ".join(pd.unique(log.message)[:6])})
    return pd.DataFrame(rows, columns=["turbine", "start", "end", "hours", "cause", "mean_wind",
                                       "mean_power", "lost_kwh", "logged_messages"])


# ---------------------------------------------------------------- normal-behaviour models
def nbm_features(df):
    x = df.copy()
    x["power_1h"] = x["power"].rolling(6, min_periods=1).mean()
    x["power_6h"] = x["power"].rolling(36, min_periods=1).mean()
    x["t_ambient_6h"] = x["t_ambient"].rolling(36, min_periods=1).mean()
    return x[NBM_DRIVERS]


def robust_scale(a):
    med = np.nanmedian(a)
    return med, max(1.4826 * np.nanmedian(np.abs(a - med)), 1e-3)


def run_nbm(frames):
    """
    Out-of-turbine prediction: each turbine is scored by a model trained on the
    others, so a slow fault cannot be absorbed into its own 'normal' and warm
    months are always represented. With <3 turbines it uses held-out time blocks.
    Returns {turbine: DataFrame of robust z-scores}.
    """
    rng = np.random.default_rng(SEED)
    turbines = list(frames)
    X = {t: nbm_features(frames[t]) for t in turbines}
    z = {t: pd.DataFrame(index=frames[t].index) for t in turbines}
    use_loto = len(turbines) >= 3
    n_groups = min(5, len(turbines)) if use_loto else 6
    for target in NBM_TARGETS:
        parts = []
        for t in turbines:
            ok = (frames[t]["state"] == "normal") & frames[t][target].notna() & X[t]["power"].notna()
            d = X[t][ok].copy()
            d["y"] = frames[t][target][ok]
            d["turbine"] = t
            if use_loto:
                d["group"] = turbines.index(t) % n_groups
            else:
                d["group"] = ((d.index - d.index.min()) / (d.index.max() - d.index.min() + pd.Timedelta(seconds=1)) * n_groups).astype(int)
            parts.append(d)
        data = pd.concat(parts)
        if len(data) < MIN_TRAIN_ROWS or (data["y"] == data["y"].round(3).mode().iloc[0]).mean() > 0.5:
            continue  # too little data, or a dead/stuck channel
        for g in range(n_groups):
            tr = data[data.group != g]
            if len(tr) < MIN_TRAIN_ROWS:
                continue
            if len(tr) > MAX_TRAIN_ROWS:
                tr = tr.iloc[rng.choice(len(tr), MAX_TRAIN_ROWS, replace=False)]
            model = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.08, max_leaf_nodes=31, random_state=SEED)
            model.fit(tr[NBM_DRIVERS], tr["y"])
            for t in turbines:
                if use_loto and turbines.index(t) % n_groups != g:
                    continue
                f = frames[t]
                running = ~f["state"].astype(str).str.startswith("stop_") & f["state"].ne("data_gap") & f["power"].gt(0)
                mask = running.values & f[target].notna().values
                if not use_loto:
                    span = (f.index - f.index.min()) / (f.index.max() - f.index.min() + pd.Timedelta(seconds=1))
                    mask &= (span * n_groups).astype(int).values == g
                if mask.sum() == 0:
                    continue
                res = pd.Series(np.nan, index=f.index, dtype="float32") if target not in z[t] else z[t][target]
                res = res.copy()
                res[mask] = f[target].values[mask] - model.predict(X[t][mask])
                z[t][target] = res
    # Sensors have turbine-specific offsets: scale against each turbine's own first quarter.
    for t in turbines:
        for c in z[t]:
            r = z[t][c].values.astype(float)
            base = r[: max(len(r) // 4, 1)]
            if np.isfinite(base).sum() < 50:
                base = r
            if np.isfinite(base).sum() < 10:
                z[t][c] = np.nan
                continue
            med, scale = robust_scale(base)
            z[t][c] = ((r - med) / scale).astype("float32")
    # Remove what every turbine does at once (weather the drivers miss).
    if len(turbines) >= 3:
        for c in NBM_TARGETS:
            have = [t for t in turbines if c in z[t]]
            if len(have) >= 3:
                common = pd.concat([z[t][c] for t in have], axis=1).median(axis=1)
                for t in have:
                    z[t][c] = (z[t][c] - common).astype("float32")
    return z


def find_alarms(z, status, threshold=6.0, min_bins=18):
    """Sustained deviations: EWMA(6h) of z, rescaled for autocorrelation, for >=3h."""
    rows = []
    for t, zt in z.items():
        for c in zt:
            e = zt[c].ewm(span=36, ignore_na=True, min_periods=12).mean()
            e = e.where(zt[c].notna())
            med, scale = robust_scale(e.values.astype(float)) if e.notna().sum() > 50 else (0, np.nan)
            if not np.isfinite(scale):
                continue
            score = (e - med) / scale
            hot = score.abs().ge(threshold).values
            hot_filled = pd.Series(hot).rolling(7, center=True, min_periods=1).max().astype(bool).values
            ids = np.cumsum(np.r_[True, hot_filled[1:] != hot_filled[:-1]])
            for _, idx in pd.Series(np.arange(len(hot)))[hot_filled].groupby(ids[hot_filled]):
                if hot[idx.values].sum() < min_bins:
                    continue
                seg = score.iloc[idx.values]
                rows.append({"turbine": t, "sensor": c, "start": seg.index[0], "end": seg.index[-1],
                             "hours": len(seg) / 6, "peak_score": seg.abs().max(),
                             "direction": "high" if seg.mean() > 0 else "low"})
    alarms = pd.DataFrame(rows)
    if alarms.empty:
        return alarms, np.nan, np.nan
    faults = {t: s[s.cause.isin(["stop_fault", "stop_sensor"])] for t, s in status.items()}
    lead, msg = [], []
    for r in alarms.itertuples():
        f = faults[r.turbine]
        n = f[(f.start >= r.start) & (f.start <= r.end + pd.Timedelta(days=7))]
        lead.append((n.start.iloc[0] - r.start).total_seconds() / 3600 if len(n) else np.nan)
        msg.append(n.message.iloc[0] if len(n) else "")
    alarms["lead_h_to_fault"], alarms["next_fault"] = lead, msg
    # Base rate: how often would a random moment be followed by a fault within 7 days?
    hit, n = 0, 0
    rng = np.random.default_rng(SEED)
    for t, zt in z.items():
        for ts in rng.choice(zt.index.values, 500):
            n += 1
            f = faults[t].start.values
            hit += ((f >= ts) & (f <= ts + np.timedelta64(7, "D"))).any()
    return alarms.sort_values("peak_score", ascending=False), alarms.lead_h_to_fault.notna().mean(), hit / n


def multivariate_scores(frames, z):
    """PCA reconstruction error and Isolation Forest on weather-free residuals."""
    usable = [c for c in NBM_TARGETS if all(c in z[t] for t in z)]
    if not usable:
        return pd.DataFrame(), pd.DataFrame()
    rng = np.random.default_rng(SEED)
    mats = {t: z[t][usable].clip(-10, 10) for t in z}
    fit = pd.concat(m[(frames[t]["state"] == "normal") & m.notna().mean(axis=1).ge(0.8)] for t, m in mats.items()).fillna(0)
    if len(fit) < MIN_TRAIN_ROWS:
        return pd.DataFrame(), pd.DataFrame()
    if len(fit) > MAX_TRAIN_ROWS:
        fit = fit.iloc[rng.choice(len(fit), MAX_TRAIN_ROWS, replace=False)]
    pca = PCA(n_components=0.9, random_state=SEED).fit(fit.values)
    iso = IsolationForest(n_estimators=200, max_samples=4096, random_state=SEED, n_jobs=-1).fit(fit.values)
    fit_spe = ((fit.values - pca.inverse_transform(pca.transform(fit.values))) ** 2).sum(axis=1)
    spe_lim = np.quantile(fit_spe, 0.995)
    iso_lim = np.quantile(-iso.score_samples(fit.values), 0.995)
    daily, top = [], []
    for t, m in mats.items():
        ok = m.notna().mean(axis=1).ge(0.8).values
        if ok.sum() == 0:
            continue
        v = m[ok].fillna(0).values
        recon_err = v - pca.inverse_transform(pca.transform(v))
        d = pd.DataFrame({"spe": (recon_err ** 2).sum(axis=1), "iso": -iso.score_samples(v)}, index=m.index[ok])
        d["spe_alarm"], d["iso_alarm"] = d.spe > spe_lim, d.iso > iso_lim
        day = d.resample("D").agg({"spe": "mean", "iso": "mean", "spe_alarm": "mean", "iso_alarm": "mean"})
        day["turbine"] = t
        day["top_contributor"] = pd.Series(np.array(usable)[(recon_err ** 2).argmax(axis=1)], index=d.index).resample("D").agg(
            lambda x: x.mode().iloc[0] if len(x) else "")
        daily.append(day.reset_index(names="date"))
        top.append(pd.DataFrame({"turbine": t, "sensor": usable, "share_of_anomaly": (recon_err[d.spe_alarm.values] ** 2).sum(axis=0) / max((recon_err[d.spe_alarm.values] ** 2).sum(), 1e-9)}))
    return pd.concat(daily), pd.concat(top).sort_values("share_of_anomaly", ascending=False)


# ---------------------------------------------------------------- SHM indicators
def health_indicators(df):
    normal = df["state"] == "normal"
    h = pd.DataFrame(index=df.index)
    h["power_ratio"] = (df["power"] / df["expected"]).where(df["expected"] > 0.1 * RATED_KW)
    h["wind_sensor_gap"] = (df.wind_s1 - df.wind_s2).abs()
    h["yaw_error_abs"] = df["vane"].abs()
    pitch = df[["pitch_a", "pitch_b", "pitch_c"]]
    h["pitch_spread"] = pitch.max(axis=1) - pitch.min(axis=1)
    cur = df[["i_l1", "i_l2", "i_l3"]]
    h["current_imbalance"] = (cur.max(axis=1) - cur.min(axis=1)) / cur.mean(axis=1).where(lambda v: v > 50)
    volt = df[["v_l1", "v_l2", "v_l3"]]
    h["voltage_imbalance"] = (volt.max(axis=1) - volt.min(axis=1)) / volt.mean(axis=1).where(lambda v: v > 50)
    h["gear_ratio"] = (df.gen_rpm / df.rotor_rpm).where(df.power > 200)
    h["gen_bearing_delta"] = df.t_gen_front - df.t_gen_rear
    h["pitch_motor_current_spread"] = df[["i_pitch_1", "i_pitch_2", "i_pitch_3"]].max(axis=1) - df[["i_pitch_1", "i_pitch_2", "i_pitch_3"]].min(axis=1)
    h["tower_x_std"], h["tower_y_std"] = df.tower_x_std, df.tower_y_std
    h["drive_acc"] = df.drive_acc
    return h.where(normal).astype("float32")


def fleet_drift(frames):
    """Weekly turbine-minus-fleet difference cancels weather, then a robust trend test."""
    weekly = {t: health_indicators(f).resample("W").median() for t, f in frames.items()}
    long = pd.concat(w.assign(turbine=t).reset_index(names="week") for t, w in weekly.items())
    rows = []
    if len(frames) >= 3:
        for ind in [c for c in long.columns if c not in ("week", "turbine")]:
            wide = long.pivot(index="week", columns="turbine", values=ind)
            dev = wide.sub(wide.median(axis=1), axis=0)
            for t in dev:
                y = dev[t].dropna()
                if len(y) < 8:
                    continue
                x = (y.index - y.index[0]).days.values / 7
                slope = stats.theilslopes(y.values, x)[0]
                tau, p = stats.kendalltau(x, y.values)
                noise = 1.4826 * np.median(np.abs(y - y.median())) or np.nan
                rows.append({"indicator": ind, "turbine": t, "slope_per_week": slope, "kendall_tau": tau, "p": p,
                             "offset_from_fleet": y.median(), "total_change_in_noise_units": slope * x[-1] / noise})
    drift = pd.DataFrame(rows)
    if not drift.empty:
        drift = drift.dropna(subset=["p"])  # constant series have no trend test
        drift["q"] = bh_fdr(drift.p.values)
        drift = drift.sort_values("q")
    return long, drift


def wear_summary(frames):
    """Gearbox debris, fatigue proxy, and tower vibration by rotor speed."""
    rows, debris, curves = [], {}, {}
    for t, f in frames.items():
        c = f["metal_counter"].ffill()
        inc = c.diff().clip(lower=0).fillna(0)
        daily = inc.resample("D").sum().cumsum()
        debris[t] = daily
        rng_x, rng_y = f.tower_x_max - f.tower_x_min, f.tower_y_max - f.tower_y_min
        # Basquin-style proxy with Wöhler exponent m=4 for steel. Relative comparison only.
        dmg = (rng_x ** 4 + rng_y ** 4)
        run = f["power"].gt(0) & f["tower_x_std"].notna() & f["rotor_rpm"].between(6, 18)
        b = f.loc[run, "tower_x_std"].groupby((f.loc[run, "rotor_rpm"] * 4).round() / 4)
        med, n = b.median(), b.size()
        curves[t] = med[n >= max(20, n.sum() // 2000)]
        rows.append({"turbine": t, "metal_particles_added": inc.sum(), "days": (f.index[-1] - f.index[0]).days,
                     "fatigue_proxy": dmg.sum()})
    out = pd.DataFrame(rows)
    out["particles_per_30d"] = out.metal_particles_added / out.days.clip(lower=1) * 30
    out["fatigue_relative_to_fleet"] = out.fatigue_proxy / out.fatigue_proxy.mean()
    out = out.drop(columns="fatigue_proxy")
    return out, pd.DataFrame(debris), curves


# ---------------------------------------------------------------- correlations and precursors
def bh_fdr(p):
    p = np.asarray(p, float)
    order = np.argsort(p)
    ranked = p[order] * len(p) / (np.arange(len(p)) + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1].clip(max=1)
    out = np.empty(len(p))
    out[order] = q
    return out


def pairs_table(corr):
    u = corr.where(np.triu(np.ones(corr.shape, bool), 1)).stack().rename("spearman").reset_index()
    u.columns = ["a", "b", "spearman"]
    return u.reindex(u.spearman.abs().sort_values(ascending=False).index)


def correlations(frames, z):
    """Raw correlation is mostly 'wind drives everything'; residual correlation is the useful one."""
    rng = np.random.default_rng(SEED)
    cols = ["power", "wind", "rotor_rpm", "pitch", "t_ambient"] + NBM_TARGETS
    raw = pd.concat(f.loc[f["state"] == "normal", cols] for f in frames.values())
    if len(raw) > MAX_TRAIN_ROWS:
        raw = raw.iloc[rng.choice(len(raw), MAX_TRAIN_ROWS, replace=False)]
    raw_pairs = pairs_table(raw.corr(method="spearman", min_periods=100)) if len(raw) > 100 else pd.DataFrame()
    res = pd.concat(z.values())
    if res.empty or res.shape[1] < 2 or len(res.dropna(how="all")) < 100:
        return raw_pairs, pd.DataFrame()
    res = res.dropna(how="all")
    if len(res) > MAX_TRAIN_ROWS:
        res = res.iloc[rng.choice(len(res), MAX_TRAIN_ROWS, replace=False)]
    res_pairs = pairs_table(res.corr(method="spearman", min_periods=100)).head(40).copy()
    # Lag test on hourly means. Positive best_lag_h means b follows a.
    hourly = {t: zt.resample("h").mean() for t, zt in z.items()}
    lags = np.arange(-12, 13)
    best, value = [], []
    for r in res_pairs.itertuples():
        curve = [np.nanmean([h[r.a].corr(h[r.b].shift(-l), min_periods=100) for h in hourly.values()]) for l in lags]
        i = int(np.nanargmax(np.abs(curve)))
        best.append(lags[i]), value.append(curve[i])
    res_pairs["best_lag_h"], res_pairs["corr_at_best_lag"] = best, value
    return raw_pairs, res_pairs


def status_sequences(status, window="1h"):
    """Which Stop/Warning codes reliably follow another code? Lift >1 suggests a cascade."""
    win = pd.Timedelta(window)
    follow, a_n, b_n = {}, {}, {}
    hours = 0.0
    for st in status.values():
        s = st[st.status.isin(["Stop", "Warning"])].sort_values("start")
        if s.empty:
            continue
        hours += (s.start.max() - s.start.min()).total_seconds() / 3600
        times, msgs = s.start.values, s.message.values
        for i, (ts, m) in enumerate(zip(times, msgs)):
            a_n[m] = a_n.get(m, 0) + 1
            b_n[m] = b_n.get(m, 0) + 1
            j = np.searchsorted(times, ts + win.to_timedelta64(), "right")
            for b in set(msgs[i + 1:j]) - {m}:
                follow[(m, b)] = follow.get((m, b), 0) + 1
    if not hours:
        return pd.DataFrame()
    rows = []
    span = win.total_seconds() / 3600
    for (a, b), n in follow.items():
        if n < 5:
            continue
        base = 1 - np.exp(-b_n[b] / hours * span)
        p = stats.binomtest(n, a_n[a], base, alternative="greater").pvalue
        rows.append({"first": a, "then": b, "n_followed": n, "n_first": a_n[a], "prob": n / a_n[a], "lift": n / a_n[a] / base, "p": p})
    out = pd.DataFrame(rows)
    if not out.empty:
        out["q"] = bh_fdr(out.p.values)
        out = out.sort_values(["q", "lift"], ascending=[True, False])
    return out


def precursors(z, status, hours_before=24):
    """Compare each sensor in the hours before a first fault with quiet control periods."""
    rng = np.random.default_rng(SEED)
    window = pd.Timedelta(hours=hours_before)
    pre, ctrl = [], []
    for t, zt in z.items():
        if zt.shape[1] == 0:
            continue
        stops = status[t][status[t].status == "Stop"].start.sort_values()
        f = status[t][status[t].cause.isin(["stop_fault", "stop_sensor"])]
        fault_times = f.start.sort_values()
        for r in f.itertuples():
            earlier = fault_times[(fault_times < r.start) & (fault_times >= r.start - pd.Timedelta(hours=24))]
            if len(earlier):  # a repeat fault's history is contaminated by the earlier stop
                continue
            seg = zt[(zt.index >= r.start - window) & (zt.index < r.start)]
            if seg.notna().sum().sum() >= 12:
                pre.append(seg.mean().to_frame().T.assign(group=r.subsystem))
        stop_t = stops.values
        for ts in rng.choice(zt.index.values, 300):
            if stop_t.size and (np.abs(stop_t - ts) < np.timedelta64(72, "h")).any():
                continue
            seg = zt[(zt.index >= ts - window.to_timedelta64()) & (zt.index < ts)]
            if seg.notna().sum().sum() >= 12:
                ctrl.append(seg.mean())
    if not pre or len(ctrl) < 20:
        return pd.DataFrame()
    pre, ctrl = pd.concat(pre), pd.DataFrame(ctrl)
    rows = []
    groups = [("all_faults", pre)] + [(g, d) for g, d in pre.groupby("group") if len(d) >= 3]
    for name, d in groups:
        for c in ctrl.columns:
            a, b = d[c].dropna().abs(), ctrl[c].dropna().abs()
            if len(a) < 3:
                continue
            p = stats.mannwhitneyu(a, b, alternative="greater").pvalue
            rows.append({"fault_group": name, "sensor": c, "n_faults": len(a), "mean_z_before_fault": d[c].mean(),
                         "abs_z_before_fault": a.median(), "abs_z_control": b.median(), "p": p})
    out = pd.DataFrame(rows)
    if not out.empty:
        out["q"] = bh_fdr(out.p.values)
        out = out.sort_values("q")
    return out


def reliability(status):
    """Weibull fit on times between faults. Shape >1 wear-out, <1 early-life/clustered."""
    rows = []
    all_stops = pd.concat(s.assign(turbine=t) for t, s in status.items())
    f = all_stops[all_stops.cause.isin(["stop_fault", "stop_sensor"])]
    groups = [("all_faults", f)] + list(f.groupby("subsystem"))
    for name, d in groups:
        gaps = np.concatenate([g.start.sort_values().diff().dt.total_seconds().dropna().values / 3600 for _, g in d.groupby("turbine")]) if len(d) else np.array([])
        gaps = gaps[gaps > 0]
        if len(gaps) < 10:
            continue
        k, _, scale = stats.weibull_min.fit(gaps, floc=0)
        rows.append({"group": name, "n_intervals": len(gaps), "mean_h_between": gaps.mean(), "weibull_shape": k, "weibull_scale_h": scale})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- figures
INK, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]


def make_figures(frames, attribution, z, debris, curves, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap
    plt.rcParams.update({"figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "text.color": INK, "axes.labelcolor": MUTED,
                         "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": GRID, "axes.grid": True, "grid.color": GRID,
                         "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
                         "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False})
    # 1. Lost energy by cause
    a = attribution[~attribution.state.isin(NO_LOSS_STATES)]
    if not a.empty and a.lost_kwh.sum() > 0:
        pivot = a.pivot_table(index="turbine", columns="state", values="lost_kwh", aggfunc="sum", fill_value=0) / 1000
        order = pivot.sum().sort_values(ascending=False).index
        keep = list(order[:7])
        plot = pivot[keep].copy()
        if len(order) > 7:
            plot["other causes"] = pivot[order[7:]].sum(axis=1)
        fig, ax = plt.subplots(figsize=(10, 0.65 * len(plot) + 2.6))
        left = np.zeros(len(plot))
        for i, c in enumerate(plot.columns):
            ax.barh(plot.index.astype(str), plot[c], left=left, color=SERIES[i], edgecolor=SURFACE, linewidth=2, height=0.62, label=c.replace("_", " "))
            left += plot[c].values
        ax.set_title("Energy lost by cause")
        ax.set_xlabel("Lost energy (MWh)"), ax.set_ylabel("Turbine")
        ax.grid(axis="y", visible=False), ax.invert_yaxis(), ax.set_axisbelow(True)
        ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.32 if len(plot) < 4 else -0.2), fontsize=9)
        fig.tight_layout(), fig.savefig(out / "lost_energy_by_cause.png", dpi=150, bbox_inches="tight"), plt.close(fig)
    # 2. Power curves
    n = len(frames)
    cols = 3 if n <= 6 else 5
    rows = int(np.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(4.4 * cols, 3.4 * rows), sharex=True, sharey=True, squeeze=False)
    for ax in axes.ravel()[n:]:
        ax.axis("off")
    for ax, (t, f) in zip(axes.ravel(), frames.items()):
        s = f["state"].astype(str)
        groups = [("Normal", s == "normal", SERIES[0]), ("Underperforming or derated", s.str.startswith("underperf") | s.eq("derated"), SERIES[1]),
                  ("Stopped or restarting", s.str.startswith("stop_") | s.isin(["unlogged_stop", "restart_ramp"]), SERIES[2])]
        for name, m, col in groups:
            ax.scatter(f["wind"][m], f["power"][m], s=2, alpha=0.3, color=col, linewidths=0, rasterized=True, label=name)
        ax.set_title(f"Turbine {t}")
    handles = [plt.Line2D([], [], ls="", marker="o", ms=7, color=c, label=l) for l, c in [("Normal", SERIES[0]), ("Underperforming or derated", SERIES[1]), ("Stopped or restarting", SERIES[2])]]
    fig.legend(handles=handles, ncol=3, loc="lower center", fontsize=10)
    fig.supxlabel("Wind speed (m/s)", y=0.055, fontsize=10, color=MUTED), fig.supylabel("Power (kW)", fontsize=10, color=MUTED)
    fig.tight_layout(rect=(0, 0.08, 1, 1)), fig.savefig(out / "power_curves.png", dpi=150), plt.close(fig)
    # 3. Weekly sensor deviation heatmap
    weekly = [zt.resample("W").median().assign(turbine=t) for t, zt in z.items() if zt.shape[1] > 0]
    if weekly and len(pd.concat(weekly)) > 8:
        long = pd.concat(weekly).drop(columns="turbine")
        sensors = long.columns.tolist()
        cmap = LinearSegmentedColormap.from_list("div", [SERIES[0], "#f0efec", SERIES[7]])
        ncol = min(len(weekly), 5)
        nrow = int(np.ceil(len(weekly) / ncol))
        fig, axes = plt.subplots(nrow, ncol, figsize=(2.9 * ncol + 1.8, (0.27 * len(sensors) + 1.2) * nrow), sharey=True, squeeze=False)
        for ax in axes.ravel()[len(weekly):]:
            ax.axis("off")
        for ax, w in zip(axes.ravel(), weekly):
            t = w.pop("turbine").iloc[0]
            im = ax.imshow(w.values.T, aspect="auto", cmap=cmap, vmin=-5, vmax=5, interpolation="nearest")
            ax.set_title(f"Turbine {t}"), ax.grid(False)
            step = max(1, len(w) // 3)
            ax.set_xticks(np.arange(0, len(w), step), [d.strftime("%b %d") for d in w.index[::step]], fontsize=8)
            ax.set_yticks(range(len(sensors)), [c.replace("_", " ") for c in sensors], fontsize=8)
        fig.colorbar(im, ax=axes.ravel().tolist(), shrink=0.6, label="Weekly median deviation (z)")
        fig.savefig(out / "sensor_deviation_heatmap.png", dpi=150, bbox_inches="tight"), plt.close(fig)
    # 4. Gearbox debris
    if debris.sum().sum() > 0:
        fig, ax = plt.subplots(figsize=(9, 4.4))
        ranked = debris.iloc[-1].sort_values(ascending=False).index.tolist()
        top = ranked if debris.shape[1] <= 8 else ranked[:5]  # others recede to grey
        for t in debris:
            if t not in top:
                ax.plot(debris.index, debris[t], color="#c3c2b7", lw=1.2)
        for i, t in enumerate(top):
            ax.plot(debris.index, debris[t], color=SERIES[i], lw=2, label=f"T{t}")
            ax.annotate(f"T{t}", (debris.index[-1], debris[t].iloc[-1]), xytext=(6, 0), textcoords="offset points", va="center", fontsize=9, color=INK)
        ax.set_title("Cumulative metal particles in gear oil"), ax.set_ylabel("Particles added since start"), ax.grid(axis="x", visible=False), ax.legend(ncol=len(top))
        fig.autofmt_xdate(), fig.tight_layout(), fig.savefig(out / "metal_particles.png", dpi=150), plt.close(fig)
    # 5. Tower vibration against rotor speed
    if any(len(c) > 3 for c in curves.values()):
        fig, ax = plt.subplots(figsize=(9, 4.4))
        for i, (t, c) in enumerate(curves.items()):
            if len(curves) > 8:
                ax.plot(c.index, c.values, color="#c3c2b7", lw=1.2)
            else:
                ax.plot(c.index, c.values, color=SERIES[i], lw=2, label=f"T{t}")
        ax.set_title("Tower X-axis vibration against rotor speed"), ax.set_xlabel("Rotor speed (RPM)")
        ax.set_ylabel("Median tower acceleration std (mm/s²)"), ax.grid(axis="x", visible=False)
        (ax.legend(ncol=len(curves)) if len(curves) <= 8 else None), fig.tight_layout(), fig.savefig(out / "tower_vibration_vs_rpm.png", dpi=150), plt.close(fig)


# ---------------------------------------------------------------- main
def markdown_table(df, n=12):
    if df is None or df.empty:
        return "_Not enough data._\n"
    d = df.head(n).copy()
    for c in d.select_dtypes("number"):
        d[c] = d[c].map(lambda v: "" if pd.isna(v) else (f"{v:.3g}" if abs(v) < 1000 else f"{v:,.0f}"))
    rows = ["| " + " | ".join(map(str, d.columns)) + " |", "|" + "---|" * len(d.columns)]
    rows += ["| " + " | ".join(map(str, r)) + " |" for r in d.values]
    return "\n".join(rows) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, help="folder of Greenbyte CSVs, or one csv/xlsx")
    ap.add_argument("--out", default="results")
    a = ap.parse_args()
    out = Path(a.out)
    (out / "cache").mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)

    print("1/6 Loading")
    frames, status = load_all(a.data, out / "cache")

    print("2/6 Attributing every interval to a cause")
    for t in frames:
        frames[t] = attribute(frames[t], status[t])
    mark_farmwide_curtailment(frames)
    events = [build_events(frames[t], status[t], t) for t in frames]
    events = pd.concat(events).sort_values("lost_kwh", ascending=False)
    events.to_csv(out / "events.csv", index=False)
    attribution = pd.concat(f.groupby("state", observed=True).agg(intervals=("power", "size"), lost_kwh=("lost_kwh", "sum")).reset_index().assign(turbine=t) for t, f in frames.items())
    attribution["hours"] = attribution.intervals / 6
    attribution[["turbine", "state", "hours", "lost_kwh"]].to_csv(out / "lost_energy_by_cause.csv", index=False)
    check = pd.concat(f[["lost_kwh", "gb_lost_total"]] for f in frames.values()).dropna()
    agreement = check.lost_kwh.corr(check.gb_lost_total) if len(check) > 10 else np.nan
    pd.concat(pd.DataFrame({"turbine": t, "signal": list(SIGNALS), "missing_share": [f[c].isna().mean() for c in SIGNALS],
                            "most_common_value_share": [f[c].value_counts(normalize=True).iloc[0] if f[c].notna().any() else np.nan for c in SIGNALS]})
              for t, f in frames.items()).to_csv(out / "sensor_quality.csv", index=False)

    print("3/6 Normal-behaviour models")
    z = run_nbm(frames)
    alarms, alarm_hit, base_rate = find_alarms(z, status)
    alarms.to_csv(out / "nbm_alarms.csv", index=False)
    daily, contributors = multivariate_scores(frames, z)
    daily.to_csv(out / "daily_multivariate_health.csv", index=False)
    contributors.to_csv(out / "anomaly_contributors.csv", index=False)

    print("4/6 Fleet drift and SHM indicators")
    weekly, drift = fleet_drift(frames)
    weekly.to_csv(out / "health_indicators_weekly.csv", index=False)
    drift.to_csv(out / "fleet_drift.csv", index=False)
    wear, debris, curves = wear_summary(frames)
    wear.to_csv(out / "wear_summary.csv", index=False)

    print("5/6 Correlations, sequences, precursors, reliability")
    raw_pairs, res_pairs = correlations(frames, z)
    raw_pairs.to_csv(out / "correlations_raw.csv", index=False)
    res_pairs.to_csv(out / "correlations_weather_removed.csv", index=False)
    seq = status_sequences(status)
    seq.to_csv(out / "status_sequences.csv", index=False)
    pre = precursors(z, status)
    pre.to_csv(out / "precursors.csv", index=False)
    rel = reliability(status) if any(len(s) for s in status.values()) else pd.DataFrame()
    rel.to_csv(out / "reliability.csv", index=False)

    print("6/6 Figures and report")
    make_figures(frames, attribution, z, debris, curves, out)
    fleet = attribution.groupby("state", as_index=False, observed=True)[["hours", "lost_kwh"]].sum().sort_values("lost_kwh", ascending=False)
    span = pd.concat(pd.Series([f.index[0], f.index[-1]]) for f in frames.values())
    lines = [f"# SCADA analysis report\n\nTurbines: {', '.join(map(str, frames))}. Period {span.min()} to {span.max()}.\n",
             f"Our lost-energy estimate against Greenbyte's `Lost Production Total`, per interval: r = {agreement:.3f}. Totals: ours {check.lost_kwh.sum() / 1000:,.0f} MWh, Greenbyte {check.gb_lost_total.sum() / 1000:,.0f} MWh.\n",
             "## Hours and energy lost by cause\n", markdown_table(fleet, 25),
             "## Largest loss events\n", markdown_table(events[["turbine", "start", "hours", "cause", "mean_wind", "lost_kwh", "logged_messages"]], 15),
             f"## Sensor alarms\n\n{len(alarms)} alarms." + (f" Share followed by a logged fault within 7 days: {alarm_hit:.1%}; same measure at random times: {base_rate:.1%}.\n" if len(alarms) else "\n"),
             markdown_table(alarms, 15), "## Fleet drift (FDR q < 0.05, biggest change first)\n",
             markdown_table(drift[drift.q < 0.05].sort_values("total_change_in_noise_units", key=np.abs, ascending=False) if not drift.empty else drift, 15),
             "## Wear summary\n", markdown_table(wear, 20),
             "## Correlations with weather removed\n", markdown_table(res_pairs, 15),
             "## Fault sequences\n", markdown_table(seq, 12), "## Fault precursors\n", markdown_table(pre, 12), "## Reliability\n", markdown_table(rel, 12)]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Done. See {out / 'report.md'}")


if __name__ == "__main__":
    main()
