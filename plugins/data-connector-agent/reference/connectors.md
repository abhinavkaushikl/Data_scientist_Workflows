# Connector reference

How the Data Connector Agent reaches each kind of source **read-only**, and what it is allowed to collect. `<plugin>` is the plugin folder (`${CLAUDE_PLUGIN_ROOT}`).

What to collect, for every source: the objects that plausibly hold a requirement (tables, views, files, sheets, endpoints, prefixes); their columns and types; row counts; the min and max of date/time columns; partitioning; columns whose names suggest personal or location data; whether access is read-only. Nothing else: no distributions, null rates, distinct values, joins or quality checks. Those belong to the Data Investigation Agent.

## 1. Local files (CSV, TSV, JSON, JSONL, Parquet, Excel, SQLite, DuckDB)

No MCP server is needed.

```bash
python3 <plugin>/scripts/probe_files.py <file-or-folder> [more paths]
```

- Folders are walked. Many files of one type in one folder (for example `orders/date=2026-10-01/part-0.parquet`) are reported as one **file group** with a file count, the first and last partition values, and two sampled files.
- CSV and JSON need only Python. Parquet, Excel and DuckDB need the `duckdb`, `pyarrow` or `openpyxl` package; without them the file is listed with the package it needs. Installing a package changes the machine, so ask the client first (the guard asks too).
- SQLite and DuckDB files are opened read-only.
- Never open a file with Read to look at its rows. If a column's meaning is unclear, ask the client. If you must look, `head -n 6 <file>` shows at most five rows; never for files with sensitive columns, and never record the values.

## 2. SQL databases and warehouses

Any engine with a SQLAlchemy dialect is reached the same way, through one connection URL kept in an environment variable. There are two routes to the same engine (`scripts/probe_sql.py`), and they return identical results:

| Route | When | How |
|---|---|---|
| **A. `db-catalog` MCP tools** (bundled with this plugin) | The tools are in your tool list (names ending `db-catalog__list_tables`, `__describe_table`, `__table_stats`, `__catalog`) | Call them with `url_env` set to the variable's name. Start with `list_tables`. |
| **B. `probe_sql.py`** (no MCP) | Always available | `python3 <plugin>/scripts/probe_sql.py --url-env <VAR> [--schema S] [--table T]` |

Both need SQLAlchemy and the engine's driver. If they're missing, the error names the package; installing changes the machine, so ask the client first (the guard asks too). Both:
- open SQLite and DuckDB read-only, and set PostgreSQL and MySQL sessions read-only and check it. Elsewhere `read_only.enforced_by` is `account only`: say so, and collect the read-only evidence below;
- count rows exactly, and scan time columns, only for local files and tables at most 5 million rows by their catalog estimate. On warehouses (Snowflake, BigQuery, Redshift, Databricks, Athena, Trino) counts come from catalog metadata and nothing is scanned. `--exact-counts` and `--scan` (MCP: `exact_count`, `scan`) override that; ask a **[Permission]** question first, because warehouses bill by data scanned;
- report a time column's min and max only when the values really are dates, and never print other values;
- refuse a URL with a password typed into the command or tool call, and mask passwords and secret options in their output.

**The URL.** Ask an **[Access]** question for the *name* of the variable. The client sets it in their own terminal before starting Claude Code, so the MCP server and Bash both see it, for example `export DATABASE_URL='postgresql://analyst@db.internal:5432/shop'`. A URL can carry the password when the driver can't read one from its own variable; it stays in the variable, never in the chat.

