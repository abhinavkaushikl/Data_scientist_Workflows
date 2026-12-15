# Model selection: grocery delivery delays (ML1, late-order warning at placement)

We select **EXP_002, Logistic Regression**. It warns dispatchers about 0.3602 of late orders at a 10% alert budget, against 0.234 for today's zone x hour rule. Three other model types came out statistically level with it on that measure, so the rules agreed in advance decided between them. Those rules prefer the model Ops IT can read, run and maintain most easily.

## What success means (agreed before any result was read)

The criteria analyst fixed these from the brief, the formulation and the modelling plan before anyone looked at a result. The evidence records the criteria file's hash, so they cannot have changed since.

**Agreed success metrics**

| Id | What it measures | Can offline data show it? |
|---|---|---|
| BM1 | 45-minute delivery attainment rate | No. Only the pilot can show how warnings change it. Offline, recall at the alert budget is the nearest stand-in: it is necessary for BM1 to improve, but it does not prove it. |
| BM2 | Severe-delay rate (total delivery time over 60 minutes) | No. Offline, severe-delay capture at the same budget shows whether the warnings reach the worst orders. It is reported, but it does not decide. |
| BM3 | Late-delivery complaint rate | No. It can be judged only between pilot arms, after a complaint-maturity buffer. Recall at the budget bears on it only weakly and indirectly. |
| BM8 | Late-order warning coverage at actionable lead time | Yes. Recall at the alert budget is its offline estimate. Orders are scored at placement, so every warning comes 45 minutes ahead of the 45-minute mark. |
| BM9 | Dispatcher alert load | Held fixed, not measured. Every run flags the same share of orders, so all runs are compared at the same dispatcher workload. |

**Selection metric: recall at a 10% alert budget.** If dispatchers can attend to only the riskiest 10% of orders, this is the share of the orders that will run 45 minutes or more that they are warned about. It serves BM1 and is the offline estimate of BM8. The formulation says of it: "This most closely mirrors the operational use. Missed or late warnings cannot contribute to BM1". The client has not set the alert budget. The 10% figure is the plan's working assumption, so the evidence also reports other budgets.

**Gates** (a run must pass both):
- **Overfitting:** the train-minus-validation ROC-AUC gap is at most 0.05. This comes from the plan's decision rules. ROC-AUC is used because the late share shifts across the validation window.
- **Calibration:** the run's ECE is no worse than the rule baseline's. The formulation asks for calibrated risk, so that thresholds stay stable and dispatchers trust the numbers, but it gives no numeric limit.

**Meaningful difference.** A run counts as worse than the best only if two things hold together. It trails by at least 0.01, which is one more late order in every hundred missed at the same workload. And the 95% paired day-block bootstrap interval of the difference lies below zero. Runs that don't meet both are tied with the best.

**Beating the baseline.** The formulation says "ML is justified only if it clearly beats the rule". A run must beat the rule baseline's recall by at least 0.02, the plan's margin, with an interval of the advantage above zero. If no run did, no model would be approved and the rule would stay.

**Tie-break order**, applied only among tied runs:
1. Interpretability, higher preferred, because Ops IT will maintain the model and dispatch managers must trust it.
2. Scoring time, lower preferred, because warnings must reflect what is happening within minutes.
3. Model size, smaller preferred, because it is simpler for Ops IT to ship and roll back.
4. Training time, lower preferred, because retraining is a recurring cost.

The privacy rule is absolute: no run may use driver GPS-derived features. None does.

## The evidence

The validation window holds 6827 orders over 61 days. The late share is 0.1834, and 688 orders are severe delays. Every recorded validation metric was reproduced from the saved scores. The intervals come from 1000 paired day-block resamples, and every run is resampled on the same days.

