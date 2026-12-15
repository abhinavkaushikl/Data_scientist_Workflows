# DataScientist_Agents

**New here? Read [start.md](start.md): install with one command, then run every agent with one more.**

A Claude Code plugin marketplace (`datascientist-agents`) for data science engagement work. Each plugin is one stage of a pipeline that takes a client's vague problem statement and turns it into a client-approved brief, then a business-to-ML problem formulation, then a report people can read, then a read-only map of where the data lives, then an evidence-based investigation of the data itself, then a model chosen against the success metrics agreed at the start, and finally an interactive history of every modelling experiment, from the plan to the saved model.

| Stage | Plugin | What it does | Output |
|---|---|---|---|
| 1 | [problem-screening-agent](plugins/problem-screening-agent/README.md) | Interactive screening agent. It turns a client's vague problem statement into a clear, client-approved JSON brief. | `briefs/<date>-<name>.json` |
| 2 | [problem-formulation-agent](plugins/problem-formulation-agent/README.md) | Principal Data Scientist debate. It turns an approved brief into a business-to-ML problem formulation JSON. | `formulations/<date>-<name>.json` and `.debate.md` |
| 3 | [formulation-explainer-agent](plugins/formulation-explainer-agent/README.md) | Conversational explainer. It turns a formulation JSON into a self-contained, Apple-style HTML report in which two illustrated scientists talk the reader through it, and leaves the JSON unchanged. | `explanations/<date>-<name>.html` |
| 4 | [data-connector-agent](plugins/data-connector-agent/README.md) | Interactive data connector. It asks the client where each data requirement lives (local files, any SQL database or warehouse, cloud storage, REST APIs), connects read-only behind a guard hook, catalogs what exists and maps it to every requirement. | `connections/<date>-<name>.json` |
| 5 | [eda-investigation-agent](plugins/eda-investigation-agent/README.md) | Principal Data Scientist EDA. Three scientists investigate the data read-only through the connection map: quality, missingness, outliers, distributions, relationships, the target, time series, leakage and segments. It recommends treatments without applying them, trains no models, and every number is traced to a computed result. | `eda/<date>-<name>.html` (a report with charts and discussions) and `eda/<date>-<name>.json` |
| 6 | ML Solution Agent (not built yet) | Runs the baseline and experiments, recording every run and its validation scores in an experiment registry. For the grocery example, [test/fixtures/grocery/scripts/run_grocery_experiments.py](test/fixtures/grocery/scripts/run_grocery_experiments.py) stands in: it runs real scikit-learn experiments on the grocery database, and its `--finalize` acts on stage 7's decision. | `modelling & experimentation/01_plan` to `03_experiments` |
| 7 | [decisive-agent](plugins/decisive-agent/README.md) | Decisive Agent. It chooses the model the way a Principal Data Scientist would, as a lead with four subagents. A criteria analyst fixes the selection metric, gates, meaningful difference and tie-break from the agreed success metrics before any result is read. A script computes the evidence with paired bootstrap intervals. Performance, robustness and operations analysts assess it in parallel, and the lead decides. Its memo opens with the agreed success metrics: "on them, we select this run, because...". | `modelling & experimentation/05_selection/decision/` (`decision.md`, `decision.json`, criteria, evidence, assessments) |
| 8 | [experimentation-dag-agent](plugins/experimentation-dag-agent/README.md) | Experimentation DAG. It turns the experiment registry into an interactive, standalone HTML graph of the whole modelling journey: the plan, the baseline, one branch per algorithm, every run (failed ones too) and why it led to the next, the comparison, the rejected models and the final model with its artifacts. Its "Winning path" view opens with the decision in brief: the agreed success metrics, the metric that decided, the decisive agent's statement and how many runs each selection step kept. A builder checks the DAG data rules, and every value traces to the registry. | `modelling & experimentation/06_reports/experimentation_dag.html`, `.json` and `model_comparison.md` |

**One command runs it all.** [pipeline-orchestrator](plugins/pipeline-orchestrator/README.md) runs the stages for you: `/pipeline-orchestrator:solve <problem statement>` in Claude Code (or `ds-pipeline "<problem statement>"` in a terminal) starts each agent in order, hands each stage's output to the next, and brings you every agent's questions. You never start an agent yourself. It pauses and resumes, and it stops at stage 6 until modelling results exist.

**[flow.md](flow.md)** shows the whole system in diagrams: architecture, each agent's inputs and outputs, the orchestration waves and gates, the human feedback checkpoints, and the artifact handoffs.

