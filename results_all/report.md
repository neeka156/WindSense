# SCADA analysis report

Turbines: 01, 02, 04, 05, 06, 07, 08, 09, 10, 11, 12, 13, 14, 15. Period 2019-01-01 00:00:00 to 2021-06-30 23:50:00.

Our lost-energy estimate against Greenbyte's `Lost Production Total`, per interval: r = 0.939. Totals: ours 5,525 MWh, Greenbyte 5,446 MWh.

## Hours and energy lost by cause

| state | hours | lost_kwh |
|---|---|---|
| stop_weather | 1,179 | 1,829,259 |
| stop_fault | 1,518 | 1,100,632 |
| curtailed_farmwide | 906 | 897,080 |
| stop_maintenance | 1,340 | 787,654 |
| restart_ramp | 255 | 278,598 |
| stop_routine | 559 | 164,946 |
| underperf_unknown | 480 | 158,334 |
| stop_grid | 162 | 85,188 |
| curtailed | 105 | 59,424 |
| stop_sensor | 118 | 49,433 |
| derated | 211 | 37,434 |
| underperf_wind_sensor | 39.8 | 20,908 |
| stop_other | 31.5 | 19,708 |
| underperf_icing_suspect | 49.5 | 18,031 |
| unlogged_stop | 89.2 | 16,680 |
| underperf_yaw_misalignment | 7.83 | 1,536 |
| high_wind | 0.667 | 1.18 |
| normal | 245,296 | 0 |
| low_wind | 45,809 | 0 |
| log_conflict | 116 | 0 |
| data_gap | 8,158 | 0 |

## Largest loss events

| turbine | start | hours | cause | mean_wind | lost_kwh | logged_messages |
|---|---|---|---|---|---|---|
| 10 | 2020-02-24 12:00:00 | 178 | stop_maintenance | 7.82 | 132,900 | Manual stop - on site; Timeout brake closed |
| 07 | 2021-05-01 07:40:00 | 102 | stop_routine | 6.93 | 74,134 | Battery test; Data communication unavailable; Timeout brake closed; Pitch measuring system 1><2; 4-20mA anemometer 1; Battery charge cycle axis 1 error |
| 01 | 2019-11-04 15:00:00 | 76.3 | stop_fault | 8.26 | 68,784 | Frequency converter error; Data communication unavailable |
| 05 | 2019-03-07 23:10:00 | 62 | stop_fault | 8.85 | 62,372 | Frequency converter error; Battery charge cycle axis 1 error; Battery charge cycle axis 2 error; Battery charge cycle axis 3 error; Battery test; Overload gear oil pump |
| 01 | 2019-03-21 18:10:00 | 41.5 | stop_fault | 10.6 | 54,098 | Charging circuit pitch; Battery charge cycle axis 3 error; Battery charge cycle axis 1 error; Battery charge cycle axis 2 error; Battery test |
| 02 | 2020-02-22 18:00:00 | 45 | stop_fault | 9.4 | 50,741 | Error pitch converter 2; Limit switch error 95° axis 2; Battery charge cycle axis 1 error; Battery charge cycle axis 2 error; Battery charge cycle axis 3 error |
| 14 | 2020-12-19 22:00:00 | 62.5 | stop_fault | 7.64 | 47,779 | Charging circuit pitch; Battery charge cycle axis 1 error; Battery charge cycle axis 2 error; Battery charge cycle axis 3 error; Limit switch error 95° axis 1; Error brake resistor CHP |
| 08 | 2021-02-07 01:20:00 | 32.2 | stop_weather | 8.83 | 41,648 | Icing (dev. electr. power); Icing (stop); Parameter outside limits ; Battery test |
| 13 | 2021-01-22 16:30:00 | 66.3 | stop_sensor | 6.14 | 40,373 | 4-20 mA vane 2; Repeating error BP 0; Anemometer defect; 4-20mA anemometer 2; 4-20mA anemometer 1 |
| 08 | 2021-02-08 12:10:00 | 69 | stop_weather | 6.76 | 37,205 | Icing (dev. electr. power); Icing (stop); Data communication unavailable |
| 14 | 2021-04-04 14:10:00 | 18 | stop_fault | 15.1 | 35,804 | Error pitch converter 3; Limit switch error 95° axis 3; Battery charge cycle axis 1 error; Battery charge cycle axis 2 error; Battery charge cycle axis 3 error |
| 13 | 2020-03-30 14:10:00 | 70.3 | stop_routine | 6.23 | 35,001 | Pitch current asymmetry; Battery test; Timeout brake closed; Pitch batteries charging cycle; Pitch measuring system 1><2 |
| 15 | 2021-01-20 23:50:00 | 17.2 | stop_weather | 12.8 | 33,303 | Timeout B sensor active; Icing (anemometer) |
| 08 | 2019-01-27 13:00:00 | 20.8 | stop_fault | 12.3 | 31,444 | Frequency converter error |
| 01 | 2021-03-27 17:00:00 | 16.5 | stop_fault | 13.3 | 30,020 | Error pitch converter 1; Limit switch error 95° axis 1; Battery charge cycle axis 1 error; Battery charge cycle axis 2 error; Battery charge cycle axis 3 error; Battery test |

