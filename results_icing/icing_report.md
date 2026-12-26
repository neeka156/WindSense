# Icing early warning

43 logged icing episodes (16 Jan 2021 to 11 Apr 2021); none were logged in 2019 or 2020.
Train Nov 2020 - Jan 2021 (27 episodes), test Feb - Apr 2021 (16 episodes).
Target: an icing episode starts within 3 h. Weather grid cell (55.92267, -2.3926392, 202.0).

Label structure (read before the results): training episodes fall on 3 distinct days (farm-wide events); test episodes by turbine: {'08': 15, '02': 1}. The test therefore mostly measures one turbine's recurring power-based icing logs, not icing in general.

## Model comparison (test period)

| model | ROC_AUC | PR_AUC | base_rate | episodes | episode_recall | recall_90ci | median_warning_h | false_alarms_per_turbine_week |
|---|---|---|---|---|---|---|---|---|
| temperature only | 0.875 | 0.00507 | 0.00137 | 16 | 0.25 | 0.06-0.44 | 3.96 | 2.52 |
| weather only | 0.823 | 0.00482 | 0.00137 | 16 | 0.25 | 0.06-0.44 | 4.57 | 1.54 |
| SCADA only | 0.936 | 0.0201 | 0.00137 | 16 | 0.875 | 0.75-1.00 | 5.87 | 6.82 |
| SCADA + weather fusion | 0.935 | 0.0243 | 0.00137 | 16 | 0.75 | 0.56-0.94 | 5.22 | 6.39 |

## What the fused model relies on (permutation importance, drop in PR-AUC)

| feature | PR_AUC_drop |
|---|---|
| anem_gap_1h | 0.0207 |
| t_ambient_6h | 0.0182 |
| cloud_cover_low | 0.018 |
| temperature_2m | 0.0144 |
| temp_drop_6h | 0.0124 |
| power_ratio_own_1h | 0.0123 |
| anem_ratio_1h | 0.0121 |
| surface_pressure | 0.0108 |
| precipitation | 0.00649 |
| relative_humidity_2m | 0.00608 |
| rotor_rpm | 0.00606 |
| wind_speed_100m | 0.00436 |

## Winters without icing logs

| winter | alarm_hours_per_turbine | hours_below_1C_per_turbine |
|---|---|---|
| Nov 2019 - Apr 2020 | 18.7 | 16 |
| Jan - Apr 2019 | 25 | 87.5 |
| Nov 2020 - Apr 2021 (logged) | 166 | 249 |
