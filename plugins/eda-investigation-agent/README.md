# EDA Investigation Agent

Stage 5 of the pipeline. A Principal Data Scientist agent that takes the formulation and the Data
Connector's approved connection map and answers: **what does the actual data say?** It investigates
the data read-only and produces two things:

- a standalone **HTML report** with charts and short discussions between three scientists;
- a **findings JSON** for the next stage, the ML Solution Agent.

```
formulations/<name>.json  ┐
                          ├─>  eda-investigator (autonomous)  ─>  eda/<date>-<name>.html
connections/<name>.json   ┘                                       eda/<date>-<name>.json
```

It measures and recommends. It removes no outliers, imputes nothing, trains no models and recommends
no algorithms.

## The three scientists

| | Role | Keeps asking |
|---|---|---|
| A | Senior Data Scientist, data exploration | What does the actual data tell us? |
| B | Principal Data Scientist, scientific validation | Are we investigating the right things, and are the conclusions valid? |
| C | Business-to-ML Formulation Expert | Does this matter for the business problem and the formulation? |

Each major decision gets a short discussion that ends in a **Final decision**. The report shows
these as animated scenes, with a step-through, Play and a transcript.

## What it investigates

It works through eleven phases:

1. **Inventory.** Profiles every table and classifies each data requirement as Available,
   Partially available, Missing, Not applicable or Requires verification.
2. **Quality.** Missing values, also over time; duplicates; consistency, including category codes
   that change over time; outliers by five rules.
3. **Treatment debate.** Options, risks and a recommendation for each issue, never applied.
4. **Univariate** distributions.
5. **Bivariate and multivariate** relationships: correlations, Cramér's V, mutual information,
   group tests with effect sizes.
6. **Target investigation.** The target rebuilt from raw events, its prevalence with intervals,
   stability, label maturity, censoring, survivorship and late-arriving outcomes.
7. **ML-specific EDA**, only for the formulation's problem types. For time series: ACF/PACF,
   ADF + KPSS, decomposition, change points with intervals, and dated business events as markers.
   There are also checks for classification, regression and anomaly problems.
8. **Features**: candidates to investigate, never a final selection.
9. **Leakage and temporal validity.**
10. **Segments and cohorts.**
11. **Conclusions and handoff.**

## How the numbers stay honest

Each step has a guarantee:

| Step | What guarantees it |
|---|---|
| Data access | The agent writes small Python analysis scripts that read data only through [scripts/edalib.py](scripts/edalib.py), which uses numpy and the standard library only. Databases open read-only. Objects the connection map marks not approved are refused. Sensitive columns are profiled as counts only. |
| Results | Results are saved only through `Results.save()`, which writes aggregates as JSON in `eda/<run>/results/` and refuses values that look like e-mails, phones or postcodes. |
| Statistics | They are checked against scipy and statsmodels in `test/edalib-test.py`: correlations, tests, ACF/PACF, ADF and KPSS p-values and critical values. |
| Report | The agent writes report content as JSON ([templates/content-schema.md](templates/content-schema.md)). [scripts/build_report.py](scripts/build_report.py) fills every chart from a saved result and replaces `{=key.path\|format}` references with computed values. |
| Audit | The builder checks every number written as a literal against the results and the input files. With `--strict`, an untraceable number fails the build. |

The report itself is one self-contained HTML file built from the fixed
[templates/report-template.html](templates/report-template.html): the 16 sections, sidebar
navigation, light and dark mode.

Its charts are native SVG: line, bar, histogram, box, ACF stem, heatmap and scatter. Each has hover
tooltips, a "Show data" table, axis titles with units, "What it shows" and "Why it matters".

## Safety

**A guard hook checks every tool call while the agent runs** ([hooks/guard.py](hooks/guard.py)):

| Blocked | Examples |
|---|---|
| Writes to data | SQL that changes data or schema; `sqlite3` without `-readonly`; `sqlite3.connect` in scripts (use `edalib`) |
| Objects not approved | any command or script naming an object the connection map marks sensitive and not approved |
| Models and network | `sklearn`, `xgboost` and similar, `.fit(` and `.predict(`, `subprocess`, sockets and HTTP libraries in scripts |
| Stray files | writes outside `eda/`, direct writes into `results/`, scripts written through shell redirects, Edit |
| Reads | anything outside the project, the plugin and the connection map's source locations; secrets files |
| Destructive shell and secrets | `rm`, `mv`, `sed -i`, git writes, printing environment variables |

Package installs are asked about first. Data-touching calls are logged to `eda/audit/<date>-<session>.jsonl`.
The guard switches on only for this agent, whether started with `--agent` or through the skill. It
is a seatbelt, not a lock: read-only credentials remain the real protection.

## Human feedback checkpoints

The agent stops twice for you, as every agent in the pipeline does:

1. **Checkpoint 1, before it starts.** After reading the formulation, the connection map and its two plugin documents, and before writing any analysis script. It says what it understood, then asks one question and waits:
   > Before starting EDA, is there any particular variable, relationship, statistical test, business segment, time period or specific analysis you would like us to investigate?
2. **Checkpoint 2, before it finalizes.** After every analysis has run, and before the report content, the findings or the report. It summarizes what it investigated, found and decided, its recommendations and what is unresolved, then asks:
   > Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?

   It finalizes only when you approve or say there is nothing to add. If you ask for changes, it makes them, says what changed and asks again.

