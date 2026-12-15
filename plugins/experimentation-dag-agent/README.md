# Experimentation DAG Agent

Stage 8 of the pipeline. It reports on stage 6, the modelling stage, and on stage 7, the Decisive Agent's choice of model. An autonomous agent that turns the **executed experiment registry** into the visual history of how the model was developed: an interactive directed acyclic graph (DAG) of every decision, from the business problem to the saved weights.

```
modelling & experimentation/              ->  experimentation-dag  ->  modelling & experimentation/06_reports/
  01_plan/modelling_plan.json                                            experimentation_dag.html   interactive, standalone
  03_experiments/registry.jsonl + runs                                   experimentation_dag.json   every node and edge, checked
  04_models/<EXP>/ ...                                                   model_comparison.md        short comparison and selection
  05_selection/selection.json
```

It trains, re-runs and recommends nothing. Every node, reason and number comes from the registry, which stage 6 writes as it runs. Until stage 6 (the ML Solution Agent) is built, [test/fixtures/grocery/scripts/run_grocery_experiments.py](../../test/fixtures/grocery/scripts/run_grocery_experiments.py) writes the registry from real scikit-learn runs on the grocery database.

## What the DAG shows

| Stage | Nodes | From |
|---|---|---|
| A | Business & ML problem → Modelling plan: target, metrics, split, baseline, candidate algorithms and why, budget, decision rules | `01_plan/modelling_plan.json` |
| B | The baseline run, its method and results | the registry's `role: baseline` run |
| C | One branch per algorithm family: why it was shortlisted, assumptions, strengths, limitations, run history | the plan's `candidate_algorithms` |
| D | Every run, failed ones included: identity, hyperparameters, training and validation results, overfitting check, cost, complexity, conclusion, charts | each registry line, plus its `curves.json` |
| E | An arrow per step, with what was learned, what changed, why the next run was started, what was expected and what happened | the child run's `launch_reason`, `changes`, `expected_improvement`, `observed_outcome`; the parent's `conclusion` |
| F | Model comparison, how the selection decided (eligibility, best score, tie margin, tie-break, baseline margin), and one node per rejected model with its category, strongest result and limitation | `05_selection/selection.json`, including `selection_process` |
| G | The final model with test results, business implications, limitations and success status, and its saved artifacts with paths. Or "no model approved" | `selection.json`'s `final_selection` |

**Interactions.** Click any node or arrow to open its record in the side panel. You can also:
- zoom, pan, fit and reset the view;
- expand or collapse each family's branch;
- highlight the selected model's lineage;
- show the **winning path**: the route the selected model took, numbered on the graph from the problem to the saved artifacts, with its contenders faded but visible (see below);
- search by model name or experiment ID.

Charts appear only where the run recorded the values: loss curves, ROC, precision-recall, calibration and a confusion matrix. Each chart has hover values and a table of the recorded points. Deep links open a view directly, for example `experimentation_dag.html#node=EXP_006`, `#edge=EDGE_010`, `#mode=winner`, `#collapsed=all` or `#theme=dark`.

