#!/usr/bin/env python3
"""Tests for the database-agnostic catalog, both routes:
  - without MCP: scripts/probe_sql.py, run as a command;
  - with MCP:    mcp/db_catalog_server.py, spoken to over stdio like Claude Code does.

Builds the grocery database (test/fixtures/grocery/scripts/build_grocery_db.py) in a temporary
folder and checks both routes against it. They must find the same tables and exact row
counts, report only real date ranges, flag personal columns, enforce read-only, refuse
passwords without echoing them, and print no cell values. No model calls; needs SQLAlchemy.

Optional: TEST_DATABASE_URLS="PG_URL OTHER_URL" names environment variables holding URLs of
other databases (for example a PostgreSQL in Docker). Each gets the engine-agnostic checks
through both routes.

Usage: python3 test/probe-sql-test.py
"""
import glob
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
PROBE = os.path.join(PLUGIN, "scripts", "probe_sql.py")
SERVER = os.path.join(PLUGIN, "mcp", "db_catalog_server.py")
BUILDER = os.path.normpath(os.path.join(PLUGIN, "..", "..", "test", "fixtures", "grocery", "scripts", "build_grocery_db.py"))
results = []


def check(label, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail and not ok else ''}")


def probe(*args, env=None):
    r = subprocess.run([sys.executable, PROBE, *args], capture_output=True, text=True, timeout=300,
                       env={**os.environ, **(env or {})})
    try:
        return r.returncode, json.loads(r.stdout), r.stdout + r.stderr
    except ValueError:
        return r.returncode, {}, r.stdout + r.stderr


class Server:
    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env={**os.environ, **env})
        self.n, self.raw = 0, []

    def request(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        self.raw.append(line)
        return json.loads(line)

    def notify(self, method):
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.p.stdin.flush()

    def tool(self, name, **args):
        r = self.request("tools/call", {"name": name, "arguments": args})
        if "result" not in r:
            return r, None
        return r["result"], json.loads(r["result"]["content"][0]["text"])

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def by_name(result):
    return {t["object"]: t for t in result.get("tables", [])}


def all_times_are_dates(result):
    sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
    from probe_files import parse_time
    bad = [(t["object"], c["column"]) for t in result.get("tables", []) for c in t.get("time_columns", [])
           if not (parse_time(str(c["min"])) and parse_time(str(c["max"])))]
    return bad


def grocery_checks(db):
    url = f"sqlite:///{db}"
    con = sqlite3.connect(db)
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    counts = {n: con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    placed = con.execute("SELECT MIN(placed_at), MAX(placed_at) FROM orders").fetchone()
    emails = [r[0] for r in con.execute("SELECT email FROM customers ORDER BY RANDOM() LIMIT 40")]
    people = [r[0] for r in con.execute("SELECT full_name FROM drivers")]
    con.close()
    before = sha(db)

    print("Without MCP: probe_sql.py")
    code, out, text = probe("--url", url)
    t = by_name(out)
    check("runs and returns JSON", code == 0 and t, text[-300:])
    check("dialect is sqlite and read-only is enforced", out.get("source", {}).get("dialect") == "sqlite"
          and out.get("read_only") == {"enforced_by": "file opened read-only", "verified": True}, out.get("read_only"))
    check(f"finds all {len(names)} tables", sorted(t) == names, sorted(set(names) ^ set(t)))
    wrong = {n: (t.get(n, {}).get("row_count"), counts[n]) for n in names if t.get(n, {}).get("row_count") != counts[n]}
    check("row counts are exact", not wrong and all(x["row_count_basis"] == "exact" for x in t.values()), wrong)
    pa = next((c for c in t.get("orders", {}).get("time_columns", []) if c["column"] == "placed_at"), {})
    check("orders.placed_at range matches the data", (pa.get("min"), pa.get("max")) == placed, pa)
    check("every reported time range holds real dates", not all_times_are_dates(out), all_times_are_dates(out))
    canc = t.get("cancellations", {})
    check("cancelled_by is named but its values are not printed",
          "cancelled_by" not in [c["column"] for c in canc.get("time_columns", [])]
          and canc.get("time_like_names_without_dates") == ["cancelled_by"] and '"customer"' not in text, canc)
    sens = set(t.get("customers", {}).get("possibly_sensitive_columns", []))
    check("personal columns are flagged", {"full_name", "email", "phone", "postcode"} <= sens
          and {"latitude", "longitude"} <= set(t.get("driver_gps_pings", {}).get("possibly_sensitive_columns", [])), sens)
    leaked = [v for v in emails + people if v in text]
    check("no customer or driver values in the output", not leaked, leaked[:3])
    code2, out2, _ = probe("--url", url, "--table", "orders", "--table", "DRIVERS")
    check("--table filters, case-insensitively", code2 == 0 and sorted(by_name(out2)) == ["drivers", "orders"], sorted(by_name(out2)))
    code3, out3, text3 = probe("--url", "postgresql://analyst:s3cretpw@db.example.com/shop")
    check("a URL with a password is refused and not echoed", code3 == 2 and "password" in out3.get("error", "")
          and "s3cretpw" not in text3, text3[-200:])
    code4, out4, _ = probe("--url-env", "NO_SUCH_VARIABLE_XYZ")
    check("a missing environment variable is reported", code4 == 2 and "NO_SUCH_VARIABLE_XYZ" in out4.get("error", ""))
    code5, out5, text5 = probe("--url-env", "GROCERY_URL_WITH_TOKEN", "--names-only",
                               env={"GROCERY_URL_WITH_TOKEN": url + "?token=abc123secret"})
    check("secrets in URL options are masked", code5 == 0 and "abc123secret" not in text5
          and "token=***" in out5.get("source", {}).get("url", ""), text5[-200:])

    sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
    import probe_sql
    import sqlalchemy as sa
    engine, _ = probe_sql.open_engine(probe_sql.resolve_url(url))
    try:
        with engine.connect() as conn:
            conn.execute(sa.text("CREATE TABLE should_fail (a INTEGER)"))
        refused = False
    except Exception as e:
        refused = "readonly" in str(e).lower() or "read-only" in str(e).lower()
    finally:
        engine.dispose()
    check("a write through the probe's connection is refused", refused)

    print("With MCP: db_catalog_server.py")
    srv = Server({"GROCERY_DB_URL": url})
    init = srv.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "probe-sql-test", "version": "1"}})
    srv.notify("notifications/initialized")
    check("initialize: server named db-catalog, protocol version echoed",
          init.get("result", {}).get("serverInfo", {}).get("name") == "db-catalog"
          and init["result"].get("protocolVersion") == "2025-06-18", init)
    tools = srv.request("tools/list").get("result", {}).get("tools", [])
    check("four tools, all marked read-only, all taking url_env",
          sorted(x["name"] for x in tools) == ["catalog", "describe_table", "list_tables", "table_stats"]
          and all(x["annotations"]["readOnlyHint"] and "url_env" in x["inputSchema"]["properties"] for x in tools),
          [x["name"] for x in tools])
    _, lt = srv.tool("list_tables", url_env="GROCERY_DB_URL")
    check("list_tables finds every table", sorted(x["object"] for x in (lt or {}).get("tables", [])) == names)
    _, dt_ = srv.tool("describe_table", url_env="GROCERY_DB_URL", table="customers")
    cust = by_name(dt_ or {}).get("customers", {})
    check("describe_table gives columns and flags personal ones, without counting rows",
          "email" in cust.get("columns", {}) and "email" in cust.get("possibly_sensitive_columns", [])
          and "row_count" not in cust, cust)
    _, ts = srv.tool("table_stats", url_env="GROCERY_DB_URL", table="orders")
    o = by_name(ts or {}).get("orders", {})
    check("table_stats counts orders and finds placed_at", o.get("row_count") == counts["orders"]
          and any(c["column"] == "placed_at" for c in o.get("time_columns", [])), o.get("row_count"))
    _, cat = srv.tool("catalog", url_env="GROCERY_DB_URL")
    strip = lambda r: {n: (x.get("row_count"), x.get("time_columns"), x.get("possibly_sensitive_columns"))
                       for n, x in by_name(r or {}).items()}
    check("catalog matches the script route exactly", strip(cat) == strip(out))
    res, err = srv.tool("table_stats", url="mysql://analyst:hunter22pw@db.example.com/shop", table="orders")
    check("a URL with a password is refused and not echoed", res and res.get("isError")
          and "hunter22pw" not in json.dumps(res), res)
    res, err = srv.tool("list_tables", url_env="NOT_SET_ANYWHERE_XYZ")
    check("an unset url_env is reported as a tool error", res and res.get("isError")
          and "NOT_SET_ANYWHERE_XYZ" in (err or {}).get("error", ""))
    bad = srv.request("tools/call", {"name": "drop_table", "arguments": {}})
    check("an unknown tool is a protocol error", "error" in bad)
    srv.close()
    check("the server writes only JSON-RPC lines", all(json.loads(x).get("jsonrpc") == "2.0" for x in srv.raw))
    check("the database file is unchanged", sha(db) == before)


