# Model comparison: grocery-delivery-delays

The problem is ML1, a binary classification: Y = 1 if total delivery time (placed to delivered) is 45 minutes or more, else 0. The plan's primary metric is validation PR-AUC (`pr_auc`). After a zone x hour late-rate rule baseline (EXP_000), 10 experiment runs were made across 3 model families: logistic regression, random forest and histogram gradient boosting. 9 completed and 1 failed (EXP_003). The decisive step chose Logistic Regression EXP_002 on recall at a 10% alert budget, using the agreed tie-break, and it was approved.

## Candidates

Best run per family, picked by `recall_at_10pct_budget`. All metrics are on validation (n 6827, prevalence 0.1834). The gap is train minus validation ROC-AUC.

| Family | Runs | Failed | Best run | PR-AUC (primary) | ROC-AUC | Brier | ECE | Recall @10% budget | Precision @10% budget | Gap | Overfit | Train s | Size (bytes) | Interpretability |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Rule baseline (zone x hour) | 1 | 0 | EXP_000 | 0.3409 | 0.7124 | 0.1464 | 0.0864 | 0.234 | 0.4284 | 0.0049 | no | 0.01 | 1149 | high |
| Logistic regression | 4 | 1 | EXP_002 | 0.588 | 0.8555 | 0.1119 | 0.051 | 0.3602 | 0.6603 | -0.0115 | no | 0.09 | 1072 | high |
| Random forest | 3 | 0 | EXP_007 | 0.5746 | 0.8481 | 0.1185 | 0.0595 | 0.3466 | 0.6354 | 0.0436 | no | 2.29 | 20266994 | medium |
| Hist gradient boosting | 3 | 0 | EXP_010 | 0.5895 | 0.8598 | 0.112 | 0.0552 | 0.3594 | 0.6589 | 0.0456 | no | 4.44 | 890440 | medium |

## How each family progressed

**Baseline.** EXP_000 scored validation PR-AUC 0.3409 against a prevalence of 0.1834, with a ROC-AUC gap of 0.0049. The recorded next step set the bar: every model family must beat 0.3409 by 0.02.

**Logistic regression (EXP_001 → EXP_002 → EXP_003 → EXP_004).** EXP_001 started the family with default L2 regularisation (C=1.0) on the base features and reached PR-AUC 0.5633. Train and validation ROC-AUC were close (0.8329 vs 0.8424, gap -0.0095), which the registry read as underfitting. So EXP_002 changed `feature_set` from base to interactions, adding zone x load and zone x peak-hour terms. PR-AUC rose to 0.5880 (+0.0247 against EXP_001) and Brier improved from 0.1151 to 0.1119. Both runs logged lbfgs warnings: divide by zero, invalid value and overflow in matmul. EXP_003 then tried L1 (`penalty` l2 → l1, `C` 1.0 → 0.5) to keep only the interaction terms that carry signal. It **failed** before training with `ValueError: Solver lbfgs supports only 'l2' or None penalties, got l1 penalty.` EXP_004 re-ran it with `solver` lbfgs → liblinear and completed with PR-AUC 0.5879 and recall 0.3602. That used up the family's budget of 4 runs, so the family stopped.

**Random forest (EXP_005 → EXP_006 → EXP_007).** EXP_005 used fully grown trees (scikit-learn defaults, 200 trees). It reached PR-AUC 0.5681 but overfitted: train ROC-AUC 1.0000 against validation 0.8428, a gap of 0.1572, above 0.05. EXP_006 reduced complexity (`max_depth` null → 12, `min_samples_leaf` 1 → 25). The gap fell to 0.0431 and PR-AUC rose by 0.0073 to 0.5754, but Brier worsened from 0.1146 to 0.1184. EXP_007 doubled `n_estimators` from 200 to 400 to reduce the variance of the averaged prediction. PR-AUC moved -0.0008 to 0.5746, under the 0.005 improvement threshold, so the family stopped.

**Histogram gradient boosting (EXP_008 → EXP_009 → EXP_010).** EXP_008 ran 300 iterations at learning rate 0.1 with no early stopping. It reached PR-AUC 0.5610 but overfitted: train ROC-AUC 0.9758 against validation 0.8468, a gap of 0.1290. EXP_009 halved the learning rate (0.1 → 0.05), added L2 regularisation (0.0 → 1.0) and turned on early stopping (`max_iter` 300 → 1000, `n_iter_no_change` 20, `validation_fraction` 0.1). The gap fell to 0.0437, PR-AUC rose by 0.0262 to 0.5872, and Brier improved from 0.1164 to 0.1122. EXP_010 lowered the learning rate to 0.03 with up to 2000 iterations, for a finer fit. PR-AUC rose only +0.0023 to 0.5895, below the 0.005 threshold, so the family stopped.

## Rejected models

