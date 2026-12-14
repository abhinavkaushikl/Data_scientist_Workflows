# Decision contract

Everything the Decisive Agent writes lives in `<root>/05_selection/decision/`, where `<root>` is the experimentation root (default `modelling & experimentation`). Each file has one author.

| File | Written by | When |
|---|---|---|
| `human_feedback.json` | the lead | after checkpoint 1, before anything else; updated after checkpoint 2 |
| `criteria.json` | criteria analyst | before any result is read, after checkpoint 1 |
| `evidence.json` | `scripts/evidence.py` | after the criteria pass `--check-criteria` |
| `assessments/performance.json`, `robustness.json`, `operations.json` | the three analysts | after the evidence |
| `decision.json`, `decision.md` | the lead | last, after checkpoint 2 |

## human_feedback.json

The lead's record of the two human feedback checkpoints, as its prompt defines it (`checkpoint_1`, `checkpoint_2`, `user_requirements`, `inherited_from_upstream`, `priority_decisions`, `unresolved_conflicts`). The user answers checkpoint 1 before any result is read, so what they said then is a source for the criteria, like the brief. The guard starts the criteria analyst only once `checkpoint_1.status` is `completed`, and lets the lead write the decision only once `checkpoint_2.status` is `completed`. Numbers in the user's own words count as traced in every audit.

After the decision, `python3 scripts/run_grocery_experiments.py --finalize` refits only the selected run, checks it reproduces its recorded validation metrics, scores the untouched test set once and writes `05_selection/selection.json` for the DAG.

## Metric vocabulary

Use these names in criteria. A metric marked *resampled* gets a 95% paired bootstrap interval in the evidence.

| Name | Better | Resampled | Meaning |
|---|---|---|---|
| `recall_at_budget` | higher | yes | share of late orders flagged when the riskiest `alert_budget_share` of orders are flagged |
| `precision_at_budget` | higher | yes | share of flagged orders that are late, at the same budget |
| `severe_delay_capture_at_budget` | higher | yes | share of orders over `severe_delay_minutes` flagged at the budget |
| `pr_auc` | higher | yes | average precision, threshold-free; depends on prevalence |
| `roc_auc` | higher | yes | ranking quality, independent of prevalence |
| `brier` | lower | yes | mean squared error of the probabilities |
| `log_loss` | lower | yes | |
| `ece` | lower | yes | expected calibration error, 10 equal-width bins |
| `overfit_gap` | lower | no | train minus validation ROC-AUC, from the registry |
| `period_spread` | lower | no | max minus min of the selection metric across validation months |
| `train_seconds`, `predict_ms_per_1k_rows`, `model_size_bytes` | lower | no | from the registry's `cost` |
| `interpretability` | higher | no | `low` < `medium` < `high`, from the plan's candidate algorithms |

Tie-breaks may also use `selection_value`.

## criteria.json

Every `quote` must appear verbatim in one of `sources`. Every `traces_to` entry must name a formulation id (`BM1`, `ML1`, `MAP1`) or a dotted path that exists (`plan.decision_rules.overfitting_gap_threshold`, `formulation.evaluation_strategy.offline_evaluation`, `brief.non_functional_requirements.privacy`). `evidence.py --check-criteria` checks all of it and reads no result.

```json
{
 "written_by": "criteria-analyst",
 "written_before_results": true,
 "ml_problem_id": "ML1",
 "sources": ["briefs/<file>.json", "formulations/<file>.json", "<root>/01_plan/modelling_plan.json"],
 "agreed_success_metrics": [
  {"id": "BM1", "name": "...", "quote": "verbatim from the formulation", "measurable_offline": false,
   "how_offline_evidence_relates": "how a validation metric stands in for it, or why nothing offline can"}
 ],
 "selection_metric": {"name": "<vocabulary, higher is better, resampled>", "why": "...", "quote": "...", "traces_to": ["BM1", "MAP1"]},
 "operating_point": {"alert_budget_share": 0.10, "severe_delay_minutes": 60, "why": "where these come from; say if the client hasn't set them"},
 "supporting_metrics": [{"name": "...", "why": "...", "traces_to": ["..."]}],
 "gates": [{"metric": "...", "direction": "at_most", "limit": 0.05, "why": "...", "traces_to": ["..."]}],
 "meaningful_difference": {"method": "paired_bootstrap_ci", "threshold": 0.01, "confidence": 0.95, "why": "..."},
 "baseline_requirement": {"metric": "...", "min_margin": 0.02, "must_be_significant": true, "why": "...", "quote": "..."},
 "tie_break_order": [{"criterion": "...", "prefer": "higher", "why": "..."}],
 "nfr_constraints": [{"nfr": "deployment_and_maintenance", "quote": "...", "how_it_is_applied": "..."}],
 "user_input": [{"id": "U1", "used_in": "gates[2]"}, {"id": "U2", "declined_because": "..."}]
}
```

