# Wind sensor fusion

Turbines 01, 02, 04, 05, 06, 07, 08, 09, 10, 11, 12, 13, 14, 15. Sources calibrated and noise estimated on 2019; tested on 2020 to mid 2021.

## Source noise (three-cornered hat, median sd across turbines, m/s)

| index | sd |
|---|---|
| anem1 | 0.206 |
| anem2 | 0.0707 |
| neighbour | 0.563 |
| virtual | 0.252 |
| q_sd | 0.628 |

## Typical trust weights in healthy 2020-21 operation (median across turbines)

| index | weight |
|---|---|
| anem1 | 0.196 |
| anem2 | 0.713 |
| neighbour | 0.0219 |
| virtual | 0.0631 |

## Synthetic sensor faults: extra error each fault adds (median RMSE over 24 h, m/s)

| fault | naive mean of anemometers | fused, fixed trust | fused, adaptive trust | hours_until_faulty_source_below_10pct | faulty_source_mean_weight |
|---|---|---|---|---|---|
| anem1 drift +2 m/s over 24 h | 0.578 | 0.134 | 0.127 | 2.33 | 0.091 |
| anem1 frozen | 1.36 | 0.338 | 0.2 | 0.167 | 0.0278 |
| anem1 reads 15% low | 0.62 | 0.15 | 0.176 | 0 | 0.0339 |
| anem2 drift +2 m/s over 24 h | 0.578 | 0.945 | 0.202 | 9.33 | 0.229 |
| anem2 frozen | 1.44 | 2.36 | 0.342 | 0.333 | 0.0905 |
| anem2 reads 15% low | 0.587 | 0.934 | 0.217 | 0 | 0.0616 |
| both anemometers iced (-30%) | 1.9 | 1.75 | 1.85 | 0.333 | 0.293 |

## Power prediction from each wind estimate (2020-21, partial load)

| index | median RMSE (kW) |
|---|---|
| reported wind | 69.3 |
| anemometer 1 | 81.3 |
| anemometer 2 | 69.7 |
| neighbours only | 167 |
| fused, fixed trust | 69.3 |
| fused, adaptive trust | 70.6 |

## Logged anemometer and icing episodes (mean trust, 2 h before to 10 h after)

| message | weight_anem1 | weight_anem2 | weight_neighbour | weight_virtual | n |
|---|---|---|---|---|---|
| 4-20mA anemometer 1 | 0.171 | 0.608 | 0.0561 | 0.155 | 8 |
| 4-20mA anemometer 2 | 0.312 | 0.46 | 0.156 | 0.0537 | 6 |
| Icing (anemometer) | 0.0649 | 0.609 | 0.26 | 0.0499 | 23 |
| Icing (dev. electr. power) | 0.498 | 0.132 | 0.301 | 0.0673 | 13 |
| Icing (stop) | 0.541 | 0.187 | 0.257 | 0.0117 | 6 |