- **Histogram gradient boosting, EXP_010: category `computationally_expensive`.** *Strongest result:* recall at the 10% budget of 0.3594 (interval 0.3193 to 0.3995), only -0.0008 from the best (interval -0.0201 to 0.0149). It has the highest PR-AUC (0.5895) and ROC-AUC (0.8598), and it leads EXP_002 within each month: 0.4543 against 0.4451 in September and 0.2965 against 0.2868 in October. *Limitation:* it is rated medium on interpretability and needs SHAP or similar to explain. It has 246 trees and 7626 leaves, scores at 16.55 ms per thousand rows, is 890440 bytes and trains in 4.44 s, against 0.13 ms, 1072 bytes and 0.09 s for EXP_002. Its gap of 0.0456 sits close to the 0.05 limit. It is statistically and practically tied with EXP_002, so the tie-break decided, and it is the named challenger if the pilot shows that October-like conditions persist.
- **Random forest, EXP_007: category `computationally_expensive`.** *Strongest result:* recall at the 10% budget of 0.3466 (interval 0.3146 to 0.3835), statistically tied with the best. At a 5% budget a random forest leads: EXP_006 with 0.2045. *Limitation:* it is rated medium on interpretability. It has 400 trees and 251756 nodes, scores at 39.38 ms per thousand rows and is 20266994 bytes. It trails the best by 0.0136, more than the 0.01 meaningful difference, and stays a contender only because its interval reaches 0.0017. Its ECE of 0.0595 is the highest among the contenders.

## Final selection

**How it was decided.** The decisive agent agreed five success metrics before reading any result: BM1 (45-minute delivery attainment rate), BM2 (severe-delay rate), BM3 (late-delivery complaint rate), BM8 (late-order warning coverage at actionable lead time) and BM9 (dispatcher alert load). Only BM8 can be measured offline. The deciding metric was `recall_at_10pct_budget`, the offline estimate of BM8, with a 0.01 tie margin. PR-AUC is reported as a supporting metric. The steps were applied in this order:
1. **Gates.** The ROC-AUC gap had to be at most 0.05 and ECE no worse than the baseline's 0.0864. EXP_005 (0.1572) and EXP_008 (0.129) failed the overfitting gate, leaving 7 of 9 completed runs.
2. **Best on the selection metric.** EXP_002 scored 0.3602 (interval 0.3233 to 0.403). EXP_004 has the same value.
3. **Indistinguishable from the best.** Only EXP_001 was meaningfully worse (-0.0184, interval -0.0341 to -0.0036). EXP_002, EXP_004, EXP_006, EXP_007, EXP_009 and EXP_010 stayed in.
4. **Beats the baseline.** EXP_000 scored 0.234. All six contenders beat it by at least 0.02 with an interval above zero. EXP_002's lead was 0.1262 (interval 0.0614 to 0.1597).
5. **Tie-breaks.** Interpretability kept EXP_002 and EXP_004. Scoring time (0.13 ms for both) did not separate them. Model size (1072 against 1076 bytes) picked EXP_002, which matches the rule outcome.

**Selected:** Logistic Regression, **EXP_002**, with C 1.0, penalty l2, solver lbfgs, max_iter 2000 and the `interactions` feature set.

| Metric | Validation | Untouched test | Baseline on test |
|---|---|---|---|
| PR-AUC (primary) | 0.588 | 0.5606 | 0.3457 |
| Recall @10% budget (selection) | 0.3602 | 0.3108 | 0.2058 |
| Precision @10% budget | 0.6603 | 0.65 | 0.4258 |
| ROC-AUC | 0.8555 | 0.8259 | 0.6816 |
| Brier | 0.1119 | 0.1306 | 0.1681 |
| ECE | 0.051 | 0.0591 | 0.112 |

**Why:** it passes both gates and has the highest recall among eligible runs. It beats the rule baseline by 0.1262. Among the six runs statistically tied with it, the agreed tie-break picks it.
**Business implications:** at a 10% alert budget on the test period, flagging the riskiest orders would have caught 31.1% of late orders, with 65.0% of flags correct. The zone x hour rule managed 20.6% and 42.6%.
**Known limitations (as recorded):**
- **Test results.** Test PR-AUC is 0.5606 against 0.5880 on validation. The late share was 0.0942 in training, 0.1834 in validation and 0.2093 in test, so the model needs retraining or recalibration before use.
- **Budget not set.** The 10% budget is the plan's working assumption. At a 5% budget random forest EXP_006 leads (0.2045 against 0.2013). At 20% EXP_002 still leads (0.5895).
- **October.** In October EXP_002 is the lowest contender (0.2868 against 0.2965 for EXP_010). Recall falls for every run as the late share rises from 0.1022 to 0.2555, so 0.3602 may overstate coverage. East (late share 0.3874) gets the lowest recall, 0.2218 for EXP_002.
- **Calibration.** It is pooled across that regime shift and must be checked in shadow mode.
- **lbfgs warnings.** EXP_002 logs numerical warnings with lbfgs. EXP_004 is an equivalent fallback (difference 0.0, interval -0.0038 to 0.0026) with no recorded warnings.
- **Production.** Scoring must build the zone interaction terms exactly as training did. The model scores only at placement.
- **Pilot and data checks.** Offline recall is necessary, not proof, for BM1, BM2 and BM3. Score freshness must be confirmed in shadow mode, and Ops IT must confirm that distance_km is not taken from driver GPS.

**Business success status: unverified.** BM1 can only be checked in the shadow-mode pilot with dispatcher actions, because offline metrics measure ranking quality only.
**Artifacts:** `04_models/EXP_002/model.pkl` (weights), `04_models/EXP_002/preprocessing.pkl`, `04_models/EXP_002/model_config.json`, `04_models/EXP_002/training_history.json`, `05_selection/model_card.md`; logs `03_experiments/registry.jsonl` and `03_experiments/run_log.txt`.

## Traceability

All 10 of 10 DAG data rules passed. Gaps: none. Every value above is copied from experimentation_dag.json, which build_dag.py generated from the experiment registry.
