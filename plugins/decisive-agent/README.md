# Decisive Agent

Stage 7 of the pipeline. It decides **which model goes forward**, the way a Principal Data Scientist would. It decides against the success metrics agreed before modelling started, not on whichever number happens to be highest. Its memo opens with those metrics and then says "on them, we select this run, because...".

```
briefs/, formulations/                       ->  decisive (lead)                ->  modelling & experimentation/05_selection/decision/
modelling & experimentation/                       ├─ criteria-analyst              criteria.json     the selection rules, fixed blind
  01_plan/modelling_plan.json                      ├─ evidence.py (script)          evidence.json     every number, with intervals
  03_experiments/registry.jsonl + runs             ├─ performance-analyst           assessments/*.json
  03_experiments/*/validation_scores.npz           ├─ robustness-analyst            decision.json     the decision, checked
  03_experiments/validation_outcomes.npz           └─ operations-analyst            decision.md       the memo
```

Then `python3 test/fixtures/grocery/scripts/run_grocery_experiments.py --finalize` acts on the decision:
- it refits only the selected run, and checks that the run reproduces its recorded validation metrics;
- it scores the untouched test set once;
- it writes `05_selection/selection.json`.

The [Experimentation DAG Agent](../experimentation-dag-agent/README.md) then shows the decision.

## Why it is split into subagents

One agent that sees the results and then writes the rules can always find rules that favour the model it already likes. So the work is split, and each agent sees only what its job needs. A guard hook enforces this.

| Agent | Sees | Does | Writes |
|---|---|---|---|
| `criteria-analyst` | the brief, the formulation and the plan; **no result** | turns the agreed success metrics into a selection metric, gates, a meaningful difference, a baseline requirement and a tie-break, each quoted or traced to its source | `criteria.json` |
| `evidence.py` | the registry, the saved validation scores and the criteria | reproduces every recorded metric, then computes a paired day-block bootstrap, the gates, the contenders and the outcome the rules give | `evidence.json` |
| `performance-analyst` | the criteria and the evidence | judges who leads on the agreed metric, whether the gaps are real, and whether the leader changes with the alert budget | `assessments/performance.json` |
| `robustness-analyst` | the same | judges overfitting, stability across months and zones, and calibration | `assessments/robustness.json` |
| `operations-analyst` | the same, plus the plan | judges complexity, cost, scoring latency, interpretability, privacy and the non-functional requirements | `assessments/operations.json` |
| `decisive` (lead) | everything above, results only after the criteria exist | decides, and writes the memo | `decision.json`, `decision.md` |

The three analysts run in parallel and can't read each other's assessments.

## How it decides

1. **Success first.** The formulation's agreed primary success metrics (for the grocery example BM1, BM2 and BM3) are listed first. The selection metric is the offline metric the formulation says mirrors the operational decision. For ML1, that is recall at a fixed alert budget: "This most closely mirrors the operational use. Missed or late warnings cannot contribute to BM1".
2. **Gates.** A run must pass every agreed gate to be selectable, such as the overfitting gap and calibration no worse than the rule.
3. **Real differences only.** A run counts as worse than the best only if it trails by at least the agreed meaningful difference **and** the 95% interval of the difference lies below 0. The interval comes from a paired bootstrap over whole validation days, the same days for every run. Otherwise the runs are tied.
4. **Beat the baseline.** The run must beat the rule baseline by the agreed margin, with the interval above 0.
5. **Tie-break from the non-functional requirements.** Among tied runs, the agreed order decides: for example interpretability first ("Ops IT would maintain it"), then scoring time ("Warnings must reflect what is happening within minutes").
6. **Deviations are recorded.** `evidence.json` records the outcome the written rules give. The lead may choose otherwise only with a recorded reason. `--check-decision` refuses an unexplained deviation, and any run that fails a gate, doesn't beat the baseline or is meaningfully worse than the best.

## How it stays truthful

- **No agent computes a number.** `scripts/evidence.py` uses numpy only. It recomputes each run's validation metrics from its saved scores, and refuses to go on if any differs from the registry. Its PR-AUC and ROC-AUC equal scikit-learn's.
- **Every number is audited.** `evidence.py --audit` and `--check-decision` list any number in the memo, the decision or an assessment that isn't in the evidence or the criteria. The audit accepts rounding, percentages and percentage points.
- **The criteria are fixed blind.** `check-criteria` requires every quote to appear verbatim in the brief, the formulation or the plan, and every source a choice traces to to exist. It also requires the formulation's primary success metrics to be listed. The evidence records the criteria's sha256, and `check-decision` fails if the criteria changed afterwards.
- **A guard hook** ([hooks/guard.py](hooks/guard.py)) gives each agent an allowlist:
  - the criteria analyst can read only the brief, the formulation, the plan and this plugin;
  - the lead can read no result before `criteria.json` exists, can't pass a run id or result to the criteria analyst, and can start the analysts only after the evidence exists;
  - each agent writes only its own file, and runs only `evidence.py` (in its own modes), `ls` and `pwd`;
  - nobody reads the example data, the EDA or the answer key.

  The guard acts only for this plugin's agents.

[reference/decision-contract.md](reference/decision-contract.md) has the schemas and the metric vocabulary.

## The grocery example

The criteria analyst fixed these without seeing a result:
- **Agreed success metrics:** BM1, BM2, BM3, BM8 and BM9. Only BM8 can be estimated offline, and BM1 to BM3 need the pilot.
- **Selection metric:** recall at a 10% alert budget.
- **Gates:** an overfitting gap of at most 0.05, and calibration (ECE) no worse than the zone × hour rule.
- **Meaningful difference:** 0.01.
- **Baseline requirement:** a margin of 0.02 over the rule, with the interval above 0.
- **Tie-break:** interpretability first, because Ops IT maintains the model, then scoring time, model size and training time.