## Sensor alarms

2201 alarms. Share followed by a logged fault within 7 days: 16.9%; same measure at random times: 16.0%.

| turbine | sensor | start | end | hours | peak_score | direction | lead_h_to_fault | next_fault |
|---|---|---|---|---|---|---|---|---|
| 07 | t_gen_rear | 2021-04-02 14:20:00 | 2021-04-03 10:30:00 | 20.3 | 54.4 | high |  |  |
| 12 | t_gen_rear | 2019-04-26 14:40:00 | 2019-04-27 07:00:00 | 16.5 | 46.8 | high |  |  |
| 14 | t_gen_rear | 2020-06-11 23:00:00 | 2020-06-12 21:40:00 | 22.8 | 45.3 | high |  |  |
| 12 | t_gen_rear | 2020-06-11 23:50:00 | 2020-06-12 16:10:00 | 16.5 | 44.6 | high | 55.6 | Service generator brushes |
| 07 | t_gen_rear | 2019-04-12 06:40:00 | 2019-04-14 06:40:00 | 48.2 | 44.6 | high |  |  |
| 12 | t_gen_rear | 2020-05-22 15:50:00 | 2020-05-23 12:20:00 | 20.7 | 44.6 | high | 21.5 | Tower oscillation Y level 2 |
| 02 | t_gen_rear | 2019-03-31 11:00:00 | 2019-04-02 00:50:00 | 38 | 44.3 | high | 65.8 | Tower oscillation Y level 1 |
| 01 | t_gen_rear | 2020-04-19 04:40:00 | 2020-04-21 01:00:00 | 44.5 | 43.5 | high |  |  |
| 02 | t_gen_rear | 2021-05-03 07:20:00 | 2021-05-04 21:00:00 | 37.8 | 42.9 | high |  |  |
| 15 | t_gen_rear | 2019-04-01 14:40:00 | 2019-04-03 11:50:00 | 45.3 | 42.6 | high |  |  |
| 08 | t_gen_front | 2021-04-03 21:50:00 | 2021-04-05 18:30:00 | 44.8 | 41.8 | high |  |  |
| 11 | t_stator | 2021-01-19 14:50:00 | 2021-01-20 00:10:00 | 9.5 | 40.3 | low | 47.3 | Missing gear oil (high rpm) |
| 02 | t_gen_rear | 2021-04-27 14:00:00 | 2021-04-29 19:10:00 | 53.3 | 40.1 | high |  |  |
| 05 | t_gen_front | 2021-01-21 11:30:00 | 2021-01-22 21:50:00 | 34.5 | 39.9 | high |  |  |
| 15 | t_gen_front | 2020-07-04 18:40:00 | 2020-07-06 02:10:00 | 31.7 | 39.9 | high |  |  |

## Fleet drift (FDR q < 0.05, biggest change first)

