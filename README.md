# DataScientist_Agents

A Claude Code plugin marketplace (`datascientist-agents`) for data science engagement work. Each plugin is one stage of a pipeline that takes a client's vague problem statement and turns it into a client-approved brief, then a business-to-ML problem formulation, then a report people can read, then a read-only map of where the data lives, then an evidence-based investigation of the data itself, and finally an interactive history of every modelling experiment, from the plan to the saved model.

| Stage | Plugin | What it does | Output |
|---|---|---|---|
| 1 | [problem-screening-agent](plugins/problem-screening-agent/README.md) | Interactive screening agent. It turns a client's vague problem statement into a clear, client-approved JSON brief. | `briefs/<date>-<name>.json` |
| 2 | [problem-formulation-agent](plugins/problem-formulation-agent/README.md) | Principal Data Scientist debate. It turns an approved brief into a business-to-ML problem formulation JSON. | `formulations/<date>-<name>.json` and `.debate.md` |
| 3 | [formulation-explainer-agent](plugins/formulation-explainer-agent/README.md) | Conversational explainer. It turns a formulation JSON into a self-contained, Apple-style HTML report in which two illustrated scientists talk the reader through it, and leaves the JSON unchanged. | `explanations/<date>-<name>.html` |
| 4 | [data-connector-agent](plugins/data-connector-agent/README.md) | Interactive data connector. It asks the client where each data requirement lives (local files, any SQL database or warehouse, cloud storage, REST APIs), connects read-only behind a guard hook, catalogs what exists and maps it to every requirement. | `connections/<date>-<name>.json` |
| 5 | [eda-investigation-agent](plugins/eda-investigation-agent/README.md) | Principal Data Scientist EDA. Three scientists investigate the data read-only through the connection map: quality, missingness, outliers, distributions, relationships, the target, time series, leakage and segments. It recommends treatments without applying them, trains no models, and every number is traced to a computed result. | `eda/<date>-<name>.html` (a report with charts and discussions) and `eda/<date>-<name>.json` |
| 6 | ML Solution Agent (not built yet) | Runs the baseline and experiments and selects a model, recording every run in an experiment registry. For the grocery example, [scripts/run_grocery_experiments.py](scripts/run_grocery_experiments.py) stands in: it runs real scikit-learn experiments on the grocery database. | `modelling & experimentation/01_plan` to `05_selection` |
| 7 | [experimentation-dag-agent](plugins/experimentation-dag-agent/README.md) | Experimentation DAG. It turns the experiment registry into an interactive, standalone HTML graph of the whole modelling journey: the plan, the baseline, one branch per algorithm, every run (failed ones too) and why it led to the next, the comparison, the rejected models and the final model with its artifacts. A builder checks the DAG data rules, and every value traces to the registry. | `modelling & experimentation/06_reports/experimentation_dag.html`, `.json` and `model_comparison.md` |

**[flow.md](flow.md)** shows the whole system in diagrams: architecture, each agent's inputs and outputs, the orchestration waves and gates, and the artifact handoffs.

Stage 6, the ML Solution Agent, isn't built yet; it will read the EDA findings JSON and write the experiment registry that stage 7 draws. `briefs/`, `formulations/`, `explanations/`, `eda/` and `modelling & experimentation/` hold a worked example: a grocery delivery business whose customers say deliveries feel slower. Open [the EDA report](eda/2026-12-11-grocery-delivery-delays.html) to see what the data says, and [the experimentation DAG](<modelling & experimentation/06_reports/experimentation_dag.html>) to see how a model for it was chosen.

