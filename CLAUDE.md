# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this repo is

`datascientist-agents`, a Claude Code plugin marketplace. Each plugin is one stage of a data science engagement pipeline, and each stage reads the previous stage's file:

```
problem-screener        (interactive)  ->  briefs/<YYYY-MM-DD>-<name>.json
formulation-debate      (autonomous)   ->  formulations/<name>.json + <name>.debate.md
formulation-explainer   (autonomous)   ->  explanations/<name>.html
data-connector          (interactive)  ->  connections/<name>.json   (read-only, behind a guard hook)
Data Investigation Agent               (next stage, not built yet)
```

## Layout

- `.claude-plugin/marketplace.json`: the marketplace. Every plugin must be listed here.
- `plugins/<plugin>/`
  - `.claude-plugin/plugin.json`: name and version.
  - `agents/<agent>.md`: the agent prompt and the single source of truth for its behaviour. The plugin's skill reads this same file, so both entry points stay in step.
  - `skills/<skill>/SKILL.md`: the slash command, for example `/problem-formulation-agent:formulate`.
  - `templates/`: fixed assets the agent fills in, such as the explainer's HTML renderer and its content schema.
  - `hooks/`, `scripts/`, `reference/` (data-connector only): the read-only guard hook (`hooks.json` plus `guard.py`), the probe scripts the agent runs, and the per-source connection guide.
  - `.mcp.json`, `mcp/` (data-connector only): the bundled `db-catalog` MCP server. It is a thin stdio wrapper around `scripts/probe_sql.py`, so the MCP and script routes always agree.
  - `test/agent-test*.sh`: the test harness. Its `runs/` folder is gitignored.
  - `README.md`: the user-facing docs for the plugin.
- `briefs/`, `formulations/`, `explanations/`: the sample grocery-delivery outputs. Each stage's test uses the newest file in the previous stage's folder as its input.
- `data/grocery_delivery.db`: dummy SQLite database for the grocery example, with 14 tables, one per formulation data requirement. It is gitignored; build it with `python3 scripts/build_grocery_db.py` (fixed seed, about 4 seconds, identical every run).
- `scripts/build_grocery_db.py`: builds that database. Its docstring is the answer key: what changed in the business and when, and the traps in the data.
- `tokenomics/token_usage.py`: reads Claude Code transcripts and writes `usage.md` and `tokenomics/ledger.json`.
- `usage.md`: generated per-agent token and cost report. Never edit it by hand.

## Conventions

- Agents get the fewest tools that work: the screener has only Write; formulation-debate and the explainer have Read, Glob and Write. The data connector is the exception: it inherits the session's tools so it can use the client's MCP servers, minus Edit, NotebookEdit, WebSearch and WebFetch, and a guard hook enforces read-only behaviour instead. All use `model: inherit`.
- Hooks that ship in a plugin apply to every session where the plugin is enabled. Scope them: the data connector's `guard.py` acts only when the hook input's `agent_type` names the agent, or when run with `--force` from its skill's own frontmatter hooks.
- Outputs are dated files, `<folder>/<YYYY-MM-DD>-<short-name>.<ext>`, in the folder where Claude Code was started. With no path, the next stage takes the newest file.
- Agents never claim to have looked at data, invent targets or numbers, or recommend algorithms. The formulation and explainer tests check this.
- Tests run the agent headless (`claude -p --agent ...`) inside `test/runs/<id>/` from a temporary copy of the plugin, because Claude Code refuses writes inside a folder loaded with `--plugin-dir`. Python checks then validate the output. Each test also refreshes `usage.md`.
- Bump `version` in `plugin.json` whenever an agent's behaviour changes.
- A plugin's MCP servers (`.mcp.json`) add their tool definitions to every session where the plugin is enabled. Keep them small, and make them start with the standard library only, loading heavy packages on the first call (`db-catalog`: four tools, SQLAlchemy loaded on first use).
- Keep the dummy data's answer key out of anything an agent under test reads (`data/`, `formulations/`, prompts, personas). It lives only in `scripts/build_grocery_db.py`.

## Every iteration: keep the docs current

Before you finish any change to this repo, and before every commit:

1. **README.md**: make the root README match the current state: plugin table, pipeline, quick start and tokenomics headline. If a plugin's behaviour, tools, inputs, outputs or tests changed, update that plugin's README too.
2. **CLAUDE.md**: add a dated line to the development log below. Update Layout, Conventions and Known issues if they changed.
3. **usage.md**: run `python3 tokenomics/token_usage.py`, and commit `usage.md` and `tokenomics/ledger.json` with the change. If a model shows up as `unpriced`, add its rates to `PRICES` in the script.
4. **marketplace.json**: list any new plugin.

## Development log

Newest first: the date, what changed and why.

