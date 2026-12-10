# DataScientist_Agents

A Claude Code plugin marketplace (`datascientist-agents`) for data science engagement work. Each plugin is one stage of a pipeline that takes a client's vague problem statement and turns it into a client-approved brief, then a business-to-ML problem formulation, then a report people can read, then a read-only map of where the data lives.

| Stage | Plugin | What it does | Output |
|---|---|---|---|
| 1 | [problem-screening-agent](plugins/problem-screening-agent/README.md) | Interactive screening agent. It turns a client's vague problem statement into a clear, client-approved JSON brief. | `briefs/<date>-<name>.json` |
| 2 | [problem-formulation-agent](plugins/problem-formulation-agent/README.md) | Principal Data Scientist debate. It turns an approved brief into a business-to-ML problem formulation JSON. | `formulations/<date>-<name>.json` and `.debate.md` |
| 3 | [formulation-explainer-agent](plugins/formulation-explainer-agent/README.md) | Conversational explainer. It turns a formulation JSON into a self-contained, Apple-style HTML report in which two illustrated scientists talk the reader through it, and leaves the JSON unchanged. | `explanations/<date>-<name>.html` |
| 4 | [data-connector-agent](plugins/data-connector-agent/README.md) | Interactive data connector. It asks the client where each data requirement lives (local files, any SQL database or warehouse, cloud storage, REST APIs), connects read-only behind a guard hook, catalogs what exists and maps it to every requirement. | `connections/<date>-<name>.json` |

The next stage, a Data Investigation Agent, isn't built yet; it will read the connection map. `briefs/`, `formulations/` and `explanations/` hold a worked example: a grocery delivery business whose customers say deliveries feel slower.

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
```

Then run the stages in order from the same folder:

```bash
claude --agent problem-screening-agent:problem-screener "Our data is degrading."   # a conversation; saves briefs/<date>-<name>.json
claude --agent problem-formulation-agent:formulation-debate "Formulate from the newest brief"
claude --agent formulation-explainer-agent:formulation-explainer "Explain the newest formulation"
claude --agent data-connector-agent:data-connector "Connect the data for the newest formulation"   # a conversation; read-only
```

Inside an existing session you can use the skills instead: `/problem-screening-agent:screen`, `/problem-formulation-agent:formulate`, `/formulation-explainer-agent:explain` and `/data-connector-agent:connect`. Each plugin's README has the details.

## Tokenomics

[usage.md](usage.md) records how many tokens each agent uses per run and what that costs, measured from Claude Code's own session transcripts. As of 2026-12-11, at API list prices on Opus 5.5, averaged over completed runs:

| Stage | Agent | Completed runs | Output tokens per run | Cost per run |
|---|---|--:|--:|--:|
| 1 | problem-screener | 4 | 11.6k | $0.39 |
| 2 | formulation-debate | 1 | 68.7k | $2.00 |
| 3 | formulation-explainer | 1 | 85.6k | $2.98 |
| 4 | data-connector | 2 | 57.2k | $2.68 |

One problem through all four stages costs about **$8.05**. These figures rest on only a few runs, so treat them as rough. Output tokens and cache writes make up nearly all of the cost. The screener stays cheap even over about 20 turns, because each turn reuses the cached conversation and its replies are short. The two autonomous agents each write one long document. The data connector costs more per turn than the screener because each turn also carries probe results, so cache reads are 17% of its cost.

## Repository layout

```
.claude-plugin/marketplace.json   the marketplace: lists every plugin
plugins/<plugin>/                 agent prompt, skill, README, templates or hooks, test harness
briefs/ formulations/ explanations/   worked example outputs, one folder per stage
data/grocery_delivery.db          dummy grocery database (gitignored; built by the script below)
scripts/build_grocery_db.py       builds it; its docstring is the answer key, so keep it from agents under test
tokenomics/token_usage.py         builds usage.md from Claude Code transcripts
tokenomics/ledger.json            every measured session, kept after transcripts expire
usage.md                          generated token and cost report
CLAUDE.md                         conventions, development log and known issues
```

## Development

- **Testing.** Each plugin has a harness in `plugins/<plugin>/test/` that runs the agent headless and checks its output. See each plugin's README.
- **Token usage.** Each test run records its own tokens. To refresh `usage.md` by hand, for example after using an agent for real, run:

  ```bash
  python3 tokenomics/token_usage.py
  ```

- **Keeping docs current.** [CLAUDE.md](CLAUDE.md) asks Claude Code to update this README, the CLAUDE.md development log and `usage.md` on every change.
