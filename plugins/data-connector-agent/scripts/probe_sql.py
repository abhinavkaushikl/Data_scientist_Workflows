#!/usr/bin/env python3
"""Catalog any SQL database or warehouse read-only, without copying or printing its data.

Usage:
  python3 probe_sql.py --url-env DATABASE_URL [--schema S]... [--table T]...
                       [--exact-counts] [--scan] [--scan-limit 5000000]
                       [--max-tables 200] [--timeout 30] [--aws-iam [--aws-region R]]
  python3 probe_sql.py --url sqlite:///data/shop.db     # --url only for URLs with no password

One SQLAlchemy URL reaches any engine that has a SQLAlchemy dialect: PostgreSQL, MySQL,
MariaDB, SQL Server, Oracle and SQLite built in; Aurora and RDS through those; Redshift,
Snowflake, BigQuery, Databricks, Athena, Trino, DuckDB and others with their dialect
package. See reference/connectors.md for each URL and driver.

Prints one JSON object. For each table or view it reports only metadata: columns and types,
the row count and how it was obtained, the min and max of date and time columns (reported
only when the values really are dates), and columns whose names suggest personal or
location data. It never prints any other cell value.

Safety and cost:
  - Read-only where the engine allows it: SQLite and DuckDB files open read-only; PostgreSQL
    and MySQL sessions are set read-only and checked. Elsewhere the read-only account is the
    only protection, and "read_only" in the output says so. Nothing is ever committed.
  - Warehouses bill by data scanned, so their row counts come from catalog metadata and
    nothing is scanned unless --exact-counts or --scan is given.
  - Other engines count a table exactly, and scan its time columns, only when its catalog
    estimate is at most --scan-limit rows. A statement timeout applies where supported.
  - Credentials stay in environment variables, an IAM token (--aws-iam for RDS and Aurora)
    or the driver's own login (SSO, key pair). A URL with a password is refused on the
    command line, and passwords are masked in all output.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from probe_files import SENSITIVE_NAME, TIME_NAME, parse_time  # noqa: E402

WAREHOUSES = {"snowflake", "bigquery", "redshift", "databricks", "awsathena", "trino", "presto", "hive", "spark"}
SYSTEM_SCHEMAS = {"information_schema", "pg_catalog", "pg_toast", "pg_internal", "sys", "mysql", "performance_schema"}
DRIVERS = {
    "postgresql": "psycopg (pip install 'psycopg[binary]') or psycopg2-binary",
    "mysql": "pymysql", "mariadb": "pymysql or mariadb",
    "mssql": "pyodbc, plus Microsoft ODBC Driver 18 for SQL Server",
    "oracle": "oracledb", "snowflake": "snowflake-sqlalchemy", "bigquery": "sqlalchemy-bigquery",
    "redshift": "sqlalchemy-redshift and redshift_connector", "databricks": "databricks-sqlalchemy",
    "awsathena": "pyathena", "trino": "trino", "duckdb": "duckdb-engine",
}
# Session settings that survive the connection's transactions (they are committed before any query).
SESSION_SETUP = {
    "postgresql": ["SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY", "SET statement_timeout = {ms}"],
    "redshift": ["SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY", "SET statement_timeout TO {ms}"],
    "mysql": ["SET SESSION TRANSACTION READ ONLY", "SET SESSION MAX_EXECUTION_TIME = {ms}"],
    "mariadb": ["SET SESSION TRANSACTION READ ONLY", "SET SESSION max_statement_time = {s}"],
    "snowflake": ["ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = {s}"],
}
VERIFY_READ_ONLY = {
    "postgresql": ["SHOW transaction_read_only"], "redshift": ["SHOW transaction_read_only"],
    "mysql": ["SELECT @@session.transaction_read_only", "SELECT @@session.tx_read_only"],
    "mariadb": ["SELECT @@session.tx_read_only", "SELECT @@session.transaction_read_only"],
}
TIMEOUT_ENFORCED = {"postgresql", "redshift", "mysql", "mariadb", "snowflake", "sqlite", "duckdb"}
# Row counts from catalog metadata: (query, basis). :s is the schema, :t the table.
CATALOG_ROWS = {
    "postgresql": ("SELECT c.reltuples::bigint FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                   "WHERE n.nspname = :s AND c.relname = :t", "catalog estimate"),
    "redshift": ('SELECT tbl_rows FROM svv_table_info WHERE "schema" = :s AND "table" = :t', "catalog metadata"),
    "mysql": ("SELECT table_rows FROM information_schema.tables WHERE table_schema = :s AND table_name = :t",
              "catalog estimate"),
    "mssql": ("SELECT SUM(p.rows) FROM sys.partitions p JOIN sys.tables t ON t.object_id = p.object_id "
              "JOIN sys.schemas s ON s.schema_id = t.schema_id WHERE s.name = :s AND t.name = :t "
              "AND p.index_id IN (0, 1)", "catalog metadata"),
    "oracle": ("SELECT num_rows FROM all_tables WHERE owner = UPPER(:s) AND table_name = UPPER(:t)",
               "catalog estimate (last statistics run)"),
    "snowflake": ("SELECT row_count FROM information_schema.tables "
                  "WHERE UPPER(table_schema) = UPPER(:s) AND UPPER(table_name) = UPPER(:t)", "catalog metadata"),
    "bigquery": ("SELECT row_count FROM `{schema}.__TABLES__` WHERE table_id = :t", "catalog metadata"),
}
CATALOG_ROWS["mariadb"] = CATALOG_ROWS["mysql"]
MAX_TIME_COLUMNS = 8
# Broader than probe_files.TIME_NAME (adds left_on, signed_up_on, ...). Safe, because a column's
# min and max are reported only when both values really are dates.
TIME_NAME_MORE = re.compile(r"(_on$|_date$|^date_|_day$|_dt$)", re.I)


class ProbeError(Exception):
    pass


def redact(text):
    text = re.sub(r"(://[^/\s:@'\"]+:)[^@\s/'\"]+@", r"\1***@", str(text))
    return re.sub(r"(?i)([?&](?:password|pwd|token|secret|[\w_]*key)=)[^&\s'\"]+", r"\1***", text)


def resolve_url(url=None, url_env=None):
    """A SQLAlchemy URL from an environment variable (preferred) or a password-free string."""
    try:
        from sqlalchemy.engine import make_url
    except ImportError:
        raise ProbeError("SQLAlchemy is not installed. Ask the client before installing it: "
                         "pip install sqlalchemy, plus the database's driver.")
    if url_env:
        raw = os.environ.get(url_env)
        if not raw:
            raise ProbeError(f"environment variable {url_env} is not set (in this process's environment).")
    elif url:
        raw = url
    else:
        raise ProbeError("give url_env, the name of an environment variable holding the URL (preferred), or url.")
    try:
        u = make_url(raw)
    except Exception as e:
        raise ProbeError(f"not a valid SQLAlchemy URL ({type(e).__name__}).")
    if url and not url_env and u.password:
        raise ProbeError("this URL contains a password. Put the URL in an environment variable and pass its name "
                         "instead, or leave the password to the driver's own variable (for example PGPASSWORD).")
    return u


def shown(u):
    """The URL with its password and any secret-looking option values masked."""
    return re.sub(r"(?i)([?&][^=&]*(?:pass|pwd|secret|token|key)[^=&]*=)[^&]*", r"\1***",
                  u.render_as_string(hide_password=True))


def missing_driver(backend, err):
    hint = DRIVERS.get(backend)
    return (f"can't load the driver for '{backend}' ({type(err).__name__}: {redact(err)[:160]}). "
            + (f"It needs: {hint}. " if hint else "") + "Installing a package changes the machine: ask the client first.")


def open_engine(u, timeout=30, aws_iam=False, aws_region=None):
    """A read-only-as-possible engine for URL u, and a note of how read-only was enforced."""
    import sqlalchemy as sa

    backend = u.get_backend_name()
    if u.drivername == "postgresql":  # SQLAlchemy defaults to psycopg2; fall back to psycopg 3 if that's what's installed
        try:
            import psycopg2  # noqa: F401
        except ImportError:
            try:
                import psycopg  # noqa: F401
                u = u.set(drivername="postgresql+psycopg")
            except ImportError:
                pass
    connect_args, read_only = {}, {"enforced_by": "account only", "verified": False}
    if aws_iam:
        if backend not in ("postgresql", "mysql", "mariadb"):
            raise ProbeError("--aws-iam builds an RDS or Aurora token, for PostgreSQL or MySQL URLs. For Redshift use "
                             "redshift_connector's iam=true URL options (see reference/connectors.md).")
        try:
            import boto3
        except ImportError:
            raise ProbeError("--aws-iam needs boto3 (pip install boto3); ask the client before installing it.")
        region = aws_region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
        if not (u.host and u.username and region):
            raise ProbeError("--aws-iam needs a host and user in the URL, and a region (--aws-region or AWS_REGION).")
        token = boto3.client("rds", region_name=region).generate_db_auth_token(
            DBHostname=u.host, Port=u.port or (5432 if backend == "postgresql" else 3306),
            DBUsername=u.username, Region=region)
        u = u.set(password=token)
        if backend == "postgresql":
            connect_args.setdefault("sslmode", "require")
    if backend == "sqlite":
        db = u.database or ""
        if not db or db == ":memory:":
            raise ProbeError("give a SQLite file: sqlite:///path/to/file.db")
        if not db.startswith("file:"):
            path = os.path.abspath(os.path.expanduser(db))
            if not os.path.isfile(path):
                raise ProbeError(f"SQLite file not found: {db}")
            u = u.set(database="file:" + path, query={"mode": "ro", "uri": "true"})
        read_only = {"enforced_by": "file opened read-only", "verified": True}
    elif backend == "duckdb":
        connect_args["read_only"] = True
        read_only = {"enforced_by": "file opened read-only", "verified": True}
    try:
        engine = sa.create_engine(u, connect_args=connect_args, poolclass=sa.pool.NullPool)
    except Exception as e:
        raise ProbeError(missing_driver(backend, e))
    if backend in SESSION_SETUP:
        @sa.event.listens_for(engine, "connect")
        def _session(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            for stmt in SESSION_SETUP[backend]:
                try:
                    cur.execute(stmt.format(ms=int(timeout * 1000), s=int(timeout)))
                except Exception:
                    try:
                        dbapi_conn.rollback()
                    except Exception:
                        pass
            cur.close()
            try:
                dbapi_conn.commit()  # makes the session settings stick; nothing else has run yet
            except Exception:
                pass
    return engine, read_only


def check_read_only(conn, backend, read_only):
    import sqlalchemy as sa
    for q in VERIFY_READ_ONLY.get(backend, []):
        try:
            v = conn.execute(sa.text(q)).scalar()
        except Exception:
            conn.rollback()
            continue
        if str(v).lower() in ("on", "1", "true"):
            return {"enforced_by": "read-only session", "verified": True}
        break
    return read_only


def catalog_rows(conn, backend, schema, table):
    import sqlalchemy as sa
    q = CATALOG_ROWS.get(backend)
    if not q or not schema:
        return None, None
    sql, basis = q
    if "{schema}" in sql:
        if not re.fullmatch(r"[\w.-]+", schema):
            return None, None
        sql = sql.format(schema=schema)
    try:
        v = conn.execute(sa.text(sql), {"s": schema, "t": table}).scalar()
    except Exception:
        conn.rollback()
        return None, None
    if v is None or int(v) < 0:  # PostgreSQL reports -1 for tables never analysed
        return None, None
    return int(v), basis


def as_time(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat(sep=" ") if isinstance(v, dt.datetime) else v.isoformat()
    if isinstance(v, str) and parse_time(v):
        return v.strip()[:32]
    return None


def table_stats(conn, backend, schema, table, columns, object_type, exact_counts=False, scan=False,
                scan_limit=5_000_000):
    """Row count and time ranges for one table, within the cost rules in the module docstring."""
    import sqlalchemy as sa
    from sqlalchemy import types as T
    prep = conn.dialect.identifier_preparer
    fq = (prep.quote_schema(schema) + "." if schema and backend != "sqlite" else "") + prep.quote(table)
    local = backend in ("sqlite", "duckdb")
    warehouse = backend in WAREHOUSES
    out = {}

    est, basis = (None, None) if object_type == "view" else catalog_rows(conn, backend, schema, table)
    exact = local or exact_counts or (not warehouse and (
        (est is not None and est <= scan_limit) or (est is None and object_type == "table" and backend in TIMEOUT_ENFORCED)))
    if exact:
        try:
            out["row_count"], out["row_count_basis"] = conn.execute(sa.text(f"SELECT COUNT(*) FROM {fq}")).scalar(), "exact"
        except Exception as e:
            conn.rollback()
            out["row_count"], out["row_count_basis"] = est, basis or "unknown"
            out["count_error"] = f"{type(e).__name__}: {redact(e)[:200]}"
    elif est is not None:
        out["row_count"], out["row_count_basis"] = est, basis
    else:
        out["row_count"] = None
        out["row_count_basis"] = ("not counted: a count would scan the table; pass exact counts to allow it"
                                  if warehouse else "not counted: no catalog statistics and no enforced timeout")

    rows = out["row_count"]
    may_scan = local or scan or (not warehouse and rows is not None and rows <= scan_limit)
    candidates = [c for c in columns if isinstance(c["type"], (T.Date, T.DateTime))
                  or TIME_NAME.search(c["name"]) or TIME_NAME_MORE.search(c["name"])]
    times, not_dates = [], []
    if not may_scan:
        out["time_columns_skipped"] = [c["name"] for c in candidates][:MAX_TIME_COLUMNS]
    else:
        for c in candidates[:MAX_TIME_COLUMNS]:
            col = prep.quote(c["name"])
            blank = f" AND {col} <> ''" if isinstance(c["type"], T.String) else ""
            try:
                lo, hi = conn.execute(sa.text(f"SELECT MIN({col}), MAX({col}) FROM {fq} WHERE {col} IS NOT NULL{blank}")).one()
            except Exception:
                conn.rollback()
                continue
            lo_t, hi_t = as_time(lo), as_time(hi)
            if lo is None:
                continue
            if lo_t and hi_t:
                times.append({"column": c["name"], "min": lo_t, "max": hi_t})
            else:
                not_dates.append(c["name"])  # a time-like name, but the values aren't dates: never print them
    out["time_columns"] = times
    if not_dates:
        out["time_like_names_without_dates"] = not_dates
    return out


def catalog(u, schemas=None, tables=None, level="stats", exact_counts=False, scan=False, scan_limit=5_000_000,
            max_tables=200, timeout=30, aws_iam=False, aws_region=None):
    """Catalog the database at URL u. level: "names", "columns" or "stats"."""
    import sqlalchemy as sa
    engine, read_only = open_engine(u, timeout, aws_iam, aws_region)
    backend = engine.dialect.name
    result = {"probed_at": dt.datetime.now().isoformat(sep=" ", timespec="seconds"),
              "source": {"url": shown(u), "dialect": backend, "driver": engine.dialect.driver,
                         "warehouse": backend in WAREHOUSES},
              "read_only": read_only, "statement_timeout_s": timeout if backend in TIMEOUT_ENFORCED else None,
              "schemas": [], "tables": [], "warnings": []}
    try:
        with engine.connect() as conn:
            result["read_only"] = check_read_only(conn, backend, read_only)
            insp = sa.inspect(conn)
            try:
                result["schemas"] = [s for s in insp.get_schema_names() if s.lower() not in SYSTEM_SCHEMAS]
            except Exception:
                result["schemas"] = []
            targets = list(schemas) if schemas else [insp.default_schema_name]
            wanted = {t.lower() for t in tables} if tables else None
            for schema in targets:
                try:
                    objs = [(t, "table") for t in insp.get_table_names(schema=schema)]
                    objs += [(v, "view") for v in insp.get_view_names(schema=schema)]
                except Exception as e:
                    conn.rollback()
                    result["warnings"].append(f"schema {schema!r}: {type(e).__name__}: {redact(e)[:200]}")
                    continue
                if wanted is not None:
                    objs = [o for o in objs if o[0].lower() in wanted]
                for name, typ in objs:
                    if len(result["tables"]) >= max_tables:
                        result["warnings"].append(f"stopped at {max_tables} objects; name the schemas or tables "
                                                  "that matter instead of cataloging everything")
                        break
                    entry = {"object": name, "schema": schema, "object_type": typ}
                    if level != "names":
                        try:
                            cols = insp.get_columns(name, schema=schema)
                        except Exception as e:
                            conn.rollback()
                            entry["error"] = f"{type(e).__name__}: {redact(e)[:200]}"
                            result["tables"].append(entry)
                            continue
                        entry["columns"] = {c["name"]: type_name(c["type"]) for c in cols}
                        entry["possibly_sensitive_columns"] = [c["name"] for c in cols if SENSITIVE_NAME.search(c["name"])]
                        if level == "stats":
                            entry.update(table_stats(conn, backend, schema, name, cols, typ, exact_counts, scan, scan_limit))
                    result["tables"].append(entry)
            conn.rollback()  # nothing to keep: never commit
    except ProbeError:
        raise
    except Exception as e:
        raise ProbeError(f"couldn't connect or read the catalog: {type(e).__name__}: {redact(e)[:300]}")
    finally:
        engine.dispose()
    if wanted is not None:
        found = {t["object"].lower() for t in result["tables"]}
        missing = sorted(wanted - found)
        if missing:
            result["warnings"].append(f"not found in {targets}: {missing}")
    return result


def type_name(t):
    try:
        return str(t)
    except Exception:
        return type(t).__name__


def main(argv=None):
    ap = argparse.ArgumentParser(description="Catalog a SQL database or warehouse read-only.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url-env", help="name of the environment variable that holds the SQLAlchemy URL (preferred)")
    src.add_argument("--url", help="a SQLAlchemy URL with no password in it, e.g. sqlite:///data/shop.db")
    ap.add_argument("--schema", action="append", help="schema or dataset to catalog (default: the default schema)")
    ap.add_argument("--table", action="append", help="only these tables or views")
    ap.add_argument("--names-only", action="store_true", help="list objects only, no columns or counts")
    ap.add_argument("--exact-counts", action="store_true", help="count rows exactly even on warehouses or big tables")
    ap.add_argument("--scan", action="store_true", help="read min/max of time columns even on warehouses or big tables")
    ap.add_argument("--scan-limit", type=int, default=5_000_000, help="largest table counted and scanned by default")
    ap.add_argument("--max-tables", type=int, default=200)
    ap.add_argument("--timeout", type=int, default=30, help="statement timeout in seconds, where supported")
    ap.add_argument("--aws-iam", action="store_true", help="log in to RDS or Aurora with an IAM token (needs boto3)")
    ap.add_argument("--aws-region")
    args = ap.parse_args(argv)
    try:
        u = resolve_url(args.url, args.url_env)
        result = catalog(u, args.schema, args.table, "names" if args.names_only else "stats", args.exact_counts,
                         args.scan, args.scan_limit, args.max_tables, args.timeout, args.aws_iam, args.aws_region)
    except ProbeError as e:
        print(json.dumps({"error": str(e)}, indent=1))
        return 2
    print(json.dumps(result, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
