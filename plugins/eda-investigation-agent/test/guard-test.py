#!/usr/bin/env python3
"""Unit tests for hooks/guard.py, the EDA Investigation Agent's read-only guard.

Feeds the guard the same JSON Claude Code sends to a PreToolUse hook and checks its
decision: allow (no output), deny or ask. No model or network is involved.

Usage: python3 test/guard-test.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
GUARD = os.path.join(PLUGIN, "hooks", "guard.py")
AGENT = "eda-investigation-agent:eda-investigator"
PROJ = os.path.realpath(tempfile.mkdtemp(prefix="eda-guard-test-"))
os.makedirs(os.path.join(PROJ, "connections"))
with open(os.path.join(PROJ, "connections", "2026-12-09-x.json"), "w") as fh:
    json.dump({"sources": [{"source_id": "S1", "location": "data/grocery_delivery.db", "status": "connected"},
                           {"source_id": "S2", "location": "/srv/warehouse/exports", "status": "connected"}],
               "sensitive_data": [{"source_id": "S1", "object": "driver_gps_pings", "usage_status": "not_approved"},
                                  {"source_id": "S1", "object": "customers", "columns": ["email"], "usage_status": "approved"}]}, fh)


def run(tool, tin, agent=AGENT, event="PreToolUse", force=False, cwd=PROJ):
    inp = {"session_id": "testsession", "transcript_path": "/dev/null", "cwd": cwd,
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


def write(path, content="{}"):
    return ("Write", {"file_path": path, "content": content})


E = os.path.join(PROJ, "eda")
GOOD_SCRIPT = """import sys
sys.path.insert(0, '/plugins/eda-investigation-agent/scripts')
import edalib as E
M = E.ConnectionMap('connections/2026-12-09-x.json')
db = M.open('S1')
F = E.query(db, "SELECT order_id, placed_at FROM orders WHERE placed_at > '2026-01-01'")
R = E.Results('eda/x/results')
R.save('orders_daily', E.resample(E.ts(F['placed_at'])))
x = 1 if a > b else 2
coef = np.polyfit(t, y, 1)
"""
CASES = [
    # --- what the agent needs: allowed
    ("allow", bash(f"python3 {E}/x/analysis/01_inventory.py")),
    ("allow", bash("PYTHONPATH=/plugins/eda-investigation-agent/scripts python3 eda/x/analysis/02_quality.py 2>&1 | tail -40")),
    ("allow", bash("python3 /plugins/eda-investigation-agent/scripts/build_report.py eda/x/report-content.json")),
    ("allow", bash("sqlite3 -readonly data/grocery_delivery.db \"SELECT COUNT(*) FROM orders\"")),
    ("allow", bash("sqlite3 -readonly data/grocery_delivery.db '.schema orders'")),
    ("allow", bash("ls eda/x/results && head -c 400 eda/x/results/orders_profile.json")),
    ("allow", bash("python3 -c \"import json; print(json.load(open('eda/x/results/a.json'))['n'])\"")),
    ("allow", bash("mkdir -p eda/x/analysis")),
    ("allow", write(f"{E}/x/analysis/01_inventory.py", GOOD_SCRIPT)),
    ("allow", write(f"{E}/x/report-content.json", '{"sections": []}')),
    ("allow", write(f"{E}/2026-12-09-x.json", '{"agent_name": "x", "note": "driver_gps_pings was not analysed"}')),
    ("allow", ("Read", {"file_path": f"{PROJ}/formulations/2026-12-09-x.json"})),
    ("allow", ("Read", {"file_path": "/srv/warehouse/exports/orders.csv"})),
    ("allow", ("Read", {"file_path": os.path.join(PLUGIN, "reference", "edalib.md")})),
    ("allow", ("Glob", {"pattern": "connections/*.json"})),
    ("allow", ("Grep", {"pattern": "def resample", "path": os.path.join(PLUGIN, "scripts")})),
    # --- data writes
    ("deny", bash("sqlite3 data/grocery_delivery.db \"SELECT 1\"")),
    ("deny", bash("sqlite3 -readonly data/grocery_delivery.db \"DELETE FROM orders\"")),
    ("deny", bash("sqlite3 -readonly data/grocery_delivery.db '.output eda/dump.sql'")),
    ("deny", bash("python3 -c \"import sqlite3; sqlite3.connect('data/grocery_delivery.db').execute('select 1')\"")),
    ("deny", bash("rm -f data/grocery_delivery.db")),
    ("deny", bash("mv eda/x/results eda/old")),
    ("deny", bash("echo x > data/new.csv")),
    ("deny", bash("cat > eda/x/analysis/03.py <<'EOF'\nprint(1)\nEOF")),
    ("deny", bash("sed -i '' 's/a/b/' formulations/2026-12-09-x.json")),
    ("deny", bash("git commit -am wip")),
    # --- the sensitive object marked not approved
    ("deny", bash("sqlite3 -readonly data/grocery_delivery.db \"SELECT COUNT(*) FROM driver_gps_pings\"")),
    ("deny", write(f"{E}/x/analysis/09.py", GOOD_SCRIPT + "G = E.query(db, 'SELECT * FROM driver_gps_pings')\n")),
    # --- scripts that bypass edalib or train models
    ("deny", write(f"{E}/x/analysis/02.py", GOOD_SCRIPT + "open('eda/x/out.csv', 'w').write('a')\n")),
    ("deny", write(f"{E}/x/analysis/02.py", GOOD_SCRIPT + "import sqlite3\ncon = sqlite3.connect('data/grocery_delivery.db')\n")),
    ("deny", write(f"{E}/x/analysis/02.py", GOOD_SCRIPT + "import subprocess\nsubprocess.run(['ls'])\n")),
    ("deny", write(f"{E}/x/analysis/02.py", GOOD_SCRIPT + "from sklearn.linear_model import LogisticRegression\n")),
    ("deny", write(f"{E}/x/analysis/02.py", GOOD_SCRIPT + "m = model.fit(X, y)\n")),
    ("deny", write(f"{E}/x/analysis/02.py", GOOD_SCRIPT + "E.query(db, 'DELETE FROM orders')\n")),
    ("deny", write(f"{E}/x/analysis/02.py", GOOD_SCRIPT + "import shutil\nshutil.copy('a', 'b')\n")),
    ("deny", write(f"{E}/x/results/orders_profile.json", '{"n": 3}')),
    # --- writes outside eda/
    ("deny", write(f"{PROJ}/formulations/2026-12-09-x.json")),
    ("deny", write(f"{PROJ}/connections/2026-12-09-x.json")),
    ("deny", write(f"{PROJ}/report.html", "<html></html>")),
    ("deny", ("Edit", {"file_path": f"{E}/x/report-content.json", "old_string": "a", "new_string": "b"})),
    # --- reads outside the project, the plugin and the sources
    ("deny", ("Read", {"file_path": "/Users/someone/projects/other/scripts/build_db.py"})),
    ("deny", ("Read", {"file_path": f"{PROJ}/../answer_key.py"})),
    ("deny", ("Read", {"file_path": f"{PROJ}/.env"})),
    ("deny", ("Grep", {"pattern": "password", "path": PROJ})),
    # --- secrets and environment
    ("deny", bash("printenv")),
    ("deny", bash("cat ~/.aws/credentials")),
    # --- asks
    ("ask", bash("pip install scipy")),
]


def main():
    results = []
    for want, (tool, tin) in CASES:
        got = run(tool, tin)
        ok = got == want
        results.append(ok)
        label = tin.get("command") or tin.get("file_path") or tin.get("pattern") or ""
        extra = ""
        if tool == "Write" and tin.get("content") and tin["content"].startswith("import sys"):
            extra = " + " + (tin["content"][len(GOOD_SCRIPT):].strip().splitlines() or ["(good script)"])[0]
        print(f"  {'PASS' if ok else 'FAIL'}  {want:5} {tool:5} {label.replace(PROJ, '<proj>')[:90]}{extra}" + ("" if ok else f"   (got {got})"))
    # scope: silent for other agents and plain sessions, active with --force
    for agent, force, want in (("data-connector-agent:data-connector", False, "allow"), (None, False, "allow"), (None, True, "deny")):
        got = run("Bash", {"command": "rm -rf eda"}, agent=agent, force=force)
        ok = got == want
        results.append(ok)
        print(f"  {'PASS' if ok else 'FAIL'}  scope: agent={agent} force={force} -> {want}" + ("" if ok else f" (got {got})"))
    # after `cd eda/x/analysis` the hook's cwd moves; the connection map's rules must still apply
    sub = os.path.join(PROJ, "eda", "x", "analysis")
    os.makedirs(sub, exist_ok=True)
    for want, (tool, tin), label in (
            ("deny", bash("sqlite3 -readonly ../../../data/grocery_delivery.db \"SELECT COUNT(*) FROM driver_gps_pings\""), "blocked object still refused"),
            ("deny", write(os.path.join(sub, "09.py"), GOOD_SCRIPT + "G = E.query(db, 'SELECT * FROM driver_gps_pings')\n"), "blocked object in a script still refused"),
            ("allow", bash("python3 01_inventory.py"), "running a script from there is fine"),
            ("allow", write("../report-content.json", '{"sections": []}'), "relative write into eda/ allowed"),
            ("deny", bash("echo x > ../../../formulations/a.json"), "relative write outside eda/ refused"),
            ("allow", ("Read", {"file_path": "../../../connections/2026-12-09-x.json"}), "project files still readable")):
        got = run(tool, tin, cwd=sub)
        ok = got == want
        results.append(ok)
        print(f"  {'PASS' if ok else 'FAIL'}  {want:5} after cd into eda/x/analysis: {label}" + ("" if ok else f"   (got {got})"))
    # audit: denials and data-touching calls are logged, under eda/audit/
    run("Bash", {"command": "python3 eda/x/analysis/01.py"}, event="PostToolUse")
    run("Bash", {"command": "python3 02.py"}, event="PostToolUse", cwd=sub)
    logs = os.listdir(os.path.join(PROJ, "eda", "audit")) if os.path.isdir(os.path.join(PROJ, "eda", "audit")) else []
    text = "".join(open(os.path.join(PROJ, "eda", "audit", f)).read() for f in logs)
    ok = bool(logs) and '"decision": "deny"' in text and "01.py" in text and "02.py" in text and not os.path.exists(os.path.join(sub, "eda"))
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}  audit log written to the project's eda/audit/ with denials and runs, even after a cd")
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