def other_database_checks(var):
    print(f"Other database: ${var}")
    code, out, text = probe("--url-env", var)
    check("probe_sql.py connects and catalogs", code == 0 and out.get("tables"), text[-300:])
    check("read-only enforcement is reported", "enforced_by" in out.get("read_only", {}), out.get("read_only"))
    check("every reported time range holds real dates", not all_times_are_dates(out), all_times_are_dates(out))
    srv = Server({})
    srv.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}})
    _, cat = srv.tool("catalog", url_env=var)
    srv.close()
    same = {n: x.get("row_count") for n, x in by_name(cat or {}).items()} == {n: x.get("row_count") for n, x in by_name(out).items()}
    check("the MCP route returns the same catalog", same)
    print(f"    {out.get('source', {}).get('dialect')}: {len(out.get('tables', []))} objects, read_only={out.get('read_only')}")


def main():
    try:
        import sqlalchemy  # noqa: F401
    except ImportError:
        print("SKIP: SQLAlchemy is not installed (pip install sqlalchemy).")
        return 0
    if not os.path.exists(BUILDER):
        print(f"SKIP: the grocery database builder isn't at {BUILDER}.")
        return 0
    tmp = tempfile.mkdtemp(prefix="probe-sql-test-")
    db = os.path.join(tmp, "grocery.db")
    subprocess.run([sys.executable, BUILDER, db], check=True, capture_output=True)
    grocery_checks(db)
    for var in os.environ.get("TEST_DATABASE_URLS", "").split():
        other_database_checks(var)
    for f in glob.glob(os.path.join(tmp, "*")):
        os.remove(f)
    os.rmdir(tmp)
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