| Run | Family | Recall at 10% budget [95% CI] | Difference from best [95% CI] | Gates (overfit gap; ECE) | Beats baseline (advantage [95% CI]) |
|---|---|---|---|---|---|
| **EXP_002** | logistic regression | **0.3602** [0.3233, 0.403] | best | pass (-0.0115; 0.051) | yes, 0.1262 [0.0614, 0.1597] |
| EXP_004 | logistic regression | 0.3602 [0.3226, 0.4] | 0.0 [-0.0038, 0.0026], tied | pass (-0.0115; 0.0507) | yes, 0.1262 [0.0613, 0.1592] |
| EXP_010 | gradient boosting | 0.3594 [0.3193, 0.3995] | -0.0008 [-0.0201, 0.0149], tied | pass (0.0456; 0.0552) | yes, 0.1254 [0.0624, 0.155] |
| EXP_009 | gradient boosting | 0.3562 [0.3214, 0.3934] | -0.004 [-0.0256, 0.0154], tied | pass (0.0437; 0.0549) | yes, 0.1222 [0.0596, 0.1536] |
| EXP_007 | random forest | 0.3466 [0.3146, 0.3835] | -0.0136 [-0.0305, 0.0017], tied | pass (0.0436; 0.0595) | yes, 0.1126 [0.0483, 0.1432] |
| EXP_006 | random forest | 0.345 [0.3144, 0.384] | -0.0152 [-0.0308, 0.0008], tied | pass (0.0431; 0.0595) | yes, 0.111 [0.0485, 0.1408] |
| EXP_001 | logistic regression | 0.3419 [0.312, 0.3793] | -0.0184 [-0.0341, -0.0036], **meaningfully worse** | pass (-0.0095; 0.0484) | yes, 0.1078 [0.0445, 0.1396] |
| EXP_005 | random forest | 0.3466 [0.316, 0.396] | -0.0136 [-0.0231, 0.0082] | **fails** overfit gap (0.1572; 0.0493) | not eligible |
| EXP_008 | gradient boosting | 0.3411 [0.3074, 0.3829] | -0.0192 [-0.0414, 0.0024] | **fails** overfit gap (0.129; 0.0611) | not eligible |

**Baseline.** EXP_000, the zone x hour late-rate rule, catches 0.234 [0.2048, 0.299] of late orders at the 10% budget. Its ECE of 0.0864 sets the calibration gate. Its overfit gap is 0.0049.

**Failed run.** EXP_003, a logistic regression with an L1 penalty and the lbfgs solver, failed with "Solver lbfgs supports only 'l2' or None penalties". It produced no result. EXP_004 is the corrected version.

## What the analysts found

### Performance
EXP_002 and EXP_004 share the top recall at the 10% budget, 0.3602. Gradient boosting EXP_010 (0.3594) and EXP_009 (0.3562) are tied with them, both statistically and in practice. The random forests EXP_006 and EXP_007 are tied only statistically, and EXP_001 is the only eligible run that is meaningfully worse. Every contender clearly beats the rule baseline. PR-AUC, ROC-AUC, the within-month figures and the 5% budget lean slightly towards other runs, but always within overlapping intervals. Performance alone can't separate logistic regression from gradient boosting.

### Robustness
EXP_005 (0.1572) and EXP_008 (0.129) fail the overfitting gate. The logistic runs are the most robust contenders. Their overfit gap is -0.0115, their ECE the lowest (0.051 and 0.0507), and no zone is weak for them alone. The tree contenders pass the gate with little headroom, at 0.0431 to 0.0456. Every run, the rule included, catches a smaller share of late orders in October and in east. There the late share is higher, so the same 10% budget covers fewer of them. EXP_002's lead is fragile: it was built in September, and in October the gradient boosting runs sit marginally ahead, by less than the meaningful difference.

### Operations
EXP_002 and EXP_004 are the easiest to hand to Ops IT. Each has 44 coefficients, scores at 0.13 ms per thousand rows and is smaller than the rule baseline (1072 and 1076 bytes against 1149). The tree contenders carry thousands of decision points and need attribution tools to explain. None of them comes near a latency problem, and none uses driver GPS. EXP_002's training logs numerical warnings, so Ops IT will need a documented check for them.

## The decision

These are the success metrics we agreed: BM1 (45-minute attainment), BM2 (severe delays), BM3 (late-delivery complaints), BM8 (warning coverage) and BM9 (dispatcher alert load). On recall at a 10% alert budget, which serves BM1 and is the offline estimate of BM8, we select **EXP_002 (Logistic Regression)**. Here is why. It passes both gates. It has the highest recall of any eligible run. It beats the rule by 0.1262 (interval 0.0614 to 0.1597). Among the six runs tied with it, the agreed tie-break picks it as the most interpretable, fastest-scoring and smallest model.

1. **Gates.** EXP_005 and EXP_008 fail the overfitting gate. 7 of 9 completed runs remain: EXP_001, EXP_002, EXP_004, EXP_006, EXP_007, EXP_009 and EXP_010.
2. **Best on the selection metric.** EXP_002 is best at 0.3602, and EXP_004 matches it.
3. **Tied with the best.** EXP_002, EXP_004, EXP_006, EXP_007, EXP_009 and EXP_010 are tied. EXP_001 drops out because it trails by 0.0184 and its interval lies wholly below zero.
4. **Beats the baseline.** All six contenders clear the 0.02 margin with intervals above zero.
5. **Tie-break 1, interpretability.** The plan rates EXP_002 and EXP_004 high and the four tree runs medium, so the two logistic runs stay.
6. **Tie-break 2, scoring time.** Both score at 0.13 ms per thousand rows, so this step separates nothing.
7. **Tie-break 3, model size.** EXP_002 is 1072 bytes and EXP_004 is 1076. That margin makes no practical difference. Training time, the next criterion, points the same way (0.09 s against 1.19 s).

