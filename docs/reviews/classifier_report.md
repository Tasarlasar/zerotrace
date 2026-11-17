# Classifier report

Model `lr-ovr-20472-aab8bddd`, taxonomy v1.
Split (time-ordered, years 1-15 / 16-17 / 18-19 scaled to the data): {'train': 20472, 'validation': 1903, 'test': 1577}.
Training labels are the historical (legacy) labels mapped to taxonomy v1; about 8% are noisy by design.

## Validation (n=1903, accuracy 0.913, macro-F1 0.889)

| category | precision | recall | F1 | support |
|---|---|---|---|---|
| product_quality_deviation | 0.936 | 0.931 | 0.934 | 174 |
| physical_defect | 0.894 | 0.956 | 0.924 | 387 |
| packaging | 0.941 | 0.927 | 0.934 | 259 |
| contamination | 0.866 | 0.890 | 0.878 | 145 |
| infestation | 0.788 | 0.621 | 0.695 | 66 |
| sensory | 0.910 | 0.917 | 0.914 | 277 |
| weight_quantity | 0.947 | 0.927 | 0.937 | 191 |
| process_related | 0.923 | 0.945 | 0.934 | 291 |
| customer_specific | 0.927 | 0.788 | 0.852 | 113 |

## Test vs legacy labels (n=1577, accuracy 0.922, macro-F1 0.904)

| category | precision | recall | F1 | support |
|---|---|---|---|---|
| product_quality_deviation | 0.914 | 0.941 | 0.927 | 135 |
| physical_defect | 0.898 | 0.978 | 0.936 | 369 |
| packaging | 0.942 | 0.935 | 0.938 | 261 |
| contamination | 0.931 | 0.872 | 0.900 | 109 |
| infestation | 0.875 | 0.712 | 0.785 | 59 |
| sensory | 0.931 | 0.950 | 0.940 | 241 |
| weight_quantity | 0.949 | 0.898 | 0.923 | 166 |
| process_related | 0.944 | 0.882 | 0.912 | 152 |
| customer_specific | 0.890 | 0.859 | 0.874 | 85 |

## Test vs synthetic ground truth (n=1577, accuracy 1.000, macro-F1 1.000)

| category | precision | recall | F1 | support |
|---|---|---|---|---|
| product_quality_deviation | 1.000 | 1.000 | 1.000 | 139 |
| physical_defect | 1.000 | 1.000 | 1.000 | 402 |
| packaging | 1.000 | 1.000 | 1.000 | 259 |
| contamination | 1.000 | 1.000 | 1.000 | 102 |
| infestation | 1.000 | 1.000 | 1.000 | 48 |
| sensory | 1.000 | 1.000 | 1.000 | 246 |
| weight_quantity | 1.000 | 1.000 | 1.000 | 157 |
| process_related | 1.000 | 1.000 | 1.000 | 142 |
| customer_specific | 1.000 | 1.000 | 1.000 | 82 |
