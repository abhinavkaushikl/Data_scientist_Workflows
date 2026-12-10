#!/usr/bin/env python3
"""db-catalog: a read-only MCP server that catalogs any SQL database or warehouse.

Claude Code starts it from the plugin's .mcp.json (stdio transport). It needs only the
standard library to start. SQLAlchemy and the database's driver are loaded on the first
tool call, and the error says what to install if they're missing.

It uses the same engine as scripts/probe_sql.py, so the MCP route and the script route
give identical results and follow the same rules: read-only where the engine allows,
metadata-only row counts on warehouses, no cell values except checked date ranges.

Every tool takes the connection as url_env, the name of an environment variable that
holds a SQLAlchemy URL, so passwords stay out of tool calls and transcripts. The variable
must be set in the environment Claude Code was started from. A password-free url
(for example sqlite:///data/shop.db) is accepted too.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "scripts"))
import probe_sql  # noqa: E402

SERVER = {"name": "db-catalog", "version": "0.2.0"}
INSTRUCTIONS = (
    "Read-only catalog of SQL databases and warehouses (PostgreSQL, MySQL, SQL Server, Oracle, SQLite, "
    "Redshift, Snowflake, BigQuery, Databricks, Athena, DuckDB and more, through SQLAlchemy). Pass url_env, the "
    "name of an environment variable holding the connection URL; never put a password in a tool call. Start with "
    "list_tables, then describe_table or table_stats for the tables that matter. It returns structure, row counts "
    "and date ranges only, never data values.")

CONNECTION = {
    "url_env": {"type": "string", "description": "Name of the environment variable that holds the SQLAlchemy URL, "
                "for example DATABASE_URL. Preferred: it keeps passwords out of the conversation."},
    "url": {"type": "string", "description": "A SQLAlchemy URL with no password in it, for example "
            "sqlite:///data/shop.db or snowflake://me@acct/DB/SCHEMA?authenticator=externalbrowser. "
            "Refused if it contains a password."},
    "aws_iam": {"type": "boolean", "description": "Log in to RDS or Aurora (PostgreSQL or MySQL) with an IAM token "
                "from the current AWS profile instead of a password."},
    "aws_region": {"type": "string", "description": "AWS region for aws_iam; defaults to AWS_REGION."},
    "timeout_s": {"type": "integer", "description": "Statement timeout in seconds, where the engine supports it. "
                  "Default 30."},
}
SCHEMA = {"schema": {"type": "string", "description": "Schema or dataset. Default: the connection's default schema."}}
TABLE = {"table": {"type": "string", "description": "Table or view name."}}
COST = {
    "exact_count": {"type": "boolean", "description": "Count rows exactly even when that scans a warehouse or a "
                    "very large table. Default false: warehouses use catalog metadata."},
    "scan": {"type": "boolean", "description": "Read the min and max of time columns even when that scans a "
             "warehouse or a very large table. Default false."},
}
TOOLS = [
    ("list_tables", "List the schemas, tables and views in a database. The cheapest call: start here.",
     {**SCHEMA}, []),
    ("describe_table", "Columns and types of one table or view, and which column names suggest personal or "
     "location data. Reads no rows.", {**TABLE, **SCHEMA}, ["table"]),
    ("table_stats", "Row count (exact, or from catalog metadata on warehouses; the basis is stated) and the date "
     "range of each date or time column, for one table. Also returns its columns.",
     {**TABLE, **SCHEMA, **COST}, ["table"]),
    ("catalog", "Columns, row counts and date ranges for many tables at once, the same output as probe_sql.py. "
     "Name the schemas or tables that matter; it stops at max_tables.",
     {"schemas": {"type": "array", "items": {"type": "string"}, "description": "Schemas or datasets to catalog."},
      "tables": {"type": "array", "items": {"type": "string"}, "description": "Only these tables or views."},
      "exact_counts": COST["exact_count"], "scan": COST["scan"],
      "max_tables": {"type": "integer", "description": "Stop after this many objects. Default 200."}}, []),
]


def tool_list():
    return [{"name": name, "title": name.replace("_", " ").capitalize(), "description": desc,
             "inputSchema": {"type": "object", "properties": {**props, **CONNECTION}, "required": required},
             "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True,
                             "openWorldHint": True}}
            for name, desc, props, required in TOOLS]


def text(obj, error=False):
    return {"content": [{"type": "text", "text": json.dumps(obj, indent=1, default=str)}], "isError": error}


def call(name, a):
    if name not in {t[0] for t in TOOLS}:
        raise RpcError(-32602, f"unknown tool: {name}")
    try:
        u = probe_sql.resolve_url(a.get("url"), a.get("url_env"))
        opts = {"timeout": int(a.get("timeout_s") or 30), "aws_iam": bool(a.get("aws_iam")),
                "aws_region": a.get("aws_region")}
        schemas = [a["schema"]] if a.get("schema") else None
        if name in ("describe_table", "table_stats") and not a.get("table"):
            return text({"error": "give the table name."}, True)
        if name == "list_tables":
            r = probe_sql.catalog(u, schemas, level="names", **opts)
        elif name == "describe_table":
            r = probe_sql.catalog(u, schemas, [a["table"]], level="columns", **opts)
        elif name == "table_stats":
            r = probe_sql.catalog(u, schemas, [a["table"]], level="stats", exact_counts=bool(a.get("exact_count")),
                                  scan=bool(a.get("scan")), **opts)
        else:
            r = probe_sql.catalog(u, a.get("schemas") or None, a.get("tables") or None, level="stats",
                                  exact_counts=bool(a.get("exact_counts")), scan=bool(a.get("scan")),
                                  max_tables=int(a.get("max_tables") or 200), **opts)
        return text(r)
    except probe_sql.ProbeError as e:
        return text({"error": str(e)}, True)
    except Exception as e:  # never crash the server over one call
        return text({"error": f"{type(e).__name__}: {probe_sql.redact(e)[:300]}"}, True)


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def handle(method, params):
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": INSTRUCTIONS}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": tool_list()}
    if method == "tools/call":
        return call(params.get("name"), params.get("arguments") or {})
    raise RpcError(-32601, f"method not found: {method}")


def send(msg):
    sys.stdout.write(json.dumps(msg, default=str) + "\n")
    sys.stdout.flush()


def main():
    while True:
        line = sys.stdin.readline()
        if not line:
            return 0
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        if not isinstance(msg, dict) or "method" not in msg:
            continue  # a response or something else we don't need
        if "id" not in msg:
            continue  # a notification, for example notifications/initialized
        try:
            send({"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg["method"], msg.get("params") or {})})
        except RpcError as e:
            send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": e.code, "message": e.message}})
        except Exception as e:
            send({"jsonrpc": "2.0", "id": msg["id"],
                  "error": {"code": -32603, "message": f"{type(e).__name__}: {probe_sql.redact(e)[:200]}"}})


if __name__ == "__main__":
    sys.exit(main())
