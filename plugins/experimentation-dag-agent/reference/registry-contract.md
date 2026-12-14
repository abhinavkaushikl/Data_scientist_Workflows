# Experiment registry contract

The Experimentation DAG is drawn from these files and nothing else. Stage 6, the ML Solution Agent, writes them. Until it's built, `scripts/run_grocery_experiments.py` at the repo root writes them for the grocery example. All paths are relative to the experimentation root, by default `modelling & experimentation/`.

| File | Required | Written |
|---|---|---|
| `01_plan/modelling_plan.json` | yes | before any experiment runs |
| `03_experiments/registry.jsonl` | yes | one line appended as each run ends, failed runs included |
| `03_experiments/<EXP>/config.json` | for each run | at launch |
| `03_experiments/<EXP>/metrics.json`, `curves.json` | for completed runs | at the end of the run |
| `04_models/<EXP>/...` | for the selected run | after selection |
| `05_selection/selection.json`, `model_card.md` | no; without them the DAG says "selection not recorded" | after all runs |

## modelling_plan.json

| Key | Meaning |
|---|---|
| `project`, `ml_problem_id`, `source_formulation` | which problem this is |
| `business_problem`, `business_objective` | the business side, in words |
| `ml_problem_type`, `prediction_target`, `prediction_unit`, `scope_notes[]` | the ML framing |
| `primary_metric` | `{name, direction, why}`. `name` is a key of each run's `metrics` |
| `secondary_metrics[]`, `business_metrics[]` | metric names (business metrics as `{name, meaning}`) |
| `data_splitting` | `{strategy, train, validation, test}`, in words |
| `baseline` | `{experiment_id, name, approach, why, training_strategy, validation_methodology}` |
| `candidate_algorithms[]` | `{model_family, model_name, why_shortlisted, assumptions[], advantages[], limitations[], expected_to_improve[], interpretability}` |
| `max_model_families` | the cap on families. A run in a family not listed here, or more families than this, fails the build |
| `experiment_budget` | `{per_family, total}` |
| `decision_rules` | the thresholds the runs and the selection used, for example `overfitting_gap_threshold`, `improvement_threshold`, `tie_margin`, `selection` (in words) |

## registry.jsonl: one run per line

| Key | Meaning |
|---|---|
| `experiment_id` | unique. The baseline is one run with `role: "baseline"`; every other run has `role: "experiment"` |
| `model_family`, `model_name` | the family must be in the plan's `candidate_algorithms` (or `rule_baseline` for the baseline) |
| `status` | `completed` or `failed` |
| `parent_experiment_id` | the run this one was derived from, or `null` for a family's first run. It must name an earlier run in the same family |
| `launched_at`, `finished_at`, `duration_s` | when it ran |
| `dataset_version`, `split`, `feature_set` | what it was trained and validated on |
| `hyperparameters` | exactly what the model was given; must equal `config.json` |
| `changes[]` | `{parameter, from, to}` against the parent |
| `launch_reason` | why this run was started, written **before** it ran, from the parent's recorded results |
| `expected_improvement` | what the run was expected to improve, written before it ran |
| `training` | `{metrics{}, loss, iterations, duration_s}` or `null` |
| `validation` | `{metrics{}, loss, primary_metric{name, value}, primary_metric_by_period{}}` or `null` |
| `overfitting` | `{metric, train_minus_validation, threshold, flagged}` or `null` |
| `cost` | `{train_seconds, predict_ms_per_1k_rows, model_size_bytes}` or `null` |
| `complexity` | what the fitted model contains, for example `{trees, total_nodes}`, or `null` |
| `training_warnings[]` | warnings raised while fitting, or `null` |
| `error` | `{type, message}` for a failed run, else `null` |
| `observed_outcome` | the result in words, written **after** the run, from its own numbers |
| `conclusion` | `{worked[], did_not_work[], learned, next_step}` |
| `artifacts` | `{config, metrics, curves, model_weights, preprocessing}`: relative paths or `null` |

Missing values are `null`, never `0` or `""`.

## curves.json (optional, per completed run)

Charts appear only for the keys present:

| Key | Chart |
|---|---|
| `roc`: `[[fpr, tpr], ...]` | ROC curve |
| `pr`: `[[recall, precision], ...]` | precision-recall curve |
| `calibration`: `[[mean_predicted, observed_rate], ...]` | calibration curve |
| `confusion`: `{rule, tp, fp, fn, tn}` | confusion matrix at the stated rule |
| `learning_curve`: `[{iteration, train_loss, validation_loss}, ...]` with `learning_curve_metric` | training and validation loss |

## selection.json

| Key | Meaning |
|---|---|
| `decision_rules` | the rules applied |
| `comparison[]` | one row per family plus the baseline: `{model_family, model_name, best_experiment_id, experiments_run, failed_runs, best_validation{}, train_validation_gap, overfitting_flagged, primary_metric_spread_across_periods, train_seconds, predict_ms_per_1k_rows, model_size_bytes, complexity, interpretability}` |
| `decisions[]` | one per rejected family: `{model_family, decision: "rejected", category, best_experiment_id, strongest_result, limitation, reason}`. `category` is one of `inferior`, `unstable`, `overfitted`, `poorly_calibrated`, `not_better_than_baseline`, `computationally_expensive`, `failed` |
| `selection_process` | how the selection was made, written by the step that made it, so the page can show which path won and why: `{decided_by, decision_file, criteria, selection_metric, tie_margin, tie_break, baseline{experiment_id, validation_primary, brier, selection_value}, candidates[], steps[], rule_outcome, deviation, selected_experiment_id}`. With the Decisive Agent (stage 7), `criteria` is its `criteria.json` (the agreed success metrics, the selection metric, gates, meaningful difference, baseline requirement and tie-break, fixed before any result was read), `selection_metric` is the registry key of the metric that decided (for example `recall_at_10pct_budget`), and `tie_margin` is the agreed meaningful difference. Each candidate is a completed experiment: `{experiment_id, model_family, model_name, validation_primary, selection_value, selection_ci, diff_vs_best, diff_ci, train_seconds, checks[{rule, text, value, limit, direction: "at_most"\|"at_least", passed}], eligible, within_tie_margin, outcome}`; `within_tie_margin` means not meaningfully worse than the best. Each step is `{name, text, result[] (experiment IDs), passed?}`, in the order applied. Optional: without it the page shows only `selection_reason`, and a gap is recorded. The builder stops if a candidate's value (`validation_primary`, `train_seconds`, or `selection_value` against the run's `selection_metric`) differs from its run, a check's `passed` contradicts its own value and limit, or `selected_experiment_id` differs from `final_selection` |
| `final_selection` | `{status: "approved", experiment_id, model_family, model_name, hyperparameters, feature_set, validation_metrics, test_metrics, baseline_test_metrics, test_curves_path, selection_reason, business_implications, known_limitations[], business_success_criteria{status, detail}, artifacts{model_weights, preprocessing, model_config, model_card, training_history, experiment_logs[]}}`, or `{status: "no_model_approved", reason}` |
