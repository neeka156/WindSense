# WindSense

Sensor fusion and fault diagnosis for wind farm maintenance, using SCADA data, controller logs and weather data from the Penmanshiel wind farm (14 Senvion MM82 turbines, January 2019 to June 2021).

This repository supports the DESE71003 Sensing and Internet of Things coursework report. It holds all the analysis code, the result tables behind every figure and table in the report, and the WindSense dashboard.

## 1. Open the dashboard (no installation)

Double click `fault_replay/index.html`. It runs in any recent browser (Chrome, Safari or Firefox) with no server and no internet connection. All the data it needs is already in `fault_replay/` (about 2 MB).

Things to try:

- T14 on 4 April 2021: a pitch converter fault on the hub.
- T13 on 22 January 2021: anemometer 2 losing trust in the wind fusion panel.

## 2. Get the data

The raw data is not stored here, because of its size. It is openly available from Zenodo:

C. Plumley, "Penmanshiel wind farm data", Zenodo, 2022, doi:[10.5281/zenodo.5946808](https://doi.org/10.5281/zenodo.5946808) (CC-BY-4.0).

1. Download the SCADA zip files for 2019, 2020 and 2021.
2. Unzip them.
3. Put every `Turbine_Data_Penmanshiel_*.csv` and `Status_Penmanshiel_*.csv` file into one folder called `DATA_ALL/` in the repository root. That is 84 files: 14 turbines (WT01 to WT15, there is no WT03) × 3 periods × 2 file types.

The hourly weather comes from the Open-Meteo archive API. It is downloaded automatically on the first run and cached in `results_icing/weather_raw.json`, so later runs make no network calls.

## 3. Install

The code was run with Python 3.10 and these versions:

```bash
pip install pandas==2.1.3 numpy==1.26.2 scipy==1.13.0 scikit-learn==1.5.0 statsmodels==0.15.0 matplotlib==3.8.1 joblib
```

## 4. Rebuild the results

Run these from the repository root, in this order. Each script writes its tables and figures to its own `results_*` folder. The first run builds a cache of the aligned data, so later runs are faster.

```bash
python3 scada_pipeline.py --data DATA_ALL --out results_all        # alignment, lost energy by cause, fleet drift (Sections II, III-A)
python3 fault_analysis.py --data DATA_ALL --out results_all        # fault statistics and warning links (III-A)
python3 sensor_inventory.py --data DATA_ALL --out results_all      # channel audit (II-C)
python3 arr_scada.py --data DATA_ALL --out results_arr             # residuals and CUSUM (IV-B, Table IV)
python3 wind_fusion.py --data DATA_ALL --out results_fusion        # adaptive Kalman wind fusion (IV-C, Fig. 5)
python3 icing_detection.py --data DATA_ALL --out results_icing     # icing warning (IV-D, Table V)
python3 thermal_twin.py --data DATA_ALL --out results_all_twin     # thermal digital twin (VI)
python3 signal_analysis.py --out results_signal                    # coherence and STL (III-C, Fig. 3)
python3 fault_replay/build_data.py                                 # packs all results into the dashboard data files
```

`wind_fusion.py` reuses the cache from `arr_scada.py`, and `icing_detection.py` and `signal_analysis.py` reuse the cache from `scada_pipeline.py`, so keep this order.

On a MacBook Pro (Apple M1, 8 GB RAM), the full pipeline takes about 5.4 minutes, and the residual detector, fusion and icing models take under a minute each once the cache exists.

## 5. Where each result lives

| Folder | Contents |
|---|---|
| `results_all/` | lost energy by cause, fault events, warning links, weekly health indicators, fleet drift trends, channel audit |
| `results_arr/` | residual fits, false alarm rates, synthetic fault results, real event validation, alarm periods |
| `results_fusion/` | source noise estimates, trust weights, fault injection results, logged anemometer episodes |
| `results_icing/` | model comparison (feature ablation), icing episodes, feature importance, cached weather |
| `results_all_twin/` | thermal twin checks, alarms and fault detection results |
| `results_signal/` | coherence bands, STL cycle strength, trend tests |
| `fault_replay/` | the WindSense dashboard and its data files |

## 6. Repository layout

```
scada_pipeline.py      ingestion, alignment, loss attribution, health indicators
fault_analysis.py      fault statistics and warning links from the status log
sensor_inventory.py    channel by channel audit of the SCADA files
arr_scada.py           analytical redundancy residuals and CUSUM detector
wind_fusion.py         three cornered hat noise estimates and adaptive Kalman fusion
icing_detection.py     icing warning from SCADA and weather
thermal_twin.py        grey box thermal digital twin with an extended Kalman filter
signal_analysis.py     coherence, transfer function and STL decomposition
fault_replay/          WindSense dashboard (index.html) and build_data.py
```

## Licence and data

The Penmanshiel data is released by Cubico Sustainable Investments under CC-BY-4.0. The weather data is from Open-Meteo (ERA5 reanalysis).