**Winning path.** The button highlights the recorded route from the business problem, through the selected run, to its artifacts, with a number beside each node. Runs tied with the winner, each family's best run and the rejected models stay visible but faded. The side panel shows:
- **the decision in brief**, first: a chain from the agreed success metrics to the selection metric, the tie-break and the selected run; the Decisive Agent's selection statement word for word ("These are the success metrics we agreed before any result was read… on recall at a 10% alert budget… we select EXP_002"); and a funnel of how many runs each selection step kept, 9 → 7 → 6 → 6 → 2 → 2 → 1 for the grocery example;
- the route step by step, with what changed at each step;
- **what success means**, when the Decisive Agent made the choice: the agreed success metrics (BM1, BM2, BM3, BM8, BM9, each with why it can or can't be measured offline behind a disclosure), the selection metric that stands in for them offline and why, the gates, what counts as a real difference, what beating the baseline requires and the tie-break, all fixed before any result was read;
- the final race on that selection metric, with each run's 95% interval, the meaningful difference shaded and "≈" on runs tied with the best;
- the selection's recorded decision steps: eligibility, the best score, the runs tied with it, the baseline requirement and the tie-break;
- why each other family didn't win.

Runs inside the tie margin carry a "≈ tied" badge everywhere on the graph. All of this comes from `selection_process` in `selection.json`, which `run_grocery_experiments.py --finalize` writes from the Decisive Agent's decision. Without it, the page shows only the recorded reason.

## How it stays truthful

- **A builder does the risky parts.** [scripts/build_dag.py](scripts/build_dag.py) uses the standard library only. It reads the registry and copies values into the DAG JSON. It computes nothing except counts, a run's change in the primary metric against its parent, whether each artifact file exists, and the winning path, which it traces along the recorded edges. It also checks the recorded selection steps against the runs: a candidate's value that differs from its run, or a check whose pass or fail contradicts its own value and limit, stops the build. It renders the fixed template [templates/dag-template.html](templates/dag-template.html). The agent never writes HTML or the JSON. It reads the DAG through `build_dag.py --digest`, which prints the JSON without its chart data, against 224k characters for the full file. If everything fits under 24k characters it comes in one output. Otherwise the digest leaves the runs out and lists batches, groups of families whose runs fit in one output, and `--digest --family <batch>` prints each batch. The grocery example now takes two calls: a 20k digest with the decisive agent's selection record, then one batch of all 11 runs.
- **The DAG data rules are hard checks**, and a failure writes nothing:
  - unique node and edge IDs;
  - every edge references existing nodes;
  - no cycles;
  - every node reachable from the business problem;
  - every recorded run is a node, failed runs included;
  - status, hyperparameters and metrics equal the recorded runs, and hyperparameters equal each run's `config.json`;
  - every parent-to-child step is an edge;
  - no NaN values;
  - families within the plan's maximum.
- **Missing values become null, and a gap the page lists**: a missing reason, expected improvement, outcome, curves or artifact file. The builder also flags a recorded reason that cites a number it can't find in the parent run's record, the plan's rules or the run's configuration.
- **The summary is audited.** `build_dag.py --audit` lists every number in `model_comparison.md` that doesn't appear in the DAG JSON, and the agent rewrites until there are none.
- **A guard hook** ([hooks/guard.py](hooks/guard.py)) allows only:
  - running the builder (build, `--digest`, `--audit`), `ls` and `pwd`;
  - writing `model_comparison.md`;
  - reading the experimentation folder and this plugin.

  It blocks everything else: editing the registry, writing the DAG files by hand, other scripts, pipes and redirects, and reading the example data, EDA results or answer key. It compares paths after resolving symlinks, so a file reached by two names gets one decision. It acts only for this agent.

[reference/registry-contract.md](reference/registry-contract.md) defines what the registry must contain.

## Human feedback checkpoints

The agent stops twice for you, as every agent in the pipeline does:

1. **Checkpoint 1, before it starts.** After finding the registry and reading the registry contract, and before running the builder. It says what it understood, then asks one question and waits:
   > Before I build the DAG, is there any experiment, comparison or decision you want the summary to focus on, or anything about how the runs were chosen that the registry doesn't show?
2. **Checkpoint 2, before it finalizes.** After the DAG is built, so you can open it, and before the summary is written. It summarizes what it investigated, found and decided, its recommendations and what is unresolved, then asks:
   > Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?

   It finalizes only when you approve or say there is nothing to add. If you ask for changes, it makes them, says what changed and asks again.

Your words are kept verbatim, classified (business fact, preference, requirement, hypothesis, technical approach or correction) and acted on. They are recorded in `06_reports/human_feedback.json`. The summary answers what you asked under "What you asked for", from recorded values only, and a number you stated counts as traced in the audit. The page's winning path shows what the user told the decisive agent, carried in `selection.json`. Nothing you say is dropped: what it can't use goes in `pending_items` or `unresolved_conflicts` for a later stage. It also lists the earlier stages' user requirements it honoured, in `inherited_from_upstream`.

## Running it

From the folder that holds `modelling & experimentation/`:

```bash
claude --agent experimentation-dag-agent:experimentation-dag "Build the experimentation DAG"
```

or, inside a session, `/experimentation-dag-agent:dag`. To build the page without an agent, run the builder directly:

```bash
python3 plugins/experimentation-dag-agent/scripts/build_dag.py --root "modelling & experimentation"
```

To regenerate the grocery registry first (about 25 seconds; needs scikit-learn and the database from `python3 test/fixtures/grocery/scripts/build_grocery_db.py`), then decide and finalize before building:

```bash
python3 test/fixtures/grocery/scripts/run_grocery_experiments.py
claude --agent decisive-agent:decisive "Decide which model to select"
python3 test/fixtures/grocery/scripts/run_grocery_experiments.py --finalize
```

## The grocery example

ML1 from the formulation is "will this on-demand order take 45 minutes or more?", scored at placement. The registry holds 11 runs: a zone × hour rule baseline and 10 experiments across three families. Two moments stand out:
- **EXP_003 failed for real.** It asked for L1 with the lbfgs solver, and EXP_004 recovered with liblinear.
- **Overfitting was found and fixed in both tree families.** EXP_005 (random forest) and EXP_008 (gradient boosting) overfit, and their next runs reduced complexity.

The [Decisive Agent](../decisive-agent/README.md) selected logistic regression EXP_002 against the success metrics agreed before any result was read:
- **The deciding metric** was recall at a 10% alert budget, the offline stand-in for BM1 and BM8.
- **The result:** EXP_002 caught 0.3602 of late orders, against the zone × hour rule's 0.234.
- **The tie-break decided.** Five other runs, from all three families, were statistically level with it, so the agreed tie-break chose it, putting interpretability first.

Business success is recorded as unverified, pending the pilot. The sample outputs in `modelling & experimentation/06_reports/` come from end-to-end test run 5, before the checkpoints. It passed all 32 checks in 83 s and 8 calls, for $0.60. One of those checks requires the summary's Final selection to open with the agreed success metrics and the metric that decided.

One modelling lesson from this run: the late share roughly doubles from training to validation, after the October 2026 change. PR-AUC depends on prevalence, so the plan judges overfitting by the train-minus-validation ROC-AUC gap instead.

## Testing

```bash
python3 test/builder-test.py   # 68 checks: the sample, 13 broken registries, nulls and gaps, the winning path, the selection record, the user's feedback record, the summary audit, the digest and its batches, headless-Chrome rendering
python3 test/guard-test.py     # 63 guard cases: allowed builder runs, summary and feedback record, everything else blocked, symlinked paths; scoped to this agent
./test/agent-test.sh           # end-to-end: the agent through both checkpoints on a copy of the sample registry, then check_dag.py
```

[test/check_dag.py](test/check_dag.py) checks:
- the DAG JSON and HTML are exactly what the builder makes from the registry, rebuilt independently;
- the registry is unchanged, and nothing appeared outside `06_reports/`;
- every number in the summary traces to the DAG JSON;
- the summary names the selected run, each rejected model with its recorded category, and the failed run with its error;
- it claims no business success and recommends nothing outside the plan;
- the transcript shows only allowed actions;
- the checkpoints: it stopped at checkpoint 1 before building and at checkpoint 2 before the summary, and kept both replies verbatim in `06_reports/human_feedback.json`. At checkpoint 1 the test's user asks which run would be the fallback if the selected model can't be deployed, and the summary must name one other than the selected run.

**Latest run (2026-12-14, with the checkpoints):** 46/46 checks in 198 s and 3 turns, for $1.18. The agent named EXP_004, the fallback the registry records, and listed what the registry lacks for it (no saved weights) in `pending_items`. The sample in `06_reports/` is still from run 5, before the checkpoints.
