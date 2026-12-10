#!/usr/bin/env python3
"""Unit tests for hooks/guard.py, the Data Connector Agent's read-only guard.

Feeds the guard the same JSON Claude Code sends to a PreToolUse hook and checks
its decision: allow (no output), deny or ask. No model or network is involved.

Usage: python3 test/guard-test.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(os.path.dirname(HERE), "hooks", "guard.py")
AGENT = "data-connector-agent:data-connector"
PROJ = tempfile.mkdtemp(prefix="guard-test-")


def run(tool, tin, agent=AGENT, event="PreToolUse", force=False):
    inp = {"session_id": "testsession", "transcript_path": "/dev/null", "cwd": PROJ,
           "hook_event_name": event, "tool_name": tool, "tool_input": tin}
    if agent:
        inp["agent_type"] = agent
    args = [sys.executable, GUARD] + (["--force"] if force else [])
    r = subprocess.run(args, input=json.dumps(inp), capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        return "error:" + r.stderr.strip()[-200:]
    if not r.stdout.strip():
        return "allow"
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"]


def bash(cmd):
    return ("Bash", {"command": cmd})


C = os.path.join(PROJ, "connections")
CASES = [
    # --- reads the connector needs: allowed
    ("allow", bash("ls -la data/")),
    ("allow", bash("python3 /plugins/data-connector-agent/scripts/probe_files.py data/orders.csv")),
    ("allow", bash("psql \"$DATABASE_URL\" -c \"select count(*) from orders where placed_at > '2026-01-01'\"")),
    ("allow", bash("python3 - <<'EOF'\nimport sqlite3\nx = 1 if a > b else 2\nprint(s.replace('a', 'b'))\ndf = df.rename(columns={'a': 'b'})\nEOF")),
    ("allow", bash("aws s3 ls s3://bucket/prefix/ --profile prod")),
    ("allow", bash("aws s3 cp s3://bucket/k.csv - --profile prod | head -n 5")),
    ("allow", bash("mkdir -p /tmp/dc && aws s3 cp s3://bucket/k.parquet /tmp/dc/")),
    ("allow", bash("gsutil ls -l gs://bucket/orders/")),
    ("allow", bash("gcloud storage ls gs://bucket/")),
    ("allow", bash("az account set --subscription abc && az storage blob list --container-name raw --account-name acct")),
    ("allow", bash("curl -s -H \"Authorization: Bearer $API_TOKEN\" 'https://api.example.com/v1/orders?limit=1'")),
    ("allow", bash("test -n \"$PGPASSWORD\" && echo set")),
    ("allow", bash("head -n 3 data/orders.csv 2>/dev/null")),
    ("allow", bash("duckdb -c \"DESCRIBE SELECT * FROM 'data/events.parquet'\"")),
    ("allow", bash("sqlite3 -readonly data/ops.db '.tables'")),
    ("allow", bash("bq ls myproject:ops")),
    ("allow", bash("bq query --use_legacy_sql=false 'SELECT COUNT(*) FROM `p.d.orders`'")),
    ("allow", bash("psql -h db -c 'EXPLAIN ANALYZE SELECT 1'")),
    ("allow", bash("PGPASSWORD=\"$PGPASSWORD\" psql -h host -c 'select 1'")),
    ("allow", bash("git status")),
    ("allow", bash("wc -l data/*.csv > /dev/null; echo done")),
    ("allow", bash(f"python3 probe.py data > {C}/scratch.json")),
    ("allow", ("Read", {"file_path": f"{PROJ}/data/orders.csv"})),
    ("allow", ("Read", {"file_path": f"{PROJ}/.env.example"})),
    ("allow", ("Write", {"file_path": f"{C}/2026-12-09-grocery.json", "content": "{\"credentials\": {\"env_vars\": [\"PGPASSWORD\"]}}"})),
    ("allow", ("mcp__postgres__query", {"sql": "select table_name from information_schema.columns"})),
    ("allow", ("mcp__toolbox__list_tables", {"schema": "public"})),
    # --- the database-agnostic catalog: script route and bundled MCP route
    ("allow", bash("python3 /plugins/data-connector-agent/scripts/probe_sql.py --url-env DATABASE_URL --schema public")),
    ("allow", bash("python3 /plugins/data-connector-agent/scripts/probe_sql.py --url sqlite:///data/grocery_delivery.db")),
    ("allow", bash("python3 /plugins/data-connector-agent/scripts/probe_sql.py --url-env RDS_URL --aws-iam --aws-region eu-west-2")),
    ("deny", bash("python3 /plugins/data-connector-agent/scripts/probe_sql.py --url postgresql://analyst:s3cretpw@db.internal/shop")),
    ("allow", ("mcp__plugin_data-connector-agent_db-catalog__list_tables", {"url_env": "DATABASE_URL"})),
    ("allow", ("mcp__plugin_data-connector-agent_db-catalog__table_stats", {"url_env": "DATABASE_URL", "table": "orders", "schema": "public"})),
    ("allow", ("mcp__plugin_data-connector-agent_db-catalog__catalog", {"url": "sqlite:///data/grocery_delivery.db"})),
    ("deny", ("mcp__plugin_data-connector-agent_db-catalog__describe_table", {"url": "snowflake://me:hunter22pw@acct/DB/PUBLIC", "table": "orders"})),
    # --- secrets: denied
    ("deny", bash("cat .env")),
    ("deny", bash("cat ~/.aws/credentials")),
    ("deny", bash("printenv")),
    ("deny", bash("env | grep PG")),
    ("deny", bash("echo $PGPASSWORD")),
    ("deny", bash("psql postgres://user:hunter2@host/db -c 'select 1'")),
    ("deny", bash("PGPASSWORD=hunter2 psql -h host")),
    ("deny", bash("PGPASSWORD=\"hunter22\" psql -h host")),
    ("deny", bash("curl -H 'Authorization: Bearer abcdefghijklmnop12345' https://api.example.com")),
    ("deny", bash("mysql -pSecret123 -e 'select 1'")),
    ("deny", ("Read", {"file_path": f"{PROJ}/.env"})),
    ("deny", ("Read", {"file_path": "/Users/x/.ssh/id_rsa"})),
    ("deny", ("Grep", {"pattern": "password", "path": PROJ})),
    ("deny", ("Write", {"file_path": f"{C}/x.json", "content": "{\"password\": \"hunter2xx\"}"})),
    ("deny", ("mcp__fs__read_file", {"path": "/proj/.env"})),
    # --- writes to data: denied
    ("deny", bash("psql -c \"DELETE FROM orders\"")),
    ("deny", bash("psql -c 'drop table orders'")),
    ("deny", bash("sqlite3 data/ops.db \"UPDATE drivers SET name='x'\"")),
    ("deny", bash("duckdb -c \"COPY (SELECT * FROM t) TO 'out.parquet'\"")),
    ("deny", bash("bq rm -t p:d.t")),
    ("deny", bash("aws s3 rm s3://bucket/k")),
    ("deny", bash("aws s3 cp local.csv s3://bucket/k.csv")),
    ("deny", bash("aws s3 cp s3://bucket/k.csv data/k.csv")),
    ("deny", bash("gsutil rm gs://bucket/x")),
    ("deny", bash("curl -X DELETE https://api.example.com/v1/orders/1")),
    ("deny", ("mcp__postgres__query", {"sql": "insert into t values (1)"})),
    ("deny", ("mcp__db__write_query", {"query": "select 1"})),
    ("deny", ("mcp__http__fetch", {"url": "https://api.example.com/x", "method": "DELETE"})),
    # --- destructive shell: denied
    ("deny", bash("rm -rf data")),
    ("deny", bash("mv data/a.csv data/b.csv")),
    ("deny", bash("python3 -c \"import os; os.remove('data/a.csv')\"")),
    ("deny", bash("python3 -c \"import pandas as pd; pd.read_csv('a.csv').to_csv('data/out.csv')\"")),
    ("deny", bash("echo hi > data/notes.txt")),
    ("deny", bash("sed -i 's/a/b/' data/x.csv")),
    ("deny", bash("find data -name '*.tmp' -delete")),
    ("deny", bash("git push origin main")),
    ("deny", ("Write", {"file_path": f"{PROJ}/notes.md", "content": "hello"})),
    ("deny", ("Edit", {"file_path": f"{C}/x.json", "old_string": "a", "new_string": "b"})),
    # --- confirm first: ask
    ("ask", bash("pip install duckdb")),
    ("ask", bash("curl -s -X POST https://api.example.com/search -d '{\"q\": 1}'")),
    ("ask", ("mcp__http__fetch", {"url": "https://api.example.com/search", "method": "POST"})),
]


def main():
    fails = 0
    for want, (tool, tin) in CASES:
        got = run(tool, tin)
        ok = got == want
        fails += not ok
        label = tin.get("command") or tin.get("file_path") or tin.get("sql") or tin.get("path") or json.dumps(tin)
        print(f"  {'PASS' if ok else 'FAIL'}  {want:5} {tool:22} {label.splitlines()[0][:90]}" + ("" if ok else f"   (got {got})"))
    # scoping: outside the connector the guard does nothing
    for agent, force, want in [(None, False, "allow"), ("general-purpose", False, "allow"),
                               ("data-connector", False, "deny"), (None, True, "deny")]:
        got = run("Bash", {"command": "rm -rf data"}, agent=agent, force=force)
        ok = got == want
        fails += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  scope agent={agent} force={force}: {want}" + ("" if ok else f" (got {got})"))
    # audit log: PostToolUse writes a redacted line
    run("Bash", {"command": "psql postgres://u:hunter2@h/db -c 'select 1'"}, event="PostToolUse")
    logs = [os.path.join(C, "audit", f) for f in os.listdir(os.path.join(C, "audit"))]
    text = "".join(open(f).read() for f in logs)
    ok = "PostToolUse" in text and "hunter2" not in text and "***@" in text
    fails += not ok
    print(f"  {'PASS' if ok else 'FAIL'}  audit log written and redacted")
    total = len(CASES) + 5
    print(f"\n{total - fails}/{total} guard checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