| Engine | URL in the variable | Driver package | Login without a password in the URL |
|---|---|---|---|
| PostgreSQL, RDS, Aurora PostgreSQL | `postgresql://analyst@host:5432/db` | `psycopg[binary]` or `psycopg2-binary` | `PGPASSWORD`; or an IAM token: `--aws-iam --aws-region <r>` (MCP: `aws_iam`), which needs `boto3` and the client's AWS profile |
| MySQL, MariaDB, RDS, Aurora MySQL | `mysql+pymysql://analyst@host:3306/db` | `pymysql` | `--aws-iam` on RDS or Aurora; otherwise the password goes inside the URL in the variable |
| SQL Server, Azure SQL | `mssql+pyodbc://analyst@server/db?driver=ODBC+Driver+18+for+SQL+Server` | `pyodbc` plus Microsoft's ODBC driver | Entra ID: add `&authentication=ActiveDirectoryInteractive` |
| Oracle | `oracle+oracledb://analyst@host:1521/?service_name=ORCL` | `oracledb` (thin mode, no client install) | Wallet or password in the URL in the variable |
| Redshift | `redshift+redshift_connector://analyst@cluster.<id>.<region>.redshift.amazonaws.com:5439/dev` | `sqlalchemy-redshift`, `redshift_connector` | IAM through redshift_connector's options (`iam`, `cluster_identifier`, `region`, `profile`); check their docs for the exact names |
| Athena (S3 data lake) | `awsathena+rest://@athena.<region>.amazonaws.com:443/<schema>?s3_staging_dir=s3://<bucket>/<path>/` | `pyathena` | The client's AWS profile (`AWS_PROFILE`) |
| Snowflake | `snowflake://ANALYST@<account>/<DB>/<SCHEMA>?warehouse=<WH>&role=<READ_ONLY_ROLE>` | `snowflake-sqlalchemy` | SSO: add `&authenticator=externalbrowser`; key pair: see snowflake-sqlalchemy's docs |
| BigQuery | `bigquery://<project>/<dataset>` | `sqlalchemy-bigquery` | Application Default Credentials (`gcloud auth application-default login`) |
| Databricks | `databricks://token:<token>@<host>?http_path=<path>&catalog=<c>&schema=<s>` | `databricks-sqlalchemy` | The whole URL, token included, stays in the variable |
| Trino, Presto | `trino://analyst@host:443/<catalog>/<schema>` | `trino` | The driver's own auth options |
| DuckDB, MotherDuck | `duckdb:///path/file.duckdb`, `duckdb:///md:<db>` | `duckdb-engine` | `motherduck_token` in the environment |
| SQLite | `sqlite:///path/file.db` | none | none; a password-free `--url` (MCP: `url`) is fine |

**Private networks.** Many enterprise databases accept connections only from inside the company network. If the probe can't connect, ask whether the client needs to be on the VPN, or to open a tunnel in their own terminal (for example `aws ssm start-session ... AWS-StartPortForwardingSessionToRemoteHost`, or an SSH bastion). The guard blocks the agent from starting those itself. For Redshift without a network path, the Redshift Data API works over HTTPS: `aws redshift-data execute-statement` with a catalog query, then `aws redshift-data get-statement-result`.

**C. The client's own MCP server.** If the client already runs an MCP server for the database, connected with a read-only account, you may use it instead. List the tools available to you whose names start with `mcp__`. A database server usually offers tools such as `query`, `execute_sql`, `list_tables` or `describe_table`. Ask the client which server corresponds to which database if it is not obvious.

If no suitable MCP server is connected, tell the client how to add one and wait. The client runs this in a terminal, outside this session, then restarts it:

```bash
claude mcp add <name> --scope local -e <VAR>=<value> -- <command> <args...>
# or, for a remote server:
claude mcp add --transport http <name> <url>
```

Examples of servers to evaluate (check the current package name, maintainer and its read-only option before use; these change):
- PostgreSQL, MySQL, SQL Server, BigQuery, Spanner, AlloyDB and others: Google's *MCP Toolbox for Databases*.
- PostgreSQL: the reference `server-postgres` from the Model Context Protocol project (runs queries in read-only transactions).
- Snowflake: Snowflake Labs' MCP server.
- DuckDB or MotherDuck: the MotherDuck MCP server, with its read-only option.
- AWS (Athena, Redshift and S3): the AWS Labs MCP servers.

**D. Fallback: the database's own command-line client**, with the password in an environment variable (never on the command line):