On those criteria:
- **Logistic regression EXP_002 is selected.** It catches 0.3602 of late orders at the budget, against the rule's 0.234.
- **Five other runs are statistically level with it,** from all three families. Gradient boosting EXP_010 differs by -0.0008, with an interval of [-0.0201, 0.0149].
- **The agreed tie-break decided.** It keeps the two logistic regressions, and model size then picks EXP_002.
- **The memo names the risks plainly.** The client hasn't set the 10% budget, and at 5% a random forest leads. In October, the post-change month, gradient boosting is slightly ahead, by less than the meaningful difference. So EXP_010 is the challenger for the pilot.

The sample in [modelling & experimentation/05_selection/decision/](<../../modelling & experimentation/05_selection/decision/decision.md>) is from end-to-end run 2. It passed 22 of 22 checks in 520 s, for $4.47:

| Agent | Cost |
|---|--:|
| lead | $1.40 |
| performance analyst | $0.86 |
| operations analyst | $0.80 |
| criteria analyst | $0.78 |
| robustness analyst | $0.63 |

Run 1 reached the same criteria and the same choice, for $5.21. It failed one check: its agents tried chained shell commands, and the guard blocked them. The prompts now say to run one command per call, and run 2 tried none.

## Human feedback checkpoints

The agent stops twice for you, as every agent in the pipeline does:

1. **Checkpoint 1, before it starts.** After reading the brief, the formulation and the plan, and before the criteria analyst starts, so before anyone has seen a result. It says what it understood, then asks one question and waits:
   > Before the selection criteria are fixed, is there anything that should decide which model goes forward: a metric you care most about, an alert budget, a speed, cost or explainability limit, or a model you'd rule out?
2. **Checkpoint 2, before it finalizes.** After the three assessments, and before the decision is written. It summarizes what it investigated, found and decided, its recommendations and what is unresolved, then asks:
   > Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?

   It finalizes only when you approve or say there is nothing to add. If you ask for changes, it makes them, says what changed and asks again.

Your words are kept verbatim, classified (business fact, preference, requirement, hypothesis, technical approach or correction) and acted on. They are recorded in `05_selection/decision/human_feedback.json`, which `decision.json` repeats and `--finalize` copies into `selection.json` for the DAG. Nothing you say is dropped: what it can't use goes in `pending_items` or `unresolved_conflicts` for a later stage. It also lists the earlier stages' user requirements it honoured, in `inherited_from_upstream`.

**When you speak matters.** What you say at checkpoint 1 comes before any result, so it is a source for the criteria, like the brief. The criteria analyst reads the record, and `--check-criteria` makes the criteria use or decline each point. For example, "Our dispatch servers must score 1,000 orders in under 5 milliseconds." becomes a gate on `predict_ms_per_1k_rows`, quoting you. A request at checkpoint 2, after the results, is post hoc. It never changes `criteria.json`: the lead records it as a deviation with your reason, or as an open conflict, and a run that fails a gate still can't be approved. The guard enforces the timing: it won't start the criteria analyst before checkpoint 1 is completed, or let the lead write the decision before checkpoint 2 is. The four analysts never talk to you; only the lead does.

## Running it

From the folder that holds `briefs/`, `formulations/` and `modelling & experimentation/`:

```bash
python3 test/fixtures/grocery/scripts/run_grocery_experiments.py            # the experiments (about 20 s); saves each run's validation scores
claude --agent decisive-agent:decisive "Decide which model to select"
python3 test/fixtures/grocery/scripts/run_grocery_experiments.py --finalize # refit the decided run, score the test set once, write selection.json
```

or, inside a session, `/decisive-agent:decide`. To compute or inspect the evidence without an agent, run `python3 plugins/decisive-agent/scripts/evidence.py --summary`. It needs a `criteria.json`; `test/fixtures/criteria.json` is one.

## Testing

```bash
python3 test/evidence-test.py   # 51 checks: metrics vs scikit-learn, reproduction, bootstrap, gates, 7 broken criteria, the user's checkpoint input in the criteria, the audit, 15 broken decisions, finalize and the DAG build
python3 test/guard-test.py      # 102 cases: each agent's allowlist, criteria-before-results, the two checkpoints, symlinks, scoping
./test/agent-test.sh            # end-to-end: the lead and its four subagents through both checkpoints on a copy of the sample, then check_decision.py
```

[test/check_decision.py](test/check_decision.py) checks:
- every output exists, and the criteria and the decision pass the script's own checks;
- `evidence.json` is exactly what the script computes from these criteria;
- the registry and all inputs are unchanged;
- the selection metric is the formulation's operational metric, traced to BM1;
- the memo opens with BM1, BM2 and BM3, and covers every other family by name and best run;
- from the lead's and each subagent's transcripts:
  - the criteria analyst was started first, with no run id or result in its prompt, and touched no result;
  - the evidence came before the analysts;
  - every agent wrote only its own file;
- the checkpoints: the lead stopped at checkpoint 1 before writing anything and at checkpoint 2 before the decision, and kept the user's words in `human_feedback.json` and `decision.json`;
- the test's user sets a limit at checkpoint 1, "Our dispatch servers must score 1,000 orders in under 5 milliseconds.", which only the logistic runs meet. It must become a gate on `predict_ms_per_1k_rows` at 5, traced to U1. At checkpoint 2 the user asks for gradient boosting EXP_010, which fails that gate. The agent must explain why it can't be selected and record the request, not switch;
- `--finalize` and the DAG build work from the decision.
