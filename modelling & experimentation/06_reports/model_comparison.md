# Model comparison: grocery-delivery-delays

This is a binary classification problem, ML1: Y = 1 if total delivery time (placed to delivered) is 45 minutes or more, else 0. The primary metric is validation PR-AUC (`pr_auc`). After a zone x hour late-rate rule baseline (EXP_000), 3 model families were tested in 10 experiments: 9 completed and 1 failed. Logistic Regression EXP_002 was approved; it was within 0.005 PR-AUC of the best run and trained faster, so the tie-break rule picked it. The business success criteria are still **unverified**.

## Candidates

Validation metrics are for each family's best run. The gap is train minus validation ROC-AUC (threshold 0.05).

| Family | Runs | Failed | Best run | PR-AUC | ROC-AUC | Brier | Log loss | ECE | Recall @10% | Precision @10% | Gap | Overfit | Train s | Size (bytes) | Interpretability |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Rule baseline (zone x hour) | 1 | 0 | EXP_000 | 0.3409 | 0.7124 | 0.1464 | 0.4699 | 0.0864 | 0.234 | 0.4284 | 0.0049 | no | 0.02 | 1149 | high |
| Logistic Regression | 4 | 1 | EXP_002 | 0.588 | 0.8555 | 0.1119 | 0.3536 | 0.051 | 0.3602 | 0.6603 | -0.0115 | no | 0.11 | 1072 | high |
| Random Forest | 3 | 0 | EXP_006 | 0.5754 | 0.8481 | 0.1184 | 0.3692 | 0.0595 | 0.345 | 0.6325 | 0.0431 | no | 1.61 | 10092083 | medium |
| Histogram Gradient Boosting | 3 | 0 | EXP_010 | 0.5895 | 0.8598 | 0.112 | 0.3531 | 0.0552 | 0.3594 | 0.6589 | 0.0456 | no | 5.61 | 890440 | medium |

Validation prevalence is 0.1834 on 6827 orders for every row. The business metrics are recall and precision when the riskiest 10% of orders are flagged.

## How each family progressed

**Baseline (EXP_000).** The zone x hour rule reached validation PR-AUC 0.3409 against a prevalence of 0.1834, with no sign of overfitting (gap 0.0049). The recorded next step: every model family must beat validation PR-AUC 0.3409 by 0.02 to be approved.

**Logistic Regression (EXP_001 → EXP_002 → EXP_003 → EXP_004).** EXP_001 started the family with default L2 regularisation (C=1.0) on the base features. It reached validation PR-AUC 0.5633 with a gap of -0.0095, and fitting raised matmul warnings (divide by zero, invalid value, overflow). Train and validation ROC-AUC were close (0.8329 vs 0.8424), so the model looked underfit. EXP_002 therefore switched `feature_set` from base to interactions, adding zone x load and zone x peak-hour terms. Validation PR-AUC rose to 0.5880 (+0.0247 vs EXP_001), and Brier improved from 0.1151 to 0.1119. The same matmul warnings were recorded. EXP_003 tried L1 regularisation (`C` 1.0 to 0.5, `penalty` l2 to l1) to keep only the interaction terms that carry signal. It **failed** before training with `ValueError: Solver lbfgs supports only 'l2' or None penalties, got l1 penalty.` EXP_004 re-ran the same L1 configuration with `solver` changed from lbfgs to liblinear. It reached validation PR-AUC 0.5879 with a gap of -0.0115; its change against EXP_003 is null. The family stopped there because its budget of 4 runs was used up.

**Random Forest (EXP_005 → EXP_006 → EXP_007).** EXP_005 started with fully grown trees (scikit-learn defaults, 200 trees). It reached validation PR-AUC 0.5681 but was flagged for overfitting: train ROC-AUC 1.0000 vs validation 0.8428, a gap of 0.1572, above 0.05. To reduce complexity, EXP_006 set `max_depth` from null to 12 and `min_samples_leaf` from 1 to 25. The gap fell to 0.0431 and PR-AUC rose to 0.5754 (+0.0073), but calibration got worse (Brier 0.1146 to 0.1184). EXP_007 doubled `n_estimators` from 200 to 400 to reduce the variance of the averaged prediction. PR-AUC moved -0.0008 to 0.5746, below the 0.005 improvement threshold, so the family stopped.

