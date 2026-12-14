#!/usr/bin/env python3
"""Tests for the Experimentation DAG guard (hooks/guard.py). No model calls.

    python3 test/guard-test.py

Each case feeds the guard one hook input, as Claude Code would, and checks its decision: allow (no output)
or deny. It runs in a temporary project holding a minimal experimentation root.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
PLUGIN = os.path.dirname(HERE)
GUARD = os.path.join(PLUGIN, "hooks", "guard.py")
BUILDER = os.path.join(PLUGIN, "scripts", "build_dag.py")
AGENT = "experimentation-dag-agent:experimentation-dag"


def decide(proj, tool, tin, agent=AGENT, cwd=None, force=False):
    inp = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tin, "cwd": cwd or proj}
    if agent:
        inp["agent_type"] = agent
    env = {**os.environ, "CLAUDE_PROJECT_DIR": proj}
    r = subprocess.run([sys.executable, GUARD] + (["--force"] if force else []), input=json.dumps(inp),
                       capture_output=True, text=True, env=env)
    if not r.stdout.strip():
        return "allow", ""
    o = json.loads(r.stdout)["hookSpecificOutput"]
    return o["permissionDecision"], o["permissionDecisionReason"]


def main():
    proj = tempfile.mkdtemp(prefix="dag-guard-")
    root = os.path.join(proj, "modelling & experimentation")
    for d in ("01_plan", "03_experiments", "06_reports"):
        os.makedirs(os.path.join(root, d))
    os.makedirs(os.path.join(proj, "data"))
    os.makedirs(os.path.join(proj, "notes"))
    # One file reached by two names, as /var and /private/var are on macOS.
    plugin_link = os.path.join(tempfile.mkdtemp(prefix="dag-guard-link-"), "plugin")
    os.symlink(PLUGIN, plugin_link)
    os.symlink(os.path.join(proj, "data"), os.path.join(proj, "notes", "data-link"))
    R = '"modelling & experimentation"'
    md = f"{root}/06_reports/model_comparison.md"
    cases = [
        # (name, tool, input, expected, extra)
        ("run the builder", "Bash", {"command": f'python3 "{BUILDER}" --root {R}'}, "allow", {}),
        ("run the builder with ${CLAUDE_PLUGIN_ROOT}", "Bash", {"command": 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/build_dag.py" --root ' + R}, "allow", {}),
        ("audit the summary", "Bash", {"command": f'python3 "{BUILDER}" --root {R} --audit "{md}"'}, "allow", {}),
        ("read the DAG digest", "Bash", {"command": f'python3 "{BUILDER}" --root {R} --digest'}, "allow", {}),
        ("read one family's digest", "Bash", {"command": f'python3 "{BUILDER}" --root {R} --digest --family random_forest'}, "allow", {}),
        ("a family name that is a path", "Bash", {"command": f'python3 "{BUILDER}" --digest --family ../../etc'}, "deny", {}),
        ("read a batch of families' digest", "Bash", {"command": f'python3 "{BUILDER}" --root {R} --digest --family baseline,logistic_regression'}, "allow", {}),
        ("a batch with a path in it", "Bash", {"command": f'python3 "{BUILDER}" --digest --family baseline,../../etc'}, "deny", {}),
        ("builder through a symlinked plugin path", "Bash", {"command": f'python3 "{plugin_link}/scripts/build_dag.py" --digest'}, "allow", {}),
        ("builder help", "Bash", {"command": f'python3 "{BUILDER}" --help'}, "allow", {}),
        ("ls the root", "Bash", {"command": f"ls -la {R}"}, "allow", {}),
        ("pwd", "Bash", {"command": "pwd"}, "allow", {}),
        ("read the registry", "Read", {"file_path": f"{root}/03_experiments/registry.jsonl"}, "allow", {}),
        ("read the plugin's contract", "Read", {"file_path": f"{PLUGIN}/reference/registry-contract.md"}, "allow", {}),
        ("read the plugin's contract through a symlinked path", "Read", {"file_path": f"{plugin_link}/reference/registry-contract.md"}, "allow", {}),
        ("glob the root", "Glob", {"pattern": "modelling & experimentation/**/*.json"}, "allow", {}),
        ("write the summary", "Write", {"file_path": md, "content": "# x"}, "allow", {}),
        ("write the summary by relative path", "Write", {"file_path": "modelling & experimentation/06_reports/model_comparison.md", "content": "# x"}, "allow", {}),
        ("write the feedback record", "Write", {"file_path": "modelling & experimentation/06_reports/human_feedback.json", "content": "{}"}, "allow", {}),
        ("write a feedback record outside an experimentation root", "Write", {"file_path": f"{proj}/notes/06_reports/human_feedback.json", "content": "{}"}, "deny", {}),
        ("write the feedback record into the registry", "Write", {"file_path": "modelling & experimentation/05_selection/human_feedback.json", "content": "{}"}, "deny", {}),
        ("write the DAG JSON by hand", "Write", {"file_path": f"{root}/06_reports/experimentation_dag.json", "content": "{}"}, "deny", {}),
        ("write the DAG HTML by hand", "Write", {"file_path": f"{root}/06_reports/experimentation_dag.html", "content": "<html>"}, "deny", {}),
        ("write into the registry", "Write", {"file_path": f"{root}/03_experiments/registry.jsonl", "content": ""}, "deny", {}),
        ("write the plan", "Write", {"file_path": f"{root}/01_plan/modelling_plan.json", "content": "{}"}, "deny", {}),
        ("write elsewhere in the project", "Write", {"file_path": f"{proj}/notes/summary.md", "content": "x"}, "deny", {}),
        ("write a summary in a folder that is not an experimentation root", "Write", {"file_path": f"{proj}/notes/06_reports/model_comparison.md", "content": "x"}, "deny", {}),
        ("write outside the project", "Write", {"file_path": "/tmp/model_comparison.md", "content": "x"}, "deny", {}),
        ("edit the registry", "Edit", {"file_path": f"{root}/03_experiments/registry.jsonl", "old_string": "a", "new_string": "b"}, "deny", {}),
        ("edit the summary", "Edit", {"file_path": md, "old_string": "a", "new_string": "b"}, "deny", {}),
        ("another python script", "Bash", {"command": "python3 train.py"}, "deny", {}),
        ("python -c", "Bash", {"command": 'python3 -c "import pickle"'}, "deny", {}),
        ("a builder copied elsewhere", "Bash", {"command": f"python3 {proj}/build_dag.py --root {R}"}, "deny", {}),
        ("builder with a custom template", "Bash", {"command": f'python3 "{BUILDER}" --root {R} --template /tmp/x.html'}, "deny", {}),
        ("audit of another file", "Bash", {"command": f'python3 "{BUILDER}" --root {R} --audit "{proj}/notes/x.md"'}, "deny", {}),
        ("builder on a root outside the project", "Bash", {"command": f'python3 "{BUILDER}" --root /etc'}, "deny", {}),
        ("chained command", "Bash", {"command": f'python3 "{BUILDER}" --root {R} && rm -rf {R}'}, "deny", {}),
        ("pipe", "Bash", {"command": f"ls {R} | head"}, "deny", {}),
        ("redirect", "Bash", {"command": f'python3 "{BUILDER}" --root {R} > out.json'}, "deny", {}),
        ("command substitution", "Bash", {"command": "ls $(pwd)"}, "deny", {}),
        ("backticks", "Bash", {"command": "ls `pwd`"}, "deny", {}),
        ("rm", "Bash", {"command": f"rm -rf {R}/06_reports"}, "deny", {}),
        ("cat", "Bash", {"command": f"cat {R}/03_experiments/registry.jsonl"}, "deny", {}),
        ("curl", "Bash", {"command": "curl https://example.com"}, "deny", {}),
        ("read the example data", "Read", {"file_path": f"{proj}/data/grocery_delivery.db"}, "deny", {}),
        ("read the answer key", "Read", {"file_path": f"{proj}/scripts/build_grocery_db.py"}, "deny", {}),
        ("read EDA findings", "Read", {"file_path": f"{proj}/eda/2026-12-11-x.json"}, "deny", {}),
        ("read the example data through a symlink in the project", "Read", {"file_path": f"{proj}/notes/data-link/grocery_delivery.db"}, "deny", {}),
        ("digest with a stray argument", "Bash", {"command": f'python3 "{BUILDER}" --digest --template /tmp/x.html'}, "deny", {}),
        ("read the results repository", "Read", {"file_path": f"{proj}/results/README.md"}, "deny", {}),
        ("ls the example data", "Bash", {"command": f"ls {proj}/data"}, "deny", {}),
        ("grep into the data folder", "Grep", {"pattern": "late", "path": f"{proj}/data"}, "deny", {}),
        ("glob the data folder", "Glob", {"pattern": "data/**"}, "deny", {}),
        ("read a secrets file", "Read", {"file_path": f"{proj}/.env"}, "deny", {}),
        ("read outside the project", "Read", {"file_path": "/etc/hosts"}, "deny", {}),
        ("web fetch", "WebFetch", {"url": "https://example.com", "prompt": "x"}, "deny", {}),
        ("an MCP tool", "mcp__db__query", {"sql": "select 1"}, "deny", {}),
        ("after cd into the root, the summary path still resolves", "Write", {"file_path": "06_reports/model_comparison.md", "content": "x"}, "allow", {"cwd": root}),
        ("after cd into the root, the registry is still protected", "Write", {"file_path": "03_experiments/registry.jsonl", "content": "x"}, "deny", {"cwd": root}),
        ("other agents are not affected", "Bash", {"command": "rm -rf /tmp/x"}, "allow", {"agent": "eda-investigation-agent:eda-investigator"}),
        ("the main session is not affected", "Write", {"file_path": f"{proj}/notes/x.md", "content": "x"}, "allow", {"agent": None}),
        ("the skill's --force applies the rules", "Write", {"file_path": f"{proj}/notes/x.md", "content": "x"}, "deny", {"agent": None, "force": True}),
        ("bare agent name also matches", "Bash", {"command": "python3 train.py"}, "deny", {"agent": "experimentation-dag"}),
    ]
    passed = failed = 0
    for name, tool, tin, want, extra in cases:
        got, why = decide(proj, tool, tin, agent=extra.get("agent", AGENT), cwd=extra.get("cwd"), force=extra.get("force", False))
        if got == want:
            passed += 1
            print(f"  ok    {name}")
        else:
            failed += 1
            print(f"  FAIL  {name}: wanted {want}, got {got}  {why}")
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