## Human feedback checkpoints

Every agent works with you, not just for you. Each one stops twice, whatever stage it is:

1. **Checkpoint 1, before it starts.** It says in a few lines what it understood from its inputs, then asks one question tailored to its stage. The EDA agent, for example, asks which variables, relationships, tests, segments or periods you want examined. It does nothing substantive until you answer. "No additional input, proceed." is an answer.
2. **Checkpoint 2, before it finalizes.** It summarizes what it investigated, found and decided, what it recommends and what is unresolved. Then it asks: "Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?" It saves and hands off only when you approve or say there's nothing to add. Silence is not approval.

What you say is kept word for word in a `human_feedback` record saved with the stage's output. The record classifies each point (business fact, preference, requirement, hypothesis, technical approach or correction) and says how it was used. Anything the stage couldn't use is kept in `pending_items` or `unresolved_conflicts` for a later stage, never dropped. The next agent reads the record and lists the requirements it honoured. If what you ask conflicts with the inputs or with sound science, the agent says so and proposes an alternative. For example, asking the decisive agent after the results to pick a run that fails a limit you set earlier gets an explanation, not a quiet switch.

Each checkpoint message starts with a marked line, `**Checkpoint 1 of 2 · before I start**` or `**Checkpoint 2 of 2 · before I finalize**`, and ends the agent's turn. In an interactive session, just reply. Headless, resume the session with your answer: `claude -p --resume <session-id> "<your reply>"`. [flow.md](flow.md#31-human-feedback-checkpoints) has the state machine and what each stage asks.

