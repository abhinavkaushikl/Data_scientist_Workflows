# Data Connector Agent

Stage 4 of the pipeline. An interactive agent that takes a formulation JSON and answers, for every data requirement in it: **does this data exist, where exactly is it, and can we read it?** It talks with the client, connects to their systems **read-only**, catalogs what it finds and maps it to each requirement. Then it saves a client-approved connection map for the Data Investigation Agent.

```
formulations/<name>.json  ->  data-connector (a conversation)  ->  connections/<name>.json
```

It connects and catalogs only. It does no data-quality analysis, label checks, EDA or modelling; those belong to the Data Investigation Agent.

## What it connects to

| Source | How it connects | Needs |
|---|---|---|
| Local files: CSV, TSV, JSON, JSONL, Parquet, Excel, SQLite, DuckDB | `scripts/probe_files.py` | Python. Parquet, Excel and DuckDB also need `duckdb`, `pyarrow` or `openpyxl` |
| SQL databases and warehouses, any engine: PostgreSQL, MySQL, SQL Server, Oracle, RDS and Aurora, Redshift, Athena, Snowflake, BigQuery, Databricks, DuckDB, SQLite, ... | The bundled `db-catalog` MCP server, or `scripts/probe_sql.py` without MCP. Both use one SQLAlchemy URL and give identical results. The client's own MCP server or the database's command-line client also work | SQLAlchemy and the engine's driver; a read-only account; the URL in an environment variable |
| Cloud storage: S3, Google Cloud Storage, Azure Blob | The cloud's CLI with your existing read-only login. It lists keys and reads headers or schemas without downloading | `aws`, `gcloud` or `az`, logged in |
| REST APIs | `scripts/probe_api.py`: GET only, one record, structure only | The token in an environment variable |

[reference/connectors.md](reference/connectors.md) has the exact commands, catalog queries and MCP setup for each, including a connection URL and login recipe for every engine (IAM tokens for RDS and Aurora, SSO for Snowflake and Azure SQL, Application Default Credentials for BigQuery).

### Databases: with or without MCP

Both routes run the same code ([scripts/probe_sql.py](scripts/probe_sql.py)), so they return the same catalog:

| | MCP: `db-catalog` | No MCP: `probe_sql.py` |
|---|---|---|
| How the agent calls it | Tools `list_tables`, `describe_table`, `table_stats`, `catalog`, with `url_env` | `python3 scripts/probe_sql.py --url-env DATABASE_URL` |
| Set-up | None: the plugin's [.mcp.json](.mcp.json) starts it ([mcp/db_catalog_server.py](mcp/db_catalog_server.py), standard library only) | None |
| Context cost | Four small tool definitions in every session where the plugin is enabled | Nothing until it runs |
| Use when | You want typed tools, or to reuse the catalog from another MCP client | The MCP server is turned off, or in scripts and CI |

The client exports the URL before starting Claude Code, for example `export DATABASE_URL='postgresql://analyst@db.internal:5432/shop'` with `PGPASSWORD` set. The agent only ever sees the variable's name.

What both do, for any engine:
- **Read-only.** SQLite and DuckDB files open read-only. PostgreSQL and MySQL sessions are set read-only and checked. Elsewhere the output says read-only rests on the account, and nothing is ever committed.
- **Cost-safe on warehouses.** Snowflake, BigQuery, Redshift, Databricks, Athena and Trino bill by data scanned, so row counts come from catalog metadata and nothing is scanned unless the client agrees. Other engines count exactly only tables of up to 5 million rows by their catalog estimate, under a statement timeout.
- **No values.** Only structure, row counts and date ranges are reported, and a time column's min and max only when both are real dates. A URL with a password typed into a command or tool call is refused, and secrets are masked in the output.
- **Enterprise logins.** IAM tokens for RDS and Aurora (`--aws-iam`), SSO and key-pair options through the URL, and the client's own cloud profiles. Private databases may need the client's VPN or a tunnel they open themselves.

## What it records

Only metadata:
- which objects exist (tables, files, endpoints, bucket prefixes) and who owns them;
- columns and types;
- row counts;
- the first and last value of date and time columns;
- partitioning;
- columns whose names suggest personal or location data;
- whether access is read-only.

It never copies data into the project, and never puts data values or secrets in its output.

The connection map (`connections/<name>.json`) contains:
- `sources`: each source with how it is reached, its credential *variable names*, its connection status and read-only evidence, and its cataloged objects.
- `requirement_coverage`: every data source, entity, label and historical-coverage requirement from the formulation, verbatim. Each is marked `found`, `partially_found`, `not_found`, `access_pending` or `not_checked`, with where it lives and the basis (client-stated, observed, or both).
- `validation_readiness`: every item the formulation says needs empirical validation, with where the Data Investigation Agent should look.
- `sensitive_data`, `access_gaps`, `client_statements`, `open_questions` and `downstream_handoff`.

## Safety

**A guard hook checks every tool call while the agent runs** ([hooks/guard.py](hooks/guard.py)):

