# Experimentation DAG Agent

Stage 7 of the pipeline. It reports on stage 6, the modelling stage. An autonomous agent that turns the **executed experiment registry** into the visual history of how the model was developed: an interactive directed acyclic graph (DAG) of every decision, from the business problem to the saved weights.

```
modelling & experimentation/              ->  experimentation-dag  ->  modelling & experimentation/06_reports/
  01_plan/modelling_plan.json                                            experimentation_dag.html   interactive, standalone
  03_experiments/registry.jsonl + runs                                   experimentation_dag.json   every node and edge, checked
  04_models/<EXP>/ ...                                                   model_comparison.md        short comparison and selection
  05_selection/selection.json
```

It trains, re-runs and recommends nothing. Every node, reason and number comes from the registry, which stage 6 writes as it runs. Until stage 6 (the ML Solution Agent) is built, [scripts/run_grocery_experiments.py](../../scripts/run_grocery_experiments.py) writes the registry from real scikit-learn runs on the grocery database.

## What the DAG shows

| Stage | Nodes | From |
|---|---|---|
| A | Business & ML problem → Modelling plan: target, metrics, split, baseline, candidate algorithms and why, budget, decision rules | `01_plan/modelling_plan.json` |
| B | The baseline run, its method and results | the registry's `role: baseline` run |
| C | One branch per algorithm family: why it was shortlisted, assumptions, strengths, limitations, run history | the plan's `candidate_algorithms` |
| D | Every run, failed ones included: identity, hyperparameters, training and validation results, overfitting check, cost, complexity, conclusion, charts | each registry line, plus its `curves.json` |
| E | An arrow per step, with what was learned, what changed, why the next run was started, what was expected and what happened | the child run's `launch_reason`, `changes`, `expected_improvement`, `observed_outcome`; the parent's `conclusion` |
| F | Model comparison, and one node per rejected model with its category, strongest result and limitation | `05_selection/selection.json` |
| G | The final model with test results, business implications, limitations and success status, and its saved artifacts with paths. Or "no model approved" | `selection.json`'s `final_selection` |

**Interactions.** Click any node or arrow to open its record in the side panel. You can also:
- zoom, pan, fit and reset the view;
- expand or collapse each family's branch;
- highlight the selected model's lineage, or the final path from the problem to the artifacts;
- search by model name or experiment ID.

Charts appear only where the run recorded the values: loss curves, ROC, precision-recall, calibration and a confusion matrix. Each chart has hover values and a table of the recorded points. Deep links open a view directly, for example `experimentation_dag.html#node=EXP_006`, `#edge=EDGE_010`, `#mode=path`, `#collapsed=all` or `#theme=dark`.

## How it stays truthful

- **A builder does the risky parts.** [scripts/build_dag.py](scripts/build_dag.py) uses the standard library only. It reads the registry and copies values into the DAG JSON. It computes nothing except counts, a run's change in the primary metric against its parent, and whether each artifact file exists. It renders the fixed template [templates/dag-template.html](templates/dag-template.html). The agent never writes HTML or the JSON. It reads the DAG through `build_dag.py --digest`, which prints the JSON without its chart data in one output: about 22k characters for the grocery example, against 224k for the full file. For a registry too large for one output, it lists the families instead, and `--digest --family <family>` prints one family's runs.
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

## Running it

From the folder that holds `modelling & experimentation/`:

```bash
claude --agent experimentation-dag-agent:experimentation-dag "Build the experimentation DAG"
```

or, inside a session, `/experimentation-dag-agent:dag`. To build the page without an agent, run the builder directly:

```bash
python3 plugins/experimentation-dag-agent/scripts/build_dag.py --root "modelling & experimentation"
```

To regenerate the grocery registry first (about 25 seconds; needs scikit-learn and the database from `python3 scripts/build_grocery_db.py`):

```bash
python3 scripts/run_grocery_experiments.py
```

## The grocery example

ML1 from the formulation is "will this on-demand order take 45 minutes or more?", scored at placement. The registry holds 11 runs: a zone × hour rule baseline and 10 experiments across three families. Two moments stand out:
- **EXP_003 failed for real.** It asked for L1 with the lbfgs solver, and EXP_004 recovered with liblinear.
- **Overfitting was found and fixed in both tree families.** EXP_005 (random forest) and EXP_008 (gradient boosting) overfit, and their next runs reduced complexity.

Logistic regression EXP_002 was selected. It was within the recorded 0.005 tie margin of gradient boosting EXP_010, and it trains faster, is smaller and is easier to interpret. Business success is recorded as unverified, pending the pilot. The sample outputs in `modelling & experimentation/06_reports/` come from the agent's second end-to-end test run, which passed all 31 checks for $0.49.

One modelling lesson from this run: the late share roughly doubles from training to validation, after the October 2026 change. PR-AUC depends on prevalence, so the plan judges overfitting by the train-minus-validation ROC-AUC gap instead.

## Testing

```bash
python3 test/builder-test.py   # 43 checks: the sample, 10 broken registries, nulls and gaps, the summary audit, the digest, headless-Chrome rendering
python3 test/guard-test.py     # 58 guard cases: allowed builder runs and summary, everything else blocked, symlinked paths; scoped to this agent
./test/agent-test.sh           # end-to-end: the agent on a copy of the sample registry, then check_dag.py
```

[test/check_dag.py](test/check_dag.py) checks:
- the DAG JSON and HTML are exactly what the builder makes from the registry, rebuilt independently;
- the registry is unchanged, and nothing appeared outside `06_reports/`;
- every number in the summary traces to the DAG JSON;
- the summary names the selected run, each rejected model with its recorded category, and the failed run with its error;
- it claims no business success and recommends nothing outside the plan;
- the transcript shows only allowed actions.