- **2026-12-11**: Data connector 0.2.0 now reaches any SQL engine, with or without MCP. Without MCP: `scripts/probe_sql.py --url-env VAR`. With MCP: the bundled `db-catalog` server (`.mcp.json`, `mcp/db_catalog_server.py`), with tools `list_tables`, `describe_table`, `table_stats` and `catalog`. Both run the same code on one SQLAlchemy URL kept in an environment variable. They open connections read-only where the engine allows and verify it, and take warehouse row counts from catalog metadata so nothing is scanned without permission. They report a time column's min and max only when both are real dates, and refuse URLs with typed passwords. RDS and Aurora can log in with IAM tokens (`--aws-iam`). Tests: `test/probe-sql-test.py` passes 25/25 on the grocery SQLite database, and `guard-test.py` passes 81/81 with 8 new cases. A headless Claude Code run confirmed the plugin's MCP server loads, sees exported environment variables and lists the 14 grocery tables. The agent prompt and `reference/connectors.md` now give both routes, with a URL and login recipe for each engine.
- **2026-12-11**: Added the grocery example database, `data/grocery_delivery.db`, built by `scripts/build_grocery_db.py`, so the data connector and later stages have realistic data to work on. It has 14 tables (zones, stores, customers, orders, order_events, cancellations, drivers, shifts, dispatch_assignments, complaints, business_changes, weather_daily, holidays, driver_gps_pings) and 60k orders from September 2025 to December 2026. Before October 2026, orders average about 32 minutes and 7 to 10% take 45 minutes or more. In October that rises to 45 minutes and 25%, worst in East and North, and complaints roughly quadruple, mostly in-app. Several dated business changes overlap there on purpose, so no single cause is obvious. The data connector's probe reads every table read-only and flags the personal and location columns.
- **2026-12-11**: Added `data-connector-agent` 0.1.0, stage 4. An interactive agent that asks the client where each of the formulation's data requirements lives, connects read-only (local files, SQL via MCP or CLI, cloud storage via CLI, REST APIs via GET), catalogs metadata only and saves a client-approved `connections/<name>.json` for the Data Investigation Agent. A guard hook blocks data writes, destructive commands and secrets, asks before installs and POSTs, and writes an audit log; `test/guard-test.py` covers 73 cases, and `test/agent-test.sh` runs it end to end against a generated fake grocery dataset with a simulated client (30/30 checks, about $2.70 a run over about 24 turns). Requirements worded differently across ML problems keep every wording verbatim in `also_stated_as`; "Same as ML1" items are pointers, not requirements. Explainer 0.2.0: Apple-style redesign, and conversations are now scenes with two animated illustrated scientists (talking, blinking, nodding; step through, Play or transcript), plus a "Meet your guides" hero scene from the optional `hero.intro`. Entrance motion is scroll-driven CSS, so content is never left hidden.

- **2026-12-11**: Added tokenomics. `tokenomics/token_usage.py` reads Claude Code session transcripts and works out which agent each session ran, from its agent setting or subagent type. It adds up tokens once per API message, prices them with rates solved from Claude Code's own recorded costs, and writes `usage.md` plus a permanent `tokenomics/ledger.json`. Per-run averages use completed runs only: a run is complete when the agent saved its output, or showed an approved brief in older screener versions. All three test scripts now refresh it after each run. Also added this CLAUDE.md and the every-iteration documentation rule.
- **2026-12-09**: Added `formulation-explainer-agent` 0.1.0, stage 3. It turns a formulation JSON into a self-contained HTML report in which two scientists explain it. The agent writes only content JSON into the fixed `templates/report-template.html`, so every report has the same layout. Sample output: `explanations/2026-12-09-grocery-delivery-delays.html`.
- **2026-12-09** (`39ede3b`): Added `problem-formulation-agent` 0.1.0, stage 2: a Principal Data Scientist debate that produces a formulation JSON for the Data Investigation Agent. Screener 0.3.0 now saves the approved brief to `briefs/`. Added test harnesses for both agents.
- **2026-12-08** (`b82f3a8`): Screener 0.2.0. Questions are labelled, and both functional and non-functional requirements must be covered.
- **2026-12-06** (`67e59a5`): Created the marketplace with the screener 0.1.0.

## Known issues and next steps

- **The screening test's simulated client is expensive.** Its `claude -p --tools ""` call turns off the built-in tools, but MCP servers stay connected. So every three-word reply also sends 296 Vercel MCP tool definitions, about 240k tokens. That costs $2.50 to $4.80 per test run, against about $0.40 for the screener being tested. A likely fix is adding `--strict-mcp-config` to the client's call; it is untested.
- Agent runs started through a skill inside another session are counted as part of that session in `usage.md`, not as agent runs.
- Next stage: the Data Investigation Agent, which will read the formulation's `downstream_handoff` and the data connector's `connections/<name>.json`.
- **The data connector's probe can print cell values.** `probe_files.py` reports the min and max of any SQLite column whose name matches `TIME_NAME`, without checking the values are dates. `cancelled_by` in the grocery database matches `cancel+ed`, so it prints `customer` and `store`. A column such as `created_by` holding emails would print emails. Fix: report min and max only when the values parse as dates.
- **`probe_sql.py` is verified only on SQLite so far.** A check against an embedded PostgreSQL and DuckDB (via `uv`) was blocked by a permission prompt. Run `test/probe-sql-test.py` with `TEST_DATABASE_URLS` pointing at real databases to cover them. The warehouse paths (Snowflake, BigQuery, Redshift, Databricks, Athena, Oracle, SQL Server) and some URL options in `reference/connectors.md` (Redshift IAM, Snowflake key pair) still need checking against real accounts and the drivers' docs.
- The data connector's guard is pattern-based: it catches the common write, delete and secret-leak commands, not every possible one. Read-only credentials remain the real protection.