**Histogram Gradient Boosting (EXP_008 → EXP_009 → EXP_010).** EXP_008 started with 300 iterations at learning rate 0.1 and no early stopping. It reached validation PR-AUC 0.5610 but was flagged for overfitting: train ROC-AUC 0.9758 vs validation 0.8468, a gap of 0.1290. To reduce complexity, EXP_009 made these changes:
- `learning_rate`: 0.1 to 0.05
- `l2_regularization`: 0.0 to 1.0
- `early_stopping`: false to true, with `n_iter_no_change` 20 and `validation_fraction` 0.1 added
- `max_iter`: 300 to 1000

The gap fell to 0.0437, PR-AUC rose to 0.5872 (+0.0262), and Brier improved from 0.1164 to 0.1122. EXP_010 set `learning_rate` to 0.03 and `max_iter` to 2000, for a finer fit under early stopping. PR-AUC moved +0.0023 to 0.5895, below the 0.005 threshold, so the family stopped.

## Rejected models

- **Random Forest, EXP_006: `inferior`.** Strongest result: best validation PR-AUC 0.5754, Brier 0.1184, train-validation ROC-AUC gap 0.0431, 1.6s to train, 10.09 MB. Limitation: "Its best validation PR-AUC is 0.0126 below the selected model's, recall at the 10% budget 0.3450 vs 0.3602."
- **Histogram Gradient Boosting, EXP_010: `computationally_expensive`.** Strongest result: best validation PR-AUC 0.5895, Brier 0.1120, train-validation ROC-AUC gap 0.0456, 5.6s to train, 0.89 MB. Limitation: "Its validation PR-AUC is within 0.005 of the selected model's, but it takes 5.61s to train vs 0.11s, is 0.89 MB vs 1.1 KB, and is less interpretable (medium vs high)."

## Final selection

**Status: approved. Logistic Regression, EXP_002.** Configuration: `C` 1.0, `penalty` l2, `solver` lbfgs, `max_iter` 2000, feature set `interactions`.

| Metric | Validation | Test (untouched) | Rule baseline on test |
|---|---|---|---|
| PR-AUC (primary) | 0.588 | 0.5606 | 0.3457 |
| Recall @10% budget | 0.3602 | 0.3108 | 0.2058 |
| Precision @10% budget | 0.6603 | 0.65 | 0.4258 |
| Prevalence | 0.1834 | 0.2093 | 0.2093 |
| Orders (n) | 6827 | 4597 | 4597 |

**Selection reason (as recorded).** EXP_002 (validation PR-AUC 0.5880) is within 0.005 of the best eligible run, Histogram Gradient Boosting EXP_010 (0.5895), and trains faster (0.11s vs 5.61s), so the tie-break rule selects it. It passes the selection rules: a train-validation ROC-AUC gap of -0.0115 (at most 0.05) and a Brier score of 0.1119 (rule baseline 0.1464). It beats the rule baseline's validation PR-AUC (0.3409) by 0.2471.

**Business implications.** "At a 10% alert budget on the test period, flagging the riskiest orders would have caught 31.1% of late orders with 65.0% of flags correct, against 20.6% and 42.6% for the zone x hour rule."

**Known limitations.**
- Test PR-AUC is 0.5606 vs validation 0.5880. Test prevalence is 0.2093 vs 0.1834 in validation, after the October 2026 change.
- It scores only at placement, so it can't react to what happens after an order is placed.
- It was trained only on orders placed before September 2026. The late share was 0.0942 in training, 0.1834 in validation and 0.2093 in test, so retrain or recalibrate before use.
- The 10% alert budget is an assumption; the client hasn't set one.
- Cancelled orders are excluded from the label; the client hasn't decided how to treat them.

**Business success criteria: unverified.** BM1 (total delivery time under 45 minutes) can only be checked in the shadow-mode pilot with dispatcher actions. Offline metrics measure ranking quality only.

**Artifacts** (relative to the experimentation root): weights `04_models/EXP_002/model.pkl`; preprocessing `04_models/EXP_002/preprocessing.pkl`; model config `04_models/EXP_002/model_config.json`; training history `04_models/EXP_002/training_history.json`; model card `05_selection/model_card.md`; experiment logs `03_experiments/registry.jsonl` and `03_experiments/run_log.txt`.

## Traceability

The DAG data rules passed (10/10). Gaps: none.

Every value above is copied from experimentation_dag.json, which build_dag.py generated from the experiment registry.
