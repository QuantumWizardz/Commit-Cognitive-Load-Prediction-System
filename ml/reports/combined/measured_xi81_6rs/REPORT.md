# Measured SWELL + real-user results

This report brings both evaluations together. It does not report a pooled accuracy or a newly trained combined model.

Live window: 2026-11-25T00:00:00+05:30 through 2026-11-28T00:00:00+05:30 (end exclusive). 1403 logged minutes; 427 active minutes; 6 matched check-ins; 0 unmatched.

| Data | Task | Accuracy | Macro F1 | Balanced accuracy | Majority accuracy |
|---|---|---:|---:|---:|---:|
| SWELL | Condition (3 classes) | 42.15% | 39.77% | 43.35% | 42.13% |
| SWELL | Load (low/high) | 53.72% | 47.23% | 52.03% | 66.49% |
| SWELL | Stress (binary) | 67.14% | 62.30% | 64.59% | 71.80% |
| Live | Load (low/high) | 66.67% | 62.50% | 66.67% | 50.00% |

![Measured metrics matrix](metrics_matrix.png)

## Confusion matrices

Live load (rows actual, columns predicted; low then high):

```text
[[3 0]
 [2 1]]
```

![Live load confusion](live_load_confusion.png)

SWELL condition: original out-of-person test predictions.

![SWELL condition confusion](swell_condition_confusion_loso.png)

SWELL load: original out-of-person test predictions.

![SWELL load confusion](swell_load_confusion_loso.png)

## Interpretation

SWELL metrics are means across 25 participant folds on minute-level data. Live metrics count check-in events, with predictions averaged over the preceding 15 minutes. SWELL load uses per-person block-rating medians; live labels use the median of check-in ratings in the evaluation window. These are different evaluation protocols, so averaging the scores or adding their confusion matrices would not give a valid combined benchmark.

The notebook did not save row-level SWELL out-of-fold predictions to disk. The original SWELL confusion images are included as generated; counts are not reconstructed from summary metrics.

The live sample is preliminary personal agreement, not evidence of generalisation or improved performance. Precision and recall for the live evaluation are available in its source summary. Positive alert feedback is a separate usefulness measure, not accuracy.

Automatic personal learning is implemented, but at least 20 matched check-ins plus fresh validation are needed before a candidate can be promoted. This report evaluates the existing generic model. Live condition accuracy and a jointly retrained condition model require independently collected true condition labels.

Live source: `/Users/matrix/Desktop/Sem 5/ML/Project/Commit/ml/reports/live/local-user/2026-11-27_1_78z4ke`. SWELL sources: `ml/reports/condition_results.csv`, `load_results.csv`, `stressed_results.csv`. Demo artifacts are excluded.