- `agreed_success_metrics` must include every id in the formulation's `scientist_agreement.primary_business_success_metrics`.
- `selection_metric.traces_to` must name at least one agreed success metric.
- A gate's `limit` is a number, or `"baseline"` for the baseline run's value of the same metric.
- `meaningful_difference.threshold` is on the selection metric's scale. With `paired_bootstrap_ci`, a run is *meaningfully worse* than the best only if it trails by at least the threshold **and** the interval of the difference lies below 0. With `absolute_threshold`, trailing by the threshold is enough.
- `user_input`: one entry per contribution the user made at checkpoint 1 (every `user_input` item in `human_feedback.json` except `no_additional_input`), with `used_in` (where the criteria use it) or `declined_because`. A choice based on it quotes the user's words verbatim and traces to its `U` id; list `<root>/05_selection/decision/human_feedback.json` in `sources`.
- `baseline_requirement`: a run beats the baseline if its advantage on `metric` is at least `min_margin`, and, if `must_be_significant`, the interval of the advantage lies above 0.

## evidence.json

Written by `evidence.py`; nobody edits it. Top-level keys: `inputs` (with the registry's and the criteria's sha256), `metrics_verified`, `validation` (orders, prevalence, days, severe delays, by month and zone), `selection_metric` (`name`, `label`, `registry_key`), `bootstrap`, `meaningful_difference`, `baseline`, `candidates`, `failed_runs`, `best_eligible`, `contenders`, `best_by_family`, `budget_sensitivity` and `rule_outcome`.

Each candidate has `selection_value`, `selection_ci`, `metrics` and `metric_ci`, `gates` (each with `rule`, `value`, `limit`, `direction`, `passed`), `eligible`, `diff_vs_best` and `diff_ci`, `meaningfully_worse_than_best`, `indistinguishable_from_best`, `vs_baseline`, `overfit_gap`, `period_spread`, `by_month`, `by_zone`, `recall_at_budgets`, `cost`, `complexity` and `interpretability`.

`contenders` are the eligible runs that are not meaningfully worse than the best and that beat the baseline. `rule_outcome` is what the written rules give: the tie-break order applied to the contenders. Each step lists the runs it kept.

## assessments/<analyst>.json

```json
{
 "analyst": "performance",
 "question": "the question this analyst answers",
 "summary": "three or four sentences",
 "findings": [{"finding": "...", "experiment_ids": ["EXP_002"], "evidence": ["candidates[EXP_002].selection_ci"]}],
 "favoured": ["EXP_..."],
 "concerns": ["..."],
 "by_family": {"<model_family>": "one sentence"}
}
```

Every number must trace to the evidence or the criteria. Check with `evidence.py --audit <file>`.

## decision.json

```json
{
 "status": "approved",
 "selected_experiment_id": "EXP_...",
 "selection_statement": "We agreed ... (BMx) ... On <selection metric> we select EXP_... because ...",
 "reasoning_steps": [{"name": "...", "result": ["EXP_..."], "text": "..."}],
 "rejected": [{"model_family": "...", "best_experiment_id": "EXP_...", "category": "...",
               "strongest_result": "...", "limitation": "...", "reason": "..."}],
 "follows_rule_outcome": true,
 "deviation": null,
 "risks": ["..."],
 "no_model_reason": null,
 "analyst_findings": {"performance": "...", "robustness": "...", "operations": "..."},
 "human_feedback": {"checkpoint_1": {"status": "completed"}, "checkpoint_2": {"status": "completed"}}
}
```

- `status`: `approved` or `no_model_approved`. An approved run must pass every gate, beat the baseline and not be meaningfully worse than the best.
- `selection_statement` names the selected run, the selection metric and the agreed success metric it serves.
- `rejected`: one entry per other family that ran. `category` is one of `inferior`, `unstable`, `overfitted`, `poorly_calibrated`, `not_better_than_baseline`, `computationally_expensive` or `failed`, and must agree with the evidence: `overfitted` needs a failed overfitting gate, `inferior` a lower selection value than the selected run, `computationally_expensive` a higher cost, `unstable` a larger period spread, `poorly_calibrated` a failed calibration gate or a higher ECE, `not_better_than_baseline` an unmet baseline requirement, and `failed` no completed run.
- If the decision differs from `rule_outcome`, set `follows_rule_outcome` to false and `deviation` to `{"rule_outcome": "<id or null>", "why": "..."}`. Otherwise `follows_rule_outcome` is true and `deviation` null.
- `reasoning_steps[].result` lists candidate ids only.
- `human_feedback`: the complete record, identical to `human_feedback.json`, with both checkpoints `completed`. A request the user made after seeing the results, such as a different run or a changed gate, is a `deviation` with their reason, or an open item in `unresolved_conflicts`; never a change to `criteria.json`. `--finalize` copies the record into `selection.json`, so the DAG shows it.

## decision.md

A title, then two or three sentences before the first section: the selected run, its selection-metric value against the baseline's, and how many other runs were tied with it and from which families, counted from `evidence.json`. Then these sections, in this order:

1. `## What success means (agreed before any result was read)`: every agreed success metric by id, and the selection metric.
2. `## The evidence`
3. `## What the analysts found`
4. `## The decision`: names the selected run.
5. `## Why not the others`
6. `## Risks and what would change the decision`
7. `## Traceability`

Every number must trace to the evidence or the criteria. `evidence.py --check-decision` checks `decision.json`, the memo and the three assessments together.