One more plugin is a utility, not a stage. [results-tracker](plugins/results-tracker/README.md) keeps the **results repository**, `results/`. After every agent turn it records each new or changed result there with its version, what changed and what it was built from, so the modelling stage can find everything later. See [Results repository](#results-repository).

## Grocery example data

`data/grocery_delivery.db` is a dummy SQLite database for the same business, for testing the data connector and later stages. It has 14 tables, one for each data requirement in the formulation: orders and timestamped order events, cancellations, drivers, shifts, dispatch assignments, complaints, a log of business changes, weather, holidays, and sensitive driver GPS for the last 14 days. It covers 60k orders from September 2025 to December 2026, and everything in it is invented. It is gitignored, so build it first; it takes about 4 seconds and is the same every time:

```bash
python3 scripts/build_grocery_db.py
export GROCERY_DB_URL="sqlite:///$PWD/data/grocery_delivery.db"   # optional: reach it like any other database
claude --agent data-connector-agent:data-connector "Connect the data for the newest formulation"   # then tell it: data/grocery_delivery.db, or the variable GROCERY_DB_URL
```

The data connector reaches any SQL database or warehouse the same way, through one SQLAlchemy URL in an environment variable. That covers PostgreSQL, MySQL, SQL Server, Oracle, RDS and Aurora, Redshift, Athena, Snowflake, BigQuery, Databricks and DuckDB. It can do this with MCP, through its bundled `db-catalog` server, or without MCP, through `scripts/probe_sql.py`. Both give identical results. See the [plugin README](plugins/data-connector-agent/README.md#databases-with-or-without-mcp).

## Quick start

```bash
claude plugin marketplace add ./DataScientist_Agents   # or abhinavkaushikl/Data_scientist_Workflows
claude plugin install problem-screening-agent@datascientist-agents
claude plugin install problem-formulation-agent@datascientist-agents
claude plugin install formulation-explainer-agent@datascientist-agents
claude plugin install data-connector-agent@datascientist-agents
claude plugin install eda-investigation-agent@datascientist-agents
claude plugin install experimentation-dag-agent@datascientist-agents
claude plugin install results-tracker@datascientist-agents   # records every result in results/
```

Then run the stages in order from the same folder:

```bash
claude --agent problem-screening-agent:problem-screener "Our data is degrading."   # a conversation; saves briefs/<date>-<name>.json
claude --agent problem-formulation-agent:formulation-debate "Formulate from the newest brief"
claude --agent formulation-explainer-agent:formulation-explainer "Explain the newest formulation"
claude --agent data-connector-agent:data-connector "Connect the data for the newest formulation"   # a conversation; read-only
claude --agent eda-investigation-agent:eda-investigator "Investigate the data for the newest formulation"   # read-only; saves eda/<date>-<name>.html and .json
python3 scripts/run_grocery_experiments.py   # stand-in for stage 6: real experiments, writes "modelling & experimentation/"
claude --agent experimentation-dag-agent:experimentation-dag "Build the experimentation DAG"   # saves 06_reports/
```

Inside an existing session you can use the skills instead: `/problem-screening-agent:screen`, `/problem-formulation-agent:formulate`, `/formulation-explainer-agent:explain`, `/data-connector-agent:connect`, `/eda-investigation-agent:investigate` and `/experimentation-dag-agent:dag`. Each plugin's README has the details.

## Results repository

Each stage saves its result in its own folder, and a re-run can replace an earlier file. With `results-tracker` installed, every result is also recorded in `results/<problem>/` when an agent's turn ends. Each result is grouped under its problem name (the file name without its date), and nothing is ever overwritten:

- `versions/<result>/v<N>/` holds a read-only copy of every version of every result.
- `manifest.json` records, for each version, its hash, when it was written and recorded, what changed (JSON keys or lines), and what it was built from. Its `current` block is what the modelling stage reads.
- `README.md` shows the current version of each stage and a summary for modelling, copied word for word: the problem, the ML problems and targets, the data sources, the data-quality issues and recommended treatments, the key findings, the leakage risks and the hand-off.
- `CHANGELOG.md` lists every update, newest first.

The grocery example is already recorded: open [results/grocery-delivery-delays](results/grocery-delivery-delays/README.md). To record by hand, run `/results-tracker:track` or `python3 plugins/results-tracker/scripts/track.py`.

## Tokenomics

[usage.md](usage.md) records how many tokens each agent uses per run and what that costs, measured from Claude Code's own session transcripts. As of 2026-12-13, at API list prices on Opus 5.5, averaged over completed runs:

| Stage | Agent | Completed runs | Output tokens per run | Cost per run |
|---|---|--:|--:|--:|
| 1 | problem-screener | 4 | 11.6k | $0.39 |
| 2 | formulation-debate | 1 | 68.7k | $2.00 |
| 3 | formulation-explainer | 1 | 85.6k | $2.98 |
| 4 | data-connector | 2 | 57.2k | $2.68 |
| 5 | eda-investigator | 1 | 234.4k | $9.62 |
| 7 | experimentation-dag | 2 | 11.5k | $0.86 |

One problem through all six built stages costs about **$18.54**. Stage 6, the ML Solution Agent, isn't built yet, and its stand-in script makes no model calls. These figures rest on only a few runs, so treat them as rough. Output tokens and cache writes make up nearly all of the cost. The screener stays cheap even over about 20 turns, because each turn reuses the cached conversation and its replies are short. The formulation and explainer agents each write one long document. The data connector costs more per turn than the screener because each turn also carries probe results, so cache reads are 17% of its cost. The EDA investigator is the most expensive stage: about 50 calls over 30 minutes, writing 15 analysis scripts and a long report, with a context that grows to about 9M input tokens in all. The experimentation DAG agent is the cheapest autonomous stage, because a script builds the page and the agent writes only a short summary. Its first run cost $1.22, paging through a 224 KB DAG JSON. Its second cost $0.49 in 7 calls, after the builder's `--digest` gave it the same values without chart data in one output.

## Repository layout

```
.claude-plugin/marketplace.json   the marketplace: lists every plugin
plugins/<plugin>/                 agent prompt, skill, README, templates or hooks, test harness
briefs/ formulations/ explanations/ eda/   worked example outputs, one folder per stage
modelling & experimentation/      the worked example's experiment registry (01_plan to 05_selection) and its DAG (06_reports)
results/                          the results repository: every version of every result, by problem (results-tracker)
data/grocery_delivery.db          dummy grocery database (gitignored; built by the script below)
scripts/build_grocery_db.py       builds it; its docstring is the answer key, so keep it from agents under test
scripts/run_grocery_experiments.py  stand-in for stage 6: runs real ML1 experiments on it and writes the registry
tokenomics/token_usage.py         builds usage.md from Claude Code transcripts
tokenomics/ledger.json            every measured session, kept after transcripts expire
usage.md                          generated token and cost report
flow.md                           architecture and orchestration diagrams (Mermaid)
CLAUDE.md                         conventions, development log and known issues
```

## Plugin anatomy

Every plugin is built from the same parts:

- **`agents/<name>.md`, the agent.** It is the full prompt: who the agent is, its rules, its steps and its output format. The frontmatter at the top sets its tools and model. Run it with `claude --agent <plugin>:<name>`.
- **`skills/<name>/SKILL.md`, the slash command.** It is a short wrapper that tells Claude to read the agent file and act as that agent, passing in your argument. It holds no logic of its own, so the slash command and `--agent` always behave the same.
- **`templates/`, fixed files the agent fills in.** These are files to fill, not instructions. The explainer, the EDA investigator and the experimentation DAG have templates folders.
- **`hooks/`, commands Claude Code runs on events.** The data connector, the EDA investigator and the experimentation DAG use them as guards. The results tracker uses one to record results when a turn ends.

| Plugin | Agent | Skill | Other folders |
|---|---|---|---|
| problem-screening-agent | `problem-screener`: asks the client labelled questions until they approve a brief. Its only tool is Write. | `/problem-screening-agent:screen "<problem>"` keeps acting as the agent across turns until the brief is approved. | None. The agent file defines the brief's format. |
| problem-formulation-agent | `formulation-debate`: two Principal Data Scientists debate a brief into a formulation JSON and a `.debate.md` file. Its tools are Read, Glob and Write. | `/problem-formulation-agent:formulate [brief]` uses the newest file in `briefs/` by default. | None. The agent file defines the JSON's shape. |
| formulation-explainer-agent | `formulation-explainer`: writes only the report's content (scenes, metrics, glossary) as JSON. It changes no decision. | `/formulation-explainer-agent:explain [formulation]` uses the newest file in `formulations/` by default. | `templates/report-template.html` is the fixed page that builds the report from that JSON, so every report has the same layout. `templates/content-schema.md` sets the rules for the JSON: its keys, its inline markup, and never writing `</`. |
| data-connector-agent | `data-connector`: asks the client where each data requirement lives, connects read-only and records metadata only. | `/data-connector-agent:connect [formulation]` also turns on the guard hook for the whole session. | `hooks/` holds the read-only guard. `scripts/` holds scripts that inspect files, SQL databases and APIs. `reference/connectors.md` explains how to reach each kind of source. `mcp/` holds the `db-catalog` server. |
| eda-investigation-agent | `eda-investigator`: writes analysis scripts on its statistics library, then the report content and the findings JSON; a builder turns them into the report. Its tools are Read, Glob, Grep, Write and Bash. | `/eda-investigation-agent:investigate [formulation] [connection map]` also turns on the guard hook. | `scripts/` holds `edalib.py` (read-only statistics) and `build_report.py`. `templates/` holds the report template and content schema. `reference/edalib.md` documents the library. `hooks/` holds the read-only guard. |
| experimentation-dag-agent | `experimentation-dag`: runs the builder on the experiment registry, then writes a short model comparison and audits its numbers. Its tools are Read, Glob, Write and Bash. | `/experimentation-dag-agent:dag [root]` uses `modelling & experimentation` by default and turns on the guard hook. | `scripts/build_dag.py` builds and checks the DAG JSON and renders `templates/dag-template.html`, the fixed interactive page. `reference/registry-contract.md` defines the registry. `hooks/` holds the allowlist guard. |
| results-tracker | None. It is a script, not an agent, and uses no tokens. | `/results-tracker:track [problem]` records results now and reports what is current. | `scripts/track.py` does the recording. `hooks/` runs it when a turn or a subagent finishes. |

## Development

- **Testing.** Each plugin has a harness in `plugins/<plugin>/test/` that runs the agent headless and checks its output. See each plugin's README. The harnesses set `RESULTS_TRACKER=off`, so an installed results tracker doesn't write into their run folders. The tracker's own test is `python3 plugins/results-tracker/test/track-test.py`.
- **Token usage.** Each test run records its own tokens. To refresh `usage.md` by hand, for example after using an agent for real, run:

  ```bash
  python3 tokenomics/token_usage.py
  ```

- **Keeping docs current.** [CLAUDE.md](CLAUDE.md) asks Claude Code to update this README, the CLAUDE.md development log and `usage.md` on every change.