**This follows the agreed rules.** The rule outcome is EXP_002, and we have not deviated. EXP_002 and EXP_004 are practically the same model: their difference is 0.0, with interval -0.0038 to 0.0026. EXP_004 has sparser coefficients (35 non-zero) and no recorded training warnings. Neither is an agreed criterion, so they don't override the written order. They do make EXP_004 the ready fallback if the refit of EXP_002 fails to reproduce its recorded metrics.

## Why not the others

**Gradient boosting (best run EXP_010): computationally expensive.** On the agreed metric it is level with EXP_002: 0.3594, a difference of -0.0008 with interval -0.0201 to 0.0149. It has the highest PR-AUC (0.5895) and ROC-AUC (0.8598), and it is ahead within each month. So the agreed tie-break decided. Gradient boosting is rated medium on interpretability and, per the plan, needs SHAP or similar to explain. It also costs more on every measure: 16.55 ms per thousand rows, 890440 bytes and 4.44 s to train, against 0.13 ms, 1072 bytes and 0.09 s. Its overfit gap of 0.0456 sits close to the 0.05 limit, and EXP_008 in this family failed that gate (0.129). It is the named challenger for the pilot.

**Random forest (best run EXP_007): computationally expensive.** It reaches 0.3466 (interval 0.3146 to 0.3835). It trails the best by 0.0136, more than the 0.01 meaningful difference, and stays a contender only because the upper end of its interval is 0.0017. It leads only at a tighter 5% budget, where EXP_006 has 0.2045. It is rated medium on interpretability. It is the heaviest and slowest contender: 400 trees, 251756 nodes, 39.38 ms per thousand rows and 20266994 bytes. Its ECE (0.0595) is the highest among the contenders. EXP_005 in this family failed the overfitting gate (0.1572).

Within logistic regression, EXP_001 drops the zone interaction terms. It is meaningfully worse than EXP_002, at -0.0184 with interval -0.0341 to -0.0036. EXP_003 failed.

## Risks and what would change the decision

- **The alert budget is an assumption.** The client has not set it. At 5% the leader becomes random forest EXP_006, with 0.2045 against EXP_002's 0.2013, and the evidence has no intervals at that budget. At 20% EXP_002 still leads, with 0.5895. If the client sets a budget other than 10%, rerun the evidence at that budget under the same criteria before deployment.
- **Production will look like October, not September.** EXP_002's lead was built in September. In October it is the lowest contender (0.2868 against 0.2965 for EXP_010), a gap below the 0.01 meaningful difference, and with no single-month interval to judge it by. The window holds only one post-change month. If the pilot shows gradient boosting meaningfully ahead on post-change data under the agreed rule, revisit this choice.
- **Recall falls when more orders are late.** From September to October the late share rises from 0.1022 to 0.2555, and EXP_002's recall falls from 0.4451 to 0.2868. The window-wide 0.3602 may overstate what dispatchers will see. East, with a late share of 0.3874, gets the lowest recall of any zone (0.2218).
- **Calibration has not been shown in the new regime.** ECE is pooled over both months. Check in shadow mode that displayed risks still mean what they say.
- **Training warnings and feature build.** EXP_002's lbfgs fit logs numerical warnings. The finalize step stops unless the refit reproduces the recorded metrics. Production must build the zone interaction terms exactly as training did.
- **Offline is not the business outcome.** Recall at the budget is necessary for BM1, BM2 and BM3, but it doesn't prove them. Only the controlled pilot can show attainment, severe delays and complaints improving. Once dispatchers act on warnings, measured coverage (BM8) is shaped by those actions.
- **Freshness and privacy.** Shadow mode must confirm that the live zone-load features keep warnings within minutes. Ops IT should confirm that distance_km is not derived from driver GPS.

## Traceability

- Criteria: `05_selection/decision/criteria.json`, sha256 prefix `572086ae1a8b`, written before any result was read. Its sources are `briefs/2026-12-09-grocery-delivery-delays.json`, `formulations/2026-12-09-grocery-delivery-delays.json` and `01_plan/modelling_plan.json`.
- Registry: `03_experiments/registry.jsonl`, sha256 prefix `ff38bf2f716c`, with each run's saved validation scores and `03_experiments/validation_outcomes.npz`.
- Evidence: `05_selection/decision/evidence.json`, from decisive-agent evidence.py 0.1.0. It includes the rule outcome, EXP_002.
- Assessments: `05_selection/decision/assessments/performance.json`, `robustness.json` and `operations.json`.
- Decision: `05_selection/decision/decision.json`.
