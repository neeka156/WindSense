# ARR + CUSUM on Penmanshiel SCADA

Turbines 01, 02, 04, 05, 06, 07, 08, 09, 10, 11, 12, 13, 14, 15; trained on 2019, tested on 2020-01-01 to 2021-06-30.

## Relation fit (median R² across turbines)

| residual | 2019 train | 2020-21 test |
|---|---|---|
| current_12 | 1 | 1 |
| current_13 | 1 | 1 |
| pitch_ab | 1 | 1 |
| pitch_ac | 1 | 1 |
| pitch_bc | 1 | 1 |
| power_elec | 0.999 | 0.999 |
| power_nbr | 0.944 | 0.935 |
| speed_dup | 1 | 1 |
| speed_ratio | 1 | 1 |
| wind_dup | 0.996 | 0.996 |
| wind_nbr | 0.96 | 0.964 |

## False-positive rate on presumed-healthy 2020-21 (median across turbines)

| index | median_fpr |
|---|---|
| speed_ratio | 0.0157 |
| speed_dup | 0.0141 |
| pitch_ab | 0.0194 |
| pitch_ac | 0.0159 |
| pitch_bc | 0.0197 |
| power_elec | 0.00942 |
| current_12 | 0.0033 |
| current_13 | 0.0468 |
| wind_dup | 0.0214 |
| wind_nbr | 0.0125 |
| power_nbr | 0.0269 |
| any | 0.147 |

## Synthetic faults

| fault | trials | event_detected | sample_recall | median_delay_h | already_alarming_before |
|---|---|---|---|---|---|
| anemometer1_x0.90 | 210 | 0.79 | 0.412 | 5.42 | 0.195 |
| current_L1_x1.10 | 210 | 0.962 | 0.649 | 2.17 | 0.195 |
| gen_speed_x0.95 | 210 | 0.948 | 0.654 | 2.5 | 0.2 |
| pitch_A_stuck | 210 | 0.99 | 0.782 | 1.17 | 0.233 |
| power_x1.10 | 210 | 0.733 | 0.465 | 3.17 | 0.162 |

## Signature matrix (share of fault window each residual alarms)

| fault | speed_ratio | speed_dup | pitch_ab | pitch_ac | pitch_bc | power_elec | current_12 | current_13 | wind_dup | wind_nbr | power_nbr |
|---|---|---|---|---|---|---|---|---|---|---|---|
| anemometer1_x0.90 | 0.02 | 0.02 | 0.02 | 0.04 | 0.05 | 0.01 | 0 | 0.04 | 0.3 | 0.14 | 0.02 |
| current_L1_x1.10 | 0.01 | 0 | 0.02 | 0.04 | 0.04 | 0.2 | 0.47 | 0.6 | 0.02 | 0.02 | 0.03 |
| gen_speed_x0.95 | 0.59 | 0.25 | 0.06 | 0.04 | 0.05 | 0 | 0 | 0.05 | 0.02 | 0 | 0.03 |
| pitch_A_stuck | 0.03 | 0.02 | 0.62 | 0.68 | 0.03 | 0.02 | 0 | 0.07 | 0.03 | 0.02 | 0.02 |
| power_x1.10 | 0.01 | 0.02 | 0.02 | 0.02 | 0.03 | 0.41 | 0 | 0.04 | 0.01 | 0.01 | 0.02 |

## Real logged events

| group | episodes | turbines | with_data | detected | random_rate | median_lead_h | lift |
|---|---|---|---|---|---|---|---|
| anemometer | 38 | 14 | 30 | 0.1 | 0.0427 | 0.868 | 2.34 |
| pitch_measurement | 44 | 12 | 27 | 0.481 | 0.129 | 5.86 | 3.74 |
| speed_sensor | 6 | 2 | 2 | 0 | 0 |  |  |