| indicator | turbine | slope_per_week | kendall_tau | p | offset_from_fleet | total_change_in_noise_units | q |
|---|---|---|---|---|---|---|---|
| power_ratio | 02 | -0.000279 | -0.473 | 1.47e-15 | 0.0066 | -3.3 | 2.46e-13 |
| pitch_motor_current_spread | 08 | 0.00165 | 0.428 | 5.08e-13 | -0.0912 | 2.1 | 4.27e-11 |
| wind_sensor_gap | 08 | 0.000524 | 0.301 | 3.82e-07 | 0.0103 | 2.01 | 1.6e-05 |
| wind_sensor_gap | 06 | -0.000322 | -0.262 | 9.98e-06 | -0.00282 | -1.93 | 0.000335 |
| pitch_motor_current_spread | 11 | -0.000193 | -0.333 | 1.92e-08 | -0.00714 | -1.82 | 1.07e-06 |
| wind_sensor_gap | 02 | 0.000327 | 0.232 | 8.76e-05 | -0.00162 | 1.74 | 0.00164 |
| pitch_motor_current_spread | 13 | -0.000864 | -0.234 | 7.93e-05 | 0.0337 | -1.52 | 0.00164 |
| gen_bearing_delta | 15 | 0.00748 | 0.23 | 0.000103 | 0.369 | 1.46 | 0.00172 |
| gear_ratio | 12 | -0.000164 | -0.249 | 2.67e-05 | 0.0506 | -1.34 | 0.000747 |
| current_imbalance | 14 | 1.33e-05 | 0.221 | 0.000195 | -0.000279 | 1.33 | 0.00273 |
| gear_ratio | 07 | -0.000323 | -0.239 | 5.41e-05 | -0.0989 | -1.31 | 0.0013 |
| tower_y_std | 12 | -0.0114 | -0.242 | 0.00215 | -0.46 | -1.27 | 0.02 |
| pitch_motor_current_spread | 01 | -0.000258 | -0.204 | 0.00057 | 0.472 | -1.24 | 0.00684 |
| power_ratio | 13 | 6.14e-05 | 0.193 | 0.00112 | -0.0005 | 1.2 | 0.0111 |
| current_imbalance | 08 | -8.14e-06 | -0.197 | 0.000904 | -0.000625 | -1.18 | 0.00977 |

## Wear summary

| turbine | metal_particles_added | days | particles_per_30d | fatigue_relative_to_fleet |
|---|---|---|---|---|
| 01 | 8,394 | 911 | 276 | 0.864 |
| 02 | 3,222 | 911 | 106 | 1.2 |
| 04 | 7,349 | 911 | 242 | 0.968 |
| 05 | 169 | 911 | 5.57 | 1.02 |
| 06 | 260 | 911 | 8.56 | 1.01 |
| 07 | 8,365 | 911 | 275 | 0.887 |
| 08 | 813 | 911 | 26.8 | 1.07 |
| 09 | 422 | 911 | 13.9 | 1.2 |
| 10 | 142 | 911 | 4.68 | 1.2 |
| 11 | 1,866 | 911 | 61.4 | 0.954 |
| 12 | 79 | 911 | 2.6 | 0.926 |
| 13 | 258 | 911 | 8.5 | 0.98 |
| 14 | 610 | 911 | 20.1 | 0.946 |
| 15 | 2,744 | 911 | 90.4 | 0.771 |

## Correlations with weather removed

| a | b | spearman | best_lag_h | corr_at_best_lag |
|---|---|---|---|---|
| p_oil_inlet | p_oil_pump | 0.943 | 0 | 0.906 |
| t_gear_oil | t_rear_bearing | 0.859 | 0 | 0.84 |
| t_gear_oil | t_front_bearing | 0.843 | 0 | 0.837 |
| t_pitch_1 | t_pitch_3 | 0.836 | 0 | 0.822 |
| t_pitch_2 | t_pitch_3 | 0.824 | 0 | 0.811 |
| t_front_bearing | t_rear_bearing | 0.82 | 0 | 0.79 |
| t_pitch_1 | t_pitch_2 | 0.814 | 0 | 0.798 |
| t_gen_rear | t_stator | 0.715 | 0 | 0.496 |
| t_gear_oil | t_gear_inlet | 0.645 | 0 | 0.696 |
| t_gen_front | t_stator | 0.625 | 0 | 0.345 |
| t_gear_inlet | p_oil_pump | -0.567 | 0 | -0.528 |
| t_gen_front | t_gen_rear | 0.565 | 0 | 0.49 |
| t_front_bearing | p_oil_pump | -0.563 | 0 | -0.623 |
| t_front_bearing | p_oil_inlet | -0.526 | 0 | -0.518 |
| t_gear_oil | p_oil_pump | -0.518 | 0 | -0.588 |