| Database | Read-only command |
|---|---|
| PostgreSQL / Redshift | `PGOPTIONS='-c default_transaction_read_only=on' psql "$DATABASE_URL" -c "<query>"` (the URL holds no password; set `PGPASSWORD`) |
| MySQL / MariaDB | `mysql -h <host> -u <user> <db> -e "<query>"` with `MYSQL_PWD` set (option files hold passwords, so the agent doesn't read them) |
| SQL Server | `sqlcmd -S <server> -d <db> -U <user> -Q "<query>"` with `SQLCMDPASSWORD` set |
| BigQuery | `bq query --use_legacy_sql=false --dry_run '<query>'` first, then without `--dry_run`; `bq ls`, `bq show --schema` |
| Snowflake | `snow sql -q "<query>"` with a connection that uses a read-only role |
| SQLite | `sqlite3 -readonly <file> "<query>"`, or `probe_files.py` |
| DuckDB | `duckdb -readonly <file> -c "<query>"`, or `probe_files.py` |

**Catalog queries.** Start with the catalog; scope to the schemas the client names.

```sql
-- PostgreSQL, Redshift, MySQL, SQL Server, Snowflake, DuckDB
SELECT table_schema, table_name, table_type
FROM information_schema.tables
WHERE table_schema NOT IN ('information_schema', 'pg_catalog', 'sys', 'mysql', 'performance_schema');

SELECT table_schema, table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema = '<schema>' AND table_name IN ('<t1>', '<t2>')
ORDER BY table_name, ordinal_position;

-- BigQuery
SELECT table_name, column_name, data_type
FROM `<project>.<dataset>.INFORMATION_SCHEMA.COLUMNS`;
```

**Row counts.** Prefer metadata on large tables:
- PostgreSQL: `SELECT relname, reltuples::bigint FROM pg_class WHERE relname IN (...)` (an estimate; say so).
- Snowflake: `row_count` in `information_schema.tables`.
- BigQuery: `bq show --format=prettyjson <table>` (`numRows`).
- Otherwise `SELECT COUNT(*)` on tables the client confirms are not huge.

**Time coverage.** One aggregate per time column: `SELECT MIN(<col>), MAX(<col>) FROM <table>`. On partitioned warehouses, read partition metadata instead of scanning.

**Is the account read-only?** Collect evidence; never test by trying a write.
- PostgreSQL: `SELECT current_user;` and `SELECT privilege_type FROM information_schema.table_privileges WHERE grantee = current_user;`, and `SHOW default_transaction_read_only;`.
- Snowflake: `SELECT CURRENT_ROLE();` and `SHOW GRANTS TO ROLE <role>;`.
- BigQuery: the client confirms the account's role (for example BigQuery Data Viewer).
- MySQL: `SHOW GRANTS;`.

Record `read_only` as `confirmed` (with the evidence), `assumed` (the client says so), or `unknown`.

## 3. Cloud storage (S3, Google Cloud Storage, Azure Blob)

Use the cloud CLI with a read-only identity the client has already configured, or an MCP server for the cloud. List; don't download.

| Store | List | Read a file's header without saving it |
|---|---|---|
| S3 | `aws s3 ls s3://<bucket>/<prefix>/ --recursive --summarize \| tail -n 40` | `aws s3 cp s3://<bucket>/<key>.csv - \| head -n 1` |
| GCS | `gcloud storage ls -l gs://<bucket>/<prefix>/**` or `gsutil ls -l` | `gcloud storage cat gs://<bucket>/<key>.csv \| head -n 1` |
| Azure | `az storage blob list --account-name <acct> --container-name <c> --prefix <p> --auth-mode login -o table` | `az storage blob download ... --file /dev/stdout \| head -n 1` |

- Infer partitioning from key names (`date=2026-10-01/`, `2026/10/01/`), and report the first and last partition as the observed time range.
- Parquet schemas: if DuckDB is installed and the client agrees, `duckdb -c "DESCRIBE SELECT * FROM read_parquet('s3://<bucket>/<key>')"` reads only the file footer. Otherwise download one file to a temporary folder (`/tmp/...`, never the project) and run `probe_files.py` on it.
- The guard blocks uploads, deletes, syncs and any resource changes.

## 4. REST APIs

Ask the client for the API's documentation or OpenAPI spec, the base URL, the endpoint that holds each requirement, and the name of the environment variable that holds the token. Then:

```bash
python3 <plugin>/scripts/probe_api.py https://api.example.com/v1/tickets \
  --auth-env TICKETS_API_TOKEN --param per_page=1
```

- GET only. Ask for one record (`per_page=1`, `limit=1`).
- The output shows the status, the paging and rate-limit headers, and the body's structure. It shows values only for counts and paging fields.
- `401` or `403` means the token is missing, wrong, or not allowed to read: record `access_pending` or `failed` with the reason.
- Some read APIs need POST (search, GraphQL). The guard asks the user before any POST; explain why it is a read first.
- Respect rate limits: a handful of requests is enough.

## Credentials

- Credentials live in environment variables, the client's own CLI profiles (`aws configure`, `gcloud auth login`, `az login`) or an MCP server's configuration. Record only the variable or profile **name**.
- If the client pastes a secret into the chat, don't repeat it, tell them to rotate it, and ask them to put it in an environment variable instead. Never write it to any file.
- To check that a variable is set: `test -n "$VAR" && echo set || echo missing`.
