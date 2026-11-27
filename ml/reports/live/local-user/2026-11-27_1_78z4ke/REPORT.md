# Live collected data — measured evaluation

Collection window: 2026-11-25 through 2026-11-27 (Asia/Kolkata).

1403 logged minutes; 427 active minutes; 6 check-ins; 6 matched check-ins.

Anonymous user: local-user. Unmatched check-ins: 0; invalid ratings: 0; active feature rows missing or invalid (including 15-minute boundary context): 30.

## Load predictions versus user check-ins

One sample per check-in, using the mean generic load-model probability over active minutes in the preceding 15 minutes (matching app configuration). Stored normalised features are passed directly to the exported model. High load means rating above the median of all check-ins in this window; prediction is high at probability ≥ 0.5. This retrospective threshold defines relative load; it is not a fitted personal model. No model was retrained on these labels. Current exported-model predictions are recomputed, not historical boosted dashboard load scores.

| Metric | Measured value |
|---|---:|
| accuracy | 66.67% |
| macro_f1 | 62.50% |
| macro_precision | 80.00% |
| macro_recall | 66.67% |
| balanced_accuracy | 66.67% |
| majority_baseline_accuracy | 50.00% |

Confusion matrix (rows actual, columns predicted; low, high):

```text
[[3 0]
 [2 1]]
```

**Very small personal sample:** descriptive agreement only; not evidence of generalisation or an improvement over SWELL. Some windows may have few active minutes. The label median uses this evaluation window and is not a training-only deployment threshold.

## Alert feedback

8 positive out of 10 rated alerts (13 total alerts). This measures perceived alert usefulness, not classification accuracy.

## Existing SWELL results and combined data

The original SWELL CSVs in the parent reports folder remain unchanged. Their test population and labels differ from this personal live evaluation, so their metrics are not averaged with the live metrics. There are no user-supplied true condition labels in the collector database: `minutes.condition` is a model prediction. Condition accuracy and SWELL-plus-live supervised retraining are therefore unavailable. Do not train or evaluate using those predictions as ground truth.

Demo folders are excluded entirely. The source database is read only; exported outputs omit app names, domains, and raw feature vectors.

Regenerate from the repository root with `venv/bin/python ml/evaluate_live.py --user-id local-user --database "/path/to/collector.db" --end-date 2026-11-27`.
