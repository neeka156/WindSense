# Thermal twin report

## Model checks (median across turbines)

| node | mean_nis | free_run_rmse_C | hold_start_rmse_C | operating_tau_h | passive_cooldown_tau_h |
|---|---|---|---|---|---|
| gearbox_bearing_front | 0.908 | 1.71 | 10.1 | 0.0476 | 1.46 |
| gearbox_bearing_rear | 1.13 | 1.42 | 8.07 | 0.0518 |  |
| gen_bearing_front | 1.01 | 5.13 | 6.92 | 0.578 | 10.8 |
| gen_bearing_rear | 1.07 | 2.95 | 5.8 | 1.25 | 12.7 |
| stator | 0.928 | 5.36 | 11.8 | 1.06 | 12.4 |

## Alarms on the unmodified data

| method | node | alarms | alarm_days |
|---|---|---|---|
| ekf | gearbox_bearing_front | 49 | 1,656 |
| ekf | gearbox_bearing_rear | 94 | 3,127 |
| ekf | gen_bearing_front | 108 | 879 |
| ekf | gen_bearing_rear | 45 | 217 |
| ekf | stator | 33 | 97 |
| plain | gearbox_bearing_front | 82 | 548 |
| plain | gearbox_bearing_rear | 128 | 919 |
| plain | gen_bearing_front | 25 | 80 |
| plain | gen_bearing_rear | 23 | 70 |
| plain | stator | 5 | 7 |

| method | node | turbine | first_alarm_day | last_alarm_day | days |
|---|---|---|---|---|---|
| ekf | gearbox_bearing_front | 09 | 2019-12-04 00:00:00 | 2020-09-27 00:00:00 | 299 |
| ekf | gearbox_bearing_rear | 09 | 2020-01-06 00:00:00 | 2020-09-27 00:00:00 | 266 |
| ekf | gearbox_bearing_front | 10 | 2020-10-16 00:00:00 | 2021-06-30 00:00:00 | 258 |
| ekf | gearbox_bearing_rear | 09 | 2020-10-16 00:00:00 | 2021-06-30 00:00:00 | 258 |
| ekf | gearbox_bearing_front | 09 | 2020-10-16 00:00:00 | 2021-06-30 00:00:00 | 258 |
| ekf | gearbox_bearing_rear | 10 | 2020-10-16 00:00:00 | 2021-06-30 00:00:00 | 258 |
| ekf | gearbox_bearing_rear | 01 | 2020-05-04 00:00:00 | 2020-09-27 00:00:00 | 147 |
| ekf | gearbox_bearing_rear | 01 | 2020-10-17 00:00:00 | 2021-02-28 00:00:00 | 135 |
| ekf | gearbox_bearing_rear | 13 | 2020-05-19 00:00:00 | 2020-09-27 00:00:00 | 132 |
| ekf | gearbox_bearing_front | 12 | 2019-07-05 00:00:00 | 2019-11-08 00:00:00 | 127 |
| ekf | gearbox_bearing_rear | 13 | 2021-01-09 00:00:00 | 2021-05-08 00:00:00 | 120 |
| ekf | gearbox_bearing_rear | 01 | 2021-03-09 00:00:00 | 2021-06-30 00:00:00 | 114 |
| ekf | gearbox_bearing_rear | 02 | 2021-03-08 00:00:00 | 2021-06-20 00:00:00 | 105 |
| ekf | gearbox_bearing_front | 10 | 2020-03-10 00:00:00 | 2020-06-16 00:00:00 | 99 |
| ekf | gearbox_bearing_rear | 10 | 2020-03-10 00:00:00 | 2020-06-16 00:00:00 | 99 |

## Synthetic fault detection

Clean-data alarm days: baseline 1624; filter at the default limit 5976; filter at matched limit z=11: 1304.

| size_C | trials | ekf_detected | ekf_matched_detected | plain_detected | ekf_median_delay | plain_median_delay |
|---|---|---|---|---|---|---|
| 1 | 420 | 0.805 | 0.398 | 0.574 | 36 | 42 |
| 2 | 420 | 0.943 | 0.645 | 0.781 | 20 | 25 |
| 4 | 420 | 0.981 | 0.857 | 0.919 | 14 | 16.5 |

| node | ekf_detected | ekf_matched_detected | plain_detected |
|---|---|---|---|
| gearbox_bearing_front | 0.877 | 0.631 | 0.829 |
| gearbox_bearing_rear | 0.905 | 0.722 | 0.905 |
| gen_bearing_front | 0.94 | 0.964 | 0.738 |
| gen_bearing_rear | 0.972 | 0.571 | 0.786 |
| stator | 0.853 | 0.278 | 0.532 |