Stage 6, the ML Solution Agent, isn't built yet; it will read the EDA findings JSON and write the experiment registry that stages 7 and 8 read. [test/fixtures/grocery/](test/fixtures/grocery/) holds a worked example, kept out of the repo root so your own runs start clean. Its `briefs/`, `formulations/`, `explanations/`, `eda/`, `results/` and `modelling & experimentation/` are the inputs every stage's test starts from. The example is a grocery delivery business whose customers say deliveries feel slower. Open [the EDA report](test/fixtures/grocery/eda/2026-12-11-grocery-delivery-delays.html) to see what the data says, [the decision memo](<test/fixtures/grocery/modelling & experimentation/05_selection/decision/decision.md>) to see which model was chosen and why, against the agreed success metrics, and [the experimentation DAG](<test/fixtures/grocery/modelling & experimentation/06_reports/experimentation_dag.html#mode=winner>) to see the whole modelling journey and the winning path.

One more plugin is a utility, not a stage. [results-tracker](plugins/results-tracker/README.md) keeps the **results repository**, `results/`. After every agent turn it records each new or changed result there with its version, what changed and what it was built from, so the modelling stage can find everything later. See [Results repository](#results-repository).

## Grocery example data

`test/fixtures/grocery/data/grocery_delivery.db` is a dummy SQLite database for the same business, for testing the data connector and later stages. It has 14 tables, one for each data requirement in the formulation: orders and timestamped order events, cancellations, drivers, shifts, dispatch assignments, complaints, a log of business changes, weather, holidays, and sensitive driver GPS for the last 14 days. It covers 60k orders from September 2025 to December 2026, and everything in it is invented. It is gitignored, so build it first; it takes about 4 seconds and is the same every time:

```bash
python3 test/fixtures/grocery/scripts/build_grocery_db.py
export GROCERY_DB_URL="sqlite:///$PWD/test/fixtures/grocery/data/grocery_delivery.db"   # optional: reach it like any other database
claude --agent data-connector-agent:data-connector "Connect the data for the newest formulation"   # then tell it: test/fixtures/grocery/data/grocery_delivery.db, or the variable GROCERY_DB_URL
```

The data connector reaches any SQL database or warehouse the same way, through one SQLAlchemy URL in an environment variable. That covers PostgreSQL, MySQL, SQL Server, Oracle, RDS and Aurora, Redshift, Athena, Snowflake, BigQuery, Databricks and DuckDB. It can do this with MCP, through its bundled `db-catalog` server, or without MCP, through `scripts/probe_sql.py`. Both give identical results. See the [plugin README](plugins/data-connector-agent/README.md#databases-with-or-without-mcp).

## Quick start

Install everything with one command: all 9 plugins, with their agents, skills, guard hooks and the connector's `db-catalog` MCP server. You need Claude Code and Python 3 with numpy.

```bash
curl -fsSL https://raw.githubusercontent.com/abhinavkaushikl/Data_scientist_Workflows/main/install.sh | bash
```

- **From a clone**, run `./install.sh`. It installs that checkout, so edits to the plugins load in place at the next session.
- **For one project only**, add `--scope project` (through curl: `| bash -s -- --scope project`). This writes the marketplace and all 9 plugins into that folder's `.claude/settings.json`. Commit that file, and anyone who opens the folder in Claude Code and trusts it is offered the same plugins.
- **Re-running is safe.** It refreshes the marketplace, updates the installed plugins, re-enables disabled ones and installs any plugin added since. It reads the plugin list from the marketplace, so the script never needs editing when a plugin is added.
- **Python packages.** It checks them but installs none: numpy is required (EDA and decisive), and SQLAlchemy is optional (the connector, for databases other than SQLite).
- **To uninstall**, run `claude plugin uninstall <plugin>@datascientist-agents` for each plugin, then `claude plugin marketplace remove datascientist-agents`.

To install by hand instead, run `claude plugin marketplace add abhinavkaushikl/Data_scientist_Workflows`, then `claude plugin install <plugin>@datascientist-agents` for each plugin in the table above.

Then open Claude Code in your project folder and type one command with your problem:

```
/pipeline-orchestrator:solve Our delivery times got worse since October
```

Every agent then runs in turn on its own. When one asks you something, the question appears in the chat; you type your reply, and it goes back to that agent word for word. Say "pause" to stop; `/pipeline-orchestrator:solve` with no problem carries on.

The installer also adds the same thing as a terminal command, `ds-pipeline`, for use outside Claude Code:

```bash
ds-pipeline "Our delivery times got worse since October"   # runs every stage in turn; you answer the agents' questions
ds-pipeline            # after /quit or Ctrl-C: carries on where it stopped
ds-pipeline --status   # where the run is, what each stage saved, what it cost
```

**Running one stage at a time.** Start the agents yourself, in order, from the same folder. Every agent stops twice for your input (see [Human feedback checkpoints](#human-feedback-checkpoints)), so answer it in the session:

```bash
claude --agent problem-screening-agent:problem-screener "Our data is degrading."   # a conversation; saves briefs/<date>-<name>.json
claude --agent problem-formulation-agent:formulation-debate "Formulate from the newest brief"   # asks you twice, then saves formulations/
claude --agent formulation-explainer-agent:formulation-explainer "Explain the newest formulation"   # asks you twice, then saves explanations/
claude --agent data-connector-agent:data-connector "Connect the data for the newest formulation"   # a conversation; read-only
claude --agent eda-investigation-agent:eda-investigator "Investigate the data for the newest formulation"   # read-only; saves eda/<date>-<name>.html and .json
python3 test/fixtures/grocery/scripts/run_grocery_experiments.py   # stand-in for stage 6: real experiments, writes "modelling & experimentation/"
claude --agent decisive-agent:decisive "Decide which model to select"   # lead + 4 subagents; saves 05_selection/decision/
python3 test/fixtures/grocery/scripts/run_grocery_experiments.py --finalize   # refits the decided run, scores the test set once, writes 05_selection/
claude --agent experimentation-dag-agent:experimentation-dag "Build the experimentation DAG"   # saves 06_reports/
```

Inside an existing session you can use the skills instead: `/problem-screening-agent:screen`, `/problem-formulation-agent:formulate`, `/formulation-explainer-agent:explain`, `/data-connector-agent:connect`, `/eda-investigation-agent:investigate`, `/decisive-agent:decide` and `/experimentation-dag-agent:dag`. Each plugin's README has the details.

## Results repository

Each stage saves its result in its own folder, and a re-run can replace an earlier file. With `results-tracker` installed, every result is also recorded in `results/<problem>/` when an agent's turn ends. Each result is grouped under its problem name (the file name without its date), and nothing is ever overwritten:

- `versions/<result>/v<N>/` holds a read-only copy of every version of every result.
- `manifest.json` records, for each version, its hash, when it was written and recorded, what changed (JSON keys or lines), and what it was built from. Its `current` block is what the modelling stage reads.
- `README.md` shows the current version of each stage and a summary for modelling, copied word for word: the problem, the ML problems and targets, the data sources, the data-quality issues and recommended treatments, the key findings, the leakage risks and the hand-off.
- `CHANGELOG.md` lists every update, newest first.

The grocery example is already recorded: open [results/grocery-delivery-delays](test/fixtures/grocery/results/grocery-delivery-delays/README.md). To record by hand, run `/results-tracker:track` or `python3 plugins/results-tracker/scripts/track.py`.

## Tokenomics

[usage.md](usage.md) records how many tokens each agent uses per run and what that costs, measured from Claude Code's own session transcripts. As of 2026-12-14, at API list prices on Opus 5.5, averaged over completed runs:

| Stage | Agent | Completed runs | Output tokens per run | Cost per run |
|---|---|--:|--:|--:|
| 1 | problem-screener | 4 | 11.6k | $0.39 |
| 2 | formulation-debate | 1 | 68.7k | $2.00 |
| 3 | formulation-explainer | 1 | 85.6k | $2.98 |
| 4 | data-connector | 2 | 57.2k | $2.68 |
| 5 | eda-investigator | 1 | 234.4k | $9.62 |
| 7 | decisive (lead + 4 subagents) | 2 | 107.9k | $4.84 |
| 8 | experimentation-dag | 4 | 10.0k | $0.69 |

One problem through all seven built stages costs about **$23.20**. Stage 6, the ML Solution Agent, isn't built yet, and its stand-in script makes no model calls. These figures rest on only a few runs, so treat them as rough. Output tokens and cache writes make up nearly all of the cost. The screener stays cheap even over about 20 turns, because each turn reuses the cached conversation and its replies are short. The formulation and explainer agents each write one long document. The data connector costs more per turn than the screener because each turn also carries probe results, so cache reads are 17% of its cost. The EDA investigator is the most expensive stage: about 50 calls over 30 minutes, writing 15 analysis scripts and a long report, with a context that grows to about 9M input tokens in all. The experimentation DAG agent is the cheapest autonomous stage, because a script builds the page and the agent writes only a short summary. Its first run cost $1.22, paging through a 224 KB DAG JSON. With the builder's `--digest`, which gives it the same values without chart data in one or two outputs, later runs cost $0.46 to $0.60 in 6 to 8 calls. The decisive agent is a lead with four subagents, and its row adds them up. Per run, the lead costs $1.43 on average and each analyst $0.80 to $0.94. Each analyst starts with a fresh context and reads the criteria and the evidence for itself. That is the price of keeping their judgements independent, and of keeping the criteria analyst blind to results. Its two runs cost $5.21 and $4.47. The second was cheaper because the agents no longer read the evidence script's source or tried chained shell commands.

## Repository layout

```
.claude-plugin/marketplace.json   the marketplace: lists every plugin
install.sh                        installs every plugin in one command (curl ... | bash, or ./install.sh from a clone)
plugins/<plugin>/                 agent prompt, skill, README, templates or hooks, test harness
test/fixtures/grocery/            the worked grocery example, the input to every stage's test:
  briefs/ formulations/ explanations/ eda/   its outputs, one folder per stage
  modelling & experimentation/    its experiment registry (01_plan to 03_experiments), decision and selected model (05_selection, 04_models) and DAG (06_reports)
  results/                        its results repository: every version of every result (results-tracker)
  data/grocery_delivery.db        dummy grocery database (gitignored; built by the script below)
  scripts/build_grocery_db.py     builds it; its docstring is the answer key, so keep it from agents under test
  scripts/run_grocery_experiments.py  stand-in for stage 6: runs real ML1 experiments and writes the registry; --finalize acts on the decision
test/                             shared test helpers for the two human feedback checkpoints: hitl_lib.sh, hitl_check.py, hitl-lint.py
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
- **`hooks/`, commands Claude Code runs on events.** The data connector, the EDA investigator, the decisive agent and the experimentation DAG use them as guards. The results tracker uses one to record results when a turn ends.

| Plugin | Agent | Skill | Other folders |
|---|---|---|---|
| problem-screening-agent | `problem-screener`: asks the client labelled questions until they approve a brief. Its only tool is Write. | `/problem-screening-agent:screen "<problem>"` keeps acting as the agent across turns until the brief is approved. | None. The agent file defines the brief's format. |
| problem-formulation-agent | `formulation-debate`: two Principal Data Scientists debate a brief into a formulation JSON and a `.debate.md` file. Its tools are Read, Glob and Write. | `/problem-formulation-agent:formulate [brief]` uses the newest file in `briefs/` by default. | None. The agent file defines the JSON's shape. |
| formulation-explainer-agent | `formulation-explainer`: writes only the report's content (scenes, metrics, glossary) as JSON. It changes no decision. | `/formulation-explainer-agent:explain [formulation]` uses the newest file in `formulations/` by default. | `templates/report-template.html` is the fixed page that builds the report from that JSON, so every report has the same layout. `templates/content-schema.md` sets the rules for the JSON: its keys, its inline markup, and never writing `</`. |
| data-connector-agent | `data-connector`: asks the client where each data requirement lives, connects read-only and records metadata only. | `/data-connector-agent:connect [formulation]` also turns on the guard hook for the whole session. | `hooks/` holds the read-only guard. `scripts/` holds scripts that inspect files, SQL databases and APIs. `reference/connectors.md` explains how to reach each kind of source. `mcp/` holds the `db-catalog` server. |
| eda-investigation-agent | `eda-investigator`: writes analysis scripts on its statistics library, then the report content and the findings JSON; a builder turns them into the report. Its tools are Read, Glob, Grep, Write and Bash. | `/eda-investigation-agent:investigate [formulation] [connection map]` also turns on the guard hook. | `scripts/` holds `edalib.py` (read-only statistics) and `build_report.py`. `templates/` holds the report template and content schema. `reference/edalib.md` documents the library. `hooks/` holds the read-only guard. |
| decisive-agent | `decisive`: the lead. It starts `criteria-analyst` (fixes the criteria blind), runs the evidence script, starts `performance-analyst`, `robustness-analyst` and `operations-analyst` in parallel, then decides and writes the memo. Five agent files; the lead's tools are Read, Glob, Write, Bash and Agent. | `/decisive-agent:decide [root]` uses `modelling & experimentation` by default and turns on the guard hook. | `scripts/evidence.py` reproduces every recorded metric, computes the bootstrap evidence and checks the criteria and the decision. `reference/decision-contract.md` defines every file. `hooks/` holds a per-agent allowlist guard that also enforces the order. |
| experimentation-dag-agent | `experimentation-dag`: runs the builder on the experiment registry, then writes a short model comparison and audits its numbers. Its tools are Read, Glob, Write and Bash. | `/experimentation-dag-agent:dag [root]` uses `modelling & experimentation` by default and turns on the guard hook. | `scripts/build_dag.py` builds and checks the DAG JSON and renders `templates/dag-template.html`, the fixed interactive page. `reference/registry-contract.md` defines the registry. `hooks/` holds the allowlist guard. |
| pipeline-orchestrator | None. It is a script that runs the other agents, one headless session per stage, and relays their questions to you. | `/pipeline-orchestrator:solve <problem>`: runs the script in chat mode and relays each question and your reply. Or `ds-pipeline` in a terminal. | `scripts/orchestrate.py` (standard library only). `test/` has a fake CLI for the unit tests and a real end-to-end run. |
| results-tracker | None. It is a script, not an agent, and uses no tokens. | `/results-tracker:track [problem]` records results now and reports what is current. | `scripts/track.py` does the recording. `hooks/` runs it when a turn or a subagent finishes. |

## Development

- **Testing.** Each plugin has a harness in `plugins/<plugin>/test/` that runs the agent headless and checks its output. See each plugin's README. The harnesses set `RESULTS_TRACKER=off`, so an installed results tracker doesn't write into their run folders. The tracker's own test is `python3 plugins/results-tracker/test/track-test.py`.
- **Testing the orchestrator.** `python3 plugins/pipeline-orchestrator/test/orchestrator-test.py` drives it against a fake `claude` that plays every agent and fails on cue, at no cost. `plugins/pipeline-orchestrator/test/e2e-test.sh` runs the real formulation and explainer agents through it.
- **Testing the checkpoints.** The harnesses play the user. The screener and connector tests have a simulated client, and the other five use `test/hitl_lib.sh`, which resumes the agent's session with a fixed reply at each checkpoint. `test/hitl_check.py` then checks every run the same way. Did the agent stop at checkpoint 1 before writing anything? Did it stop at checkpoint 2, with the agreed question, before any deliverable existed? And is the reply kept word for word in a complete record? `python3 test/hitl-lint.py` checks that every agent prompt and skill carries the module.
- **Token usage.** Each test run records its own tokens. To refresh `usage.md` by hand, for example after using an agent for real, run:

  ```bash
  python3 tokenomics/token_usage.py
  ```

- **Keeping docs current.** [CLAUDE.md](CLAUDE.md) asks Claude Code to update this README, the CLAUDE.md development log and `usage.md` on every change.