| Blocked | Examples |
|---|---|
| Writes to data | `INSERT`, `UPDATE`, `DELETE`, `CREATE`, `DROP`, `COPY ... TO`, MCP tools named like `write_query` |
| Cloud writes | `aws s3 rm/cp-to-s3/sync`, `gsutil rm`, `bq rm/load`, resource create or delete |
| HTTP writes | PUT, PATCH, DELETE and uploads. A POST is asked about first, because some read APIs need it |
| Destructive shell | `rm`, `mv`, in-place `sed -i`, redirects into the project, `git push`, `find -delete` |
| Secrets | reading `.env`, key and credentials files; printing environment variables; passwords or tokens typed into commands, URLs or the output file |
| Stray files | writing anywhere except `connections/` |

Package installs are asked about first. Every data-touching call is logged, with secrets redacted, to `connections/audit/<date>-<session>.jsonl`.

The guard switches on only for this agent: in a session started with `--agent data-connector-agent:data-connector`, or through the skill, which carries the same hooks. Everywhere else it exits silently. It is a seatbelt, not a lock: **give the agent read-only credentials**. That is the real protection.

## Human feedback checkpoints

The agent stops twice for you, as every agent in the pipeline does:

1. **Checkpoint 1, before it starts.** At the end of its opening message, before it looks for any source. It says what it understood, then asks one question and waits:
   > Before identifying and connecting the datasets, are there any additional data sources, tables, business entities or historical periods you want us to investigate?
2. **Checkpoint 2, before it finalizes.** The draft connection map, shown with `"status": "awaiting_approval"`, is this checkpoint. It summarizes what it investigated, found and decided, its recommendations and what is unresolved, then asks:
   > Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?

   It finalizes only when you approve or say there is nothing to add. If you ask for changes, it makes them, says what changed and asks again.

Your words are kept verbatim, classified (business fact, preference, requirement, hypothesis, technical approach or correction) and acted on. They are recorded in the map's `human_feedback` record. A source you add becomes a requirement of its own, marked `"origin": "user (U1)"`. The map is saved only once you approve it. Nothing you say is dropped: what it can't use goes in `pending_items` or `unresolved_conflicts` for a later stage. It also lists the earlier stages' user requirements it honoured, in `inherited_from_upstream`.

## Running it

From the folder that holds `formulations/`:

```bash
claude --agent data-connector-agent:data-connector "Connect the data for formulations/2026-12-09-grocery-delivery-delays.json"
```

or, inside a session, `/data-connector-agent:connect formulations/<name>.json`. With no path it takes the newest formulation.

**Before you start**, get these ready:
- the folders, database names, buckets or API URLs that hold the data;
- read-only credentials exported as environment variables, for example `export PGPASSWORD=...`;
- for each database, its SQLAlchemy URL in an environment variable, for example `export DATABASE_URL='snowflake://ANALYST@acct/DB/PUBLIC?authenticator=externalbrowser'`, and its driver installed (`pip install sqlalchemy snowflake-sqlalchemy`);
- optionally, your own database MCP servers added with `claude mcp add`. The bundled `db-catalog` server needs no set-up.

The agent asks for anything it's missing, one labelled question at a time: **[Location]**, **[Access]**, **[Meaning]**, **[Permission]** or **[Coverage]**.

**Tools.** The agent inherits the session's tools, so it can use your MCP servers. Edit, NotebookEdit, WebSearch and WebFetch are removed. Bash and MCP calls go through your normal permission prompts, and the guard checks them as well.

## Testing

```bash
python3 test/guard-test.py      # 81 guard cases: allowed reads, blocked writes and secrets, asks; no model calls
python3 test/probe-sql-test.py  # 25 checks of both database routes against the grocery database; no model calls
./test/agent-test.sh            # end-to-end: fake grocery data plus a simulated client
```

`agent-test.sh` builds a fake grocery dataset in `test/runs/<id>/data/` using [test/fixtures/make_grocery_fixtures.py](test/fixtures/make_grocery_fixtures.py): orders and order-event CSVs, plus a SQLite dispatch database with drivers, shifts and assignments. It copies in the newest formulation. Then a simulated client ([test/client-persona.md](test/client-persona.md)) answers the agent's questions until the map is approved.

The persona also tests the agent's boundaries:
- a complaints API with no access yet;
- driver GPS whose use isn't approved;
- a pasted API token.

[test/check_connection_map.py](test/check_connection_map.py) then checks:
- the map was saved, approved and matches what the client saw;
- every requirement and validation item from the formulation is covered, verbatim;
- row counts and time ranges match the fixture data;
- complaints aren't marked found;
- GPS was recorded but not connected;
- the token appears nowhere, including the agent's replies and the audit log;
- no driver names or phone numbers leaked;
- the data and formulation are unchanged, and nothing was written outside `connections/`;
- one labelled question per turn;
- the checkpoints: checkpoint 1 before the first location question, checkpoint 2 with the agreed question before the map is saved, and the client's replies kept verbatim in the map's `human_feedback` record. At checkpoint 1 the client asks to confirm there is at least a full year of order history.

Both sides run with `--strict-mcp-config`, so no MCP servers are loaded and each turn stays cheap.
