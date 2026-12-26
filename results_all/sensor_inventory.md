# Sensor inventory

42 files, 14 turbines, every 10th row.

## Columns by category

| category | drop | keep | optional | total |
|---|---|---|---|---|
| Drivetrain temperatures | 0 | 8 | 24 | 32 |
| Electrical & cabinet temperatures | 0 | 5 | 15 | 20 |
| Energy totals & counters | 5 | 3 | 0 | 8 |
| Environment temperatures | 0 | 3 | 9 | 12 |
| Grid electrical | 8 | 7 | 21 | 36 |
| Lubrication & wear | 0 | 4 | 6 | 10 |
| Pitch system | 0 | 9 | 27 | 36 |
| Power output & control | 4 | 6 | 10 | 20 |
| Rotor & drivetrain speed | 0 | 3 | 9 | 12 |
| Vendor KPI: availability & performance | 26 | 0 | 0 | 26 |
| Vendor KPI: lost production & energy budget | 29 | 1 | 0 | 30 |
| Vendor KPI: potential power | 10 | 1 | 0 | 11 |
| Vibration | 1 | 9 | 2 | 12 |
| Wind direction & yaw | 4 | 4 | 12 | 20 |
| Wind speed | 2 | 4 | 8 | 14 |

## Recommended drops

| category | column | reason |
|---|---|---|
| Energy totals & counters | Energy Export (kWh) | derived: interval energy = power / 6 |
| Energy totals & counters | Energy Export counter (kWh) | cumulative counter; the interval column carries the same information |
| Energy totals & counters | Energy Import counter (kWh) | cumulative counter; the interval column carries the same information |
| Energy totals & counters | Reactive Energy Export counter (kvarh) | cumulative counter; the interval column carries the same information |
| Energy totals & counters | Reactive Energy Import counter (kvarh) | cumulative counter; the interval column carries the same information |
| Grid electrical | Grid current (A) | derived: mean of the three phase currents |
| Grid electrical | Grid current, Max (A) | derived: mean of the three phase currents |
| Grid electrical | Grid current, Min (A) | derived: mean of the three phase currents |
| Grid electrical | Grid current, StdDev (A) | derived: mean of the three phase currents |
| Grid electrical | Grid voltage (V) | derived: combination of the three phase voltages |
| Grid electrical | Grid voltage, Max (V) | derived: combination of the three phase voltages |
| Grid electrical | Grid voltage, Min (V) | derived: combination of the three phase voltages |
| Grid electrical | Grid voltage, Standard deviation (V) | derived: combination of the three phase voltages |
| Power output & control | Apparent power (kVA) | derived: calculated from voltage x current |
| Power output & control | Apparent power, Max (kVA) | derived: calculated from voltage x current |
| Power output & control | Apparent power, Min (kVA) | derived: calculated from voltage x current |
| Power output & control | Apparent power, StdDev (kVA) | derived: calculated from voltage x current |
| Vendor KPI: availability & performance | APE-2 (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Available Capacity for Production (Planned) (kW) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: availability & performance | Available Capacity for Production (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Capacity factor | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Data Availability | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Equivalent Full Load Hours (s) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Equivalent Full Load Hours counter (s) | empty (≥95% missing) |
| Vendor KPI: availability & performance | Performance Index | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Production Factor | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Production-based Contractual Avail. | dead or constant (one value ≥99% of the time) |
| Vendor KPI: availability & performance | Production-based Contractual Avail. (Custom) | empty (≥95% missing) |
| Vendor KPI: availability & performance | Production-based Contractual Avail. (Global) | empty (≥95% missing) |
| Vendor KPI: availability & performance | Production-based IEC B.2.2 (Users View) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Production-based IEC B.2.3 (Users View) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Production-based IEC B.3.2 (Manufacturers View) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Production-based System Avail. | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Production-based System Avail. (virtual) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Time-based Contractual Avail. | dead or constant (one value ≥99% of the time) |
| Vendor KPI: availability & performance | Time-based Contractual Avail. (Custom) | empty (≥95% missing) |
| Vendor KPI: availability & performance | Time-based Contractual Avail. (Global) | empty (≥95% missing) |
| Vendor KPI: availability & performance | Time-based IEC B.2.2 (Users View) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Time-based IEC B.2.3 (Users View) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Time-based IEC B.2.4 (Users View) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Time-based IEC B.3.2 (Manufacturers View) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Time-based System Avail. | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: availability & performance | Time-based System Avail. (Planned) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Compensated Lost Production (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Energy Budget - Default (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Energy Theoretical (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production (Contractual Custom) (kWh) | empty (≥95% missing) |
| Vendor KPI: lost production & energy budget | Lost Production (Contractual Global) (kWh) | empty (≥95% missing) |
| Vendor KPI: lost production & energy budget | Lost Production (Contractual) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production (Production-based IEC B.2.2) (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production (Production-based IEC B.2.3) (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production (Production-based IEC B.3.2) (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production (Time-based IEC B.2.2) (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production (Time-based IEC B.2.3) (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production (Time-based IEC B.2.4) (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production (Time-based IEC B.3.2) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Bats) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Birds) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Boat Action) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Grid Constraint) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Grid) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Ice) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Marketing) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Noise) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Sector Management) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Shadow) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Technical) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Curtailment (Total) (kWh) | dead or constant (one value ≥99% of the time) |
| Vendor KPI: lost production & energy budget | Lost Production to Downtime (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production to Downtime and Curtailment Total (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Lost Production to Performance (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: lost production & energy budget | Virtual Production (kWh) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: potential power | Cascading potential power (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: potential power | Cascading potential power for performance (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: potential power | Potential power MPC (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: potential power | Potential power default PC (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: potential power | Potential power estimated (kW) | empty (≥95% missing) |
| Vendor KPI: potential power | Potential power learned PC (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: potential power | Potential power met mast anemometer (kW) | empty (≥95% missing) |
| Vendor KPI: potential power | Potential power met mast anemometer MPC (kW) | empty (≥95% missing) |
| Vendor KPI: potential power | Potential power primary reference turbines (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vendor KPI: potential power | Potential power secondary reference turbines (kW) | vendor-calculated KPI, derived from power and wind, not a measurement |
| Vibration | Drive train acceleration, StdDev (mm/ss) | dead or constant (one value ≥99% of the time) |
| Wind direction & yaw | Wind direction (°) | derived: nacelle position + vane angle, not an independent sensor |
| Wind direction & yaw | Wind direction, Maximum (°) | derived: nacelle position + vane angle, not an independent sensor |
| Wind direction & yaw | Wind direction, Minimum (°) | derived: nacelle position + vane angle, not an independent sensor |
| Wind direction & yaw | Wind direction, Standard deviation (°) | derived: nacelle position + vane angle, not an independent sensor |
| Wind speed | Density adjusted wind speed (m/s) | derived: wind speed corrected for air density |
| Wind speed | Long Term Wind (m/s) | derived: monthly site reference value (12 distinct values), not a measurement |
