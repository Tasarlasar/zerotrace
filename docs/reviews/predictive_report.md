# Predictive model report (FR-077)

Result: **better than baseline**

Train months 2007-08 to 2020-12 (49588 rows). Test months 2021-01 to 2025-06 (16632 rows). 308 product-category series.

| Metric | Value |
|---|---|
| brier_model | 0.1521 |
| brier_seasonal_naive | 0.294 |
| brier_gain | 0.4825 |
| required_gain | 0.1 |
| calibration_slope | 1.185 |
| required_slope | [0.8, 1.2] |
| test_positive_rate | 0.192 |

Limits:
- One time split, not 12 rolling-origin folds (docs/DEVIATIONS.md).
- Brier score of 'any complaint' replaces MASE of counts (docs/DEVIATIONS.md).
- Advisory only. It never suppresses an incident alert.
- Synthetic data results show the mechanics, not real-world accuracy.