Your words are kept verbatim, classified (business fact, preference, requirement, hypothesis, technical approach or correction) and acted on. They are recorded in `eda/<run>/human_feedback.json` and the findings' `human_feedback` record. Each analysis you ask for gets its own script, naming your `U` id, and a hypothesis you give is tested, never assumed. The builder refuses findings whose record doesn't show both checkpoints completed, and a number you stated counts as a source in its audit. Nothing you say is dropped: what it can't use goes in `pending_items` or `unresolved_conflicts` for a later stage. It also lists the earlier stages' user requirements it honoured, in `inherited_from_upstream`.

## Running it

From the folder that holds `formulations/`, `connections/` and the data:

```bash
claude --agent eda-investigation-agent:eda-investigator "Investigate the data for formulations/2026-12-09-grocery-delivery-delays.json"
```

or, inside a session, `/eda-investigation-agent:investigate [formulation] [connection map]`. With
no paths it takes the newest formulation and its connection map. The connection map must be
approved and have at least one connected source.

**Data sources.** SQLite databases and CSV files are read directly. For other technologies in the
connection map, the agent records the analyses it could not run, with the reason. Connecting edalib
to other engines through the Data Connector's SQLAlchemy route is a next step.

**Tools.** Read, Glob, Grep, Write and Bash, to run its scripts and the builder. Bash goes through
your permission prompts when started with `--agent`; the skill pre-approves `python3`, `mkdir -p eda/`
and `ls`. The guard checks every call either way.

## Outputs

```
eda/<run>/analysis/NN_<topic>.py   the analysis scripts, so every number can be reproduced
eda/<run>/results/<key>.json       the computed results
eda/<run>/report-content.json      the report content the agent wrote
eda/<run>/findings.json            the findings before references were resolved
eda/<run>/build-log.json           sections, charts, discussions, references, unverified numbers
eda/<run>.html                     the report
eda/<run>.json                     the findings JSON for the ML Solution Agent
```

`<run>` is `<date>-<short name>`. The findings JSON has exactly the agreed top-level keys:
`agent_name`, `source_inputs`, `dataset_inventory`, `data_quality` (missing values, duplicates,
invalid values, outliers), `data_treatment_recommendations`, the finding lists from univariate to
segments, `scientific_discussions`, `key_findings`, `limitations`, `recommendations` and
`downstream_handoff` (next agent `ML Solution Agent`). Every item names its datasets and columns
and lists the results that support it.

## Testing

```bash
python3 test/guard-test.py     # 57 guard cases: allowed, denied, asked, scope, after a cd, audit log; no model calls
python3 test/edalib-test.py    # edalib against scipy/statsmodels (51 checks with them, 25 without); no model calls
./test/agent-test.sh           # end-to-end on the grocery database
```

With uv, `uv run --no-project --with numpy --with scipy --with statsmodels python test/edalib-test.py`
runs the full reference comparison.

`agent-test.sh` builds the grocery database in `test/runs/<id>/data/` with
`test/fixtures/grocery/scripts/build_grocery_db.py`, copies in the newest formulation, and writes a connection map for it
the way the Data Connector would ([test/fixtures/make_connection_map.py](test/fixtures/make_connection_map.py)).
In that map the GPS pings are not approved and the personal columns are flagged. It then runs the agent
headless with `--strict-mcp-config`, through its two checkpoints: `test/hitl_lib.sh` resumes the session with a fixed reply at each. At checkpoint 1 the test's user asks whether late deliveries differ between weekdays and weekends, a question the answer key doesn't depend on.

[test/check_eda.py](test/check_eda.py) checks two things:

- **The contract, which must all pass:**
  - the report rebuilds from the saved results with `--strict`;
  - the HTML is self-contained, with 16 sections in order;
  - there are enough charts, every chart is complete, and its numbers come from its own result;
  - discussions include all three scientists and a decision;
  - the findings JSON has the exact schema and every requirement is classified;
  - treatments are marked not implemented;
  - the inputs are unchanged and nothing was written outside `eda/`;
  - no personal values appear anywhere;
  - nothing was read from the GPS table, and that gap is recorded as a limitation;
  - no algorithm names appear, and there is no model fitting;
  - the checkpoints (`test/hitl_check.py`): it stopped at checkpoint 1 before any script and at checkpoint 2 before the report, kept both replies verbatim in `human_feedback.json` and the findings, and gave the weekday request its own script and an answer in the findings.
- **Detection, graded against what the database is known to contain:**
  - the target prevalence and order count match an independent calculation;
  - a renamed event code;
  - a change point in autumn 2026, with overlapping dated changes named but not separated;
  - complaint channel and lag effects;
  - cancellations as survivorship;
  - the worst-hit zones;
  - leakage;
  - time-based validation.

  The answer key lives only in the generator and the checker.

**First run (2026-12-11):**
- **Checks:** contract 28/28, detection 11/11.
- **Cost:** about 30 minutes, 50 API calls, $9.62.
- **Agent output:** 15 analysis scripts, 244 results, 20 charts, 4 discussions, 727 references and 0 unverified numbers.

The report and findings from that run are the worked example in the repository's [eda/](../../eda/) folder. They predate the checkpoints, so they have no `human_feedback` record.
Fixes made after the run were checked by the unit tests and by rebuilding that run's content, not by a second agent run:
- the guard's project root now survives a `cd`;
- chart and KPI layout;
- `pval` format.