## Fault sequences

| first | then | n_followed | n_first | prob | lift | p | q |
|---|---|---|---|---|---|---|---|
| 4-20mA anemometer 2 | 4-20 mA vane 2 | 223 | 240 | 0.929 | 1,175 | 0 | 0 |
| 4-20 mA vane 2 | 4-20mA anemometer 2 | 223 | 241 | 0.925 | 1,175 | 0 | 0 |
| Battery charge cycle axis 2 error | Battery charge cycle axis 3 error | 167 | 209 | 0.799 | 1,165 | 0 | 0 |
| Battery charge cycle axis 1 error | Battery charge cycle axis 2 error | 154 | 210 | 0.733 | 1,069 | 0 | 0 |
| Battery charge cycle axis 1 error | Battery charge cycle axis 3 error | 151 | 210 | 0.719 | 1,049 | 0 | 0 |
| Frequency converter not ready | Brake accumulator defect | 230 | 284 | 0.81 | 914 | 0 | 0 |
| Brake accumulator defect | Frequency converter not ready | 157 | 270 | 0.581 | 624 | 0 | 0 |
| Externally stopped | P output externally reduced | 134 | 277 | 0.484 | 434 | 1.93e-314 | 6.12e-313 |
| Battery charge cycle axis 3 error | Battery charge cycle axis 1 error | 118 | 209 | 0.565 | 819 | 6.1e-313 | 1.72e-311 |
| Battery charge cycle axis 2 error | Battery charge cycle axis 1 error | 115 | 209 | 0.55 | 799 | 3.7e-303 | 9.41e-302 |
| P output externally reduced | Externally stopped | 127 | 340 | 0.374 | 411 | 7.31e-291 | 1.69e-289 |
| Battery charge cycle axis 3 error | Battery charge cycle axis 2 error | 101 | 209 | 0.483 | 705 | 1.06e-258 | 2.25e-257 |

## Fault precursors

| fault_group | sensor | n_faults | mean_z_before_fault | abs_z_before_fault | abs_z_control | p | q |
|---|---|---|---|---|---|---|---|
| tower | t_transformer | 129 | -0.0248 | 0.726 | 0.249 | 4.73e-16 | 8.42e-14 |
| all_faults | t_transformer | 281 | -0.00254 | 0.467 | 0.249 | 3.21e-08 | 2.86e-06 |
| tower | drive_acc | 129 | -0.195 | 0.461 | 0.291 | 5.55e-06 | 0.000329 |
| gearbox_oil | t_stator | 38 | -1.02 | 0.188 | 0.0985 | 2.81e-05 | 0.00125 |
| gearbox_oil | t_hub | 38 | -0.405 | 0.315 | 0.18 | 0.000693 | 0.0247 |
| gearbox_oil | t_pitch_3 | 38 | 0.106 | 0.291 | 0.208 | 0.00154 | 0.0457 |
| gearbox_oil | t_rear_bearing | 38 | -1.08 | 0.57 | 0.366 | 0.00249 | 0.0632 |
| gearbox_oil | t_gen_front | 38 | -0.891 | 0.361 | 0.258 | 0.00286 | 0.0635 |
| wind_sensors | t_gear_inlet | 5 | -0.614 | 0.84 | 0.351 | 0.00405 | 0.0723 |
| wind_sensors | t_gen_front | 5 | -0.222 | 2.59 | 0.258 | 0.00425 | 0.0723 |
| brake_hydraulic | t_gear_inlet | 5 | -0.613 | 0.885 | 0.351 | 0.00487 | 0.0723 |
| all_faults | drive_acc | 281 | -0.109 | 0.341 | 0.291 | 0.00481 | 0.0723 |

## Reliability

| group | n_intervals | mean_h_between | weibull_shape | weibull_scale_h |
|---|---|---|---|---|
| all_faults | 829 | 317 | 0.285 | 38.6 |
| gearbox_oil | 107 | 1,372 | 0.292 | 281 |
| generator_converter | 312 | 585 | 0.216 | 11.7 |
| pitch | 71 | 1,520 | 0.299 | 218 |
| tower | 242 | 679 | 0.321 | 109 |
| wind_sensors | 24 | 8.06 | 0.465 | 3.26 |
