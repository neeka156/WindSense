# WindSense

WindSense is an asset monitoring console (dark control room style, with a wireframe digital twin of the turbine) for the Penmanshiel wind farm analysis (14 Senvion MM82 turbines, 10-minute SCADA and the controller status log, January 2019 to June 2021). It replays all 841 logged stops on a turbine diagram, with each fault message mapped to one of 11 components.

## Opening it

Double-click `index.html`. It runs entirely in the browser with no server and no internet connection: fonts are system fonts and the data comes from `faults.js`, `analysis.js` and `series.js` (about 2.1 MB in total). The trend charts need a browser with DecompressionStream (Chrome 80, Safari 16.4, Firefox 113 or later).

A local server also works:

```bash
python3 -m http.server 8765 --directory fault_replay
```

## What it shows

- Fleet figures at the top: turbines running, in a fault stop and in a storm stop at the replay time, plus period totals.
- Playback: play or pause, speed, previous and next fault, and a time slider.
- Timeline for the selected turbine. Bar height is downtime (log scale); hover a bar to see the fault, click to jump there.
- Fleet list: the state of all 14 turbines at the same moment, with energy lost per turbine. Click one to select it.
- Digital twin: a wireframe Senvion MM82 with 11 labelled components. The component a stop came from glows red (fault) or violet (storm stop), and each label shows its stop count. Click a component or its label to jump to its next fault. It is a schematic, not a CAD model.
- Turbine health: time outside logged stops, share of farm energy lost, and share of stops that were storm stops.
- Status card: duration, energy lost, wind and air temperature in the hour before, and the warnings that usually come first.
- Fault log, filterable by component and by fault or storm stop, with Export CSV (the stops shown, for the selected turbine up to the replay time), and totals by part.

### Analysis services (all follow the replay clock and selected turbine)

- Sensor fault alarms: the 11 analytical redundancy residuals with CUSUM (arr_scada.py), which are alarming now, which sensor the pattern points to, and each logged sensor event with whether the residuals flagged it first.
- Icing warning: the SCADA + weather model's warning state, ERA5 air temperature, humidity and wind, and a note on the doubtful icing labels (icing_detection.py).
- Live trends: power and setpoint, wind, and gear oil, generator, transformer and nacelle temperatures, 2-hour means over ±24 h, ±48 h or ±7 days, with stops shaded.
- Wind fusion: each wind source, the fused estimate and the trust weights (wind_fusion.py), shown for its test period, 2020 to June 2021.
- Lost energy by cause for the turbine or the farm, with the December 2020 farm-wide curtailment flagged (scada_pipeline.py).
- Thermal twin alarms (thermal_twin.py) and significant fleet drift trends (scada_pipeline.py).

Status uses shape as well as colour (triangle for a fault stop, diamond for a storm protection stop, circle for running). The colours were checked for colour-blind separation and contrast on the dark panels.

## Files

| File | What it is |
|---|---|
| `index.html` | The dashboard (HTML, CSS and JS in one file) |
| `faults.js` | All fault records and warning links, loaded by `index.html` |
| `analysis.js` | Tables and event periods from the analysis services |
| `series.js` | 2-hour SCADA and wind fusion series per turbine and hourly ERA5 weather, one byte per value, compressed |
| `analytics.js` | The analysis service panels and charts |
| `faults.json`, `warning_links.json` | The same data as plain JSON (fallback if `faults.js` is missing) |
| `build_data.py` | Rebuilds all the data files from `results_all/`, `results_arr/`, `results_icing/`, `results_fusion/` and `results_all_twin/` |
| `screenshots/` | Before and after screenshots of the redesign |

The folder keeps its old name, `fault_replay`, because the report and notes refer to this path.
