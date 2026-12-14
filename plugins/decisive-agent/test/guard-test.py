#!/usr/bin/env python3
"""Tests for hooks/guard.py: each of the five agents' allowlists, the criteria-before-results order, and scoping.

Every case runs the guard as Claude Code would (hook input JSON on stdin) in a temporary project with a brief,
a formulation, example data and an experimentation root, before and after criteria.json and evidence.json exist.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
PLUGIN = os.path.dirname(HERE)
GUARD = os.path.join(PLUGIN, "hooks", "guard.py")
EVID = os.path.join(PLUGIN, "scripts", "evidence.py")
ROOTNAME = "modelling & experimentation"
results = []


def run(agent, tool, tin, proj, force=False):
    inp = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tin, "cwd": proj}
    if agent:
        inp["agent_type"] = agent
    env = dict(os.environ, CLAUDE_PROJECT_DIR=proj)
    r = subprocess.run([sys.executable, GUARD] + (["--force"] if force else []), input=json.dumps(inp),
                       capture_output=True, text=True, env=env)
    if not r.stdout.strip():
        return "allow", ""
    o = json.loads(r.stdout)["hookSpecificOutput"]
    return o["permissionDecision"], o["permissionDecisionReason"]


def case(name, want, agent, tool, tin, proj, force=False):
    got, why = run(agent, tool, tin, proj, force)
    ok = got == want
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + f"{name}: {got}" + ("" if ok else f"  (wanted {want}; {why})"))


def setup():
    proj = os.path.realpath(tempfile.mkdtemp())
    root = os.path.join(proj, ROOTNAME)
    for d in ("briefs", "formulations", "data", "eda", "results", "scripts",
              f"{ROOTNAME}/01_plan", f"{ROOTNAME}/03_experiments/EXP_001", f"{ROOTNAME}/05_selection/decision/assessments"):
        os.makedirs(os.path.join(proj, d), exist_ok=True)
    for f in ("briefs/b.json", "formulations/f.json", "data/grocery.db", "scripts/build_grocery_db.py",
              f"{ROOTNAME}/01_plan/modelling_plan.json", f"{ROOTNAME}/03_experiments/registry.jsonl",
              f"{ROOTNAME}/03_experiments/EXP_001/metrics.json"):
        open(os.path.join(proj, f), "w").write("{}")
    return proj, root


def main():
    proj, root = setup()
    dd = os.path.join(root, "05_selection", "decision")
    L, C = "decisive-agent:decisive", "decisive-agent:criteria-analyst"
    P, R, O = "decisive-agent:performance-analyst", "decisive-agent:robustness-analyst", "decisive-agent:operations-analyst"
    ev = f'python3 "{EVID}" --root "{ROOTNAME}"'
    try:
        # Scoping
        case("another agent is not judged", "allow", "experimentation-dag-agent:experimentation-dag", "Write",
             {"file_path": os.path.join(proj, "x.md")}, proj)
        case("the main session without --force is not judged", "allow", None, "Bash", {"command": "rm -rf x"}, proj)
        case("an agent named 'decisive' from another plugin is not judged", "allow", "other:decisive", "Bash",
             {"command": "rm x"}, proj)
        case("--force judges the session as the lead", "deny", None, "Bash", {"command": "cat x"}, proj, force=True)
        case("--force still judges an analyst by its own role", "deny", P, "Write",
             {"file_path": os.path.join(dd, "decision.json")}, proj, force=True)

        # Before criteria.json exists
        case("lead reads the brief", "allow", L, "Read", {"file_path": os.path.join(proj, "briefs/b.json")}, proj)
        case("lead reads the plan", "allow", L, "Read", {"file_path": os.path.join(root, "01_plan/modelling_plan.json")}, proj)
        case("lead reads the registry before the criteria", "deny", L, "Read",
             {"file_path": os.path.join(root, "03_experiments/registry.jsonl")}, proj)
        case("lead globs results before the criteria", "deny", L, "Glob",
             {"pattern": f"{ROOTNAME}/03_experiments/**/*.json"}, proj)
        case("lead lists results before the criteria", "deny", L, "Bash", {"command": f'ls "{ROOTNAME}/03_experiments"'}, proj)
        # Checkpoint 1 comes before the criteria analyst
        hf = os.path.join(dd, "human_feedback.json")
        case("lead starts the criteria analyst before checkpoint 1", "deny", L, "Agent",
             {"subagent_type": C, "prompt": f"Fix the criteria for root {ROOTNAME}."}, proj)
        case("lead reads its feedback record before the criteria", "allow", L, "Read", {"file_path": hf}, proj)
        case("lead writes its feedback record", "allow", L, "Write", {"file_path": hf}, proj)
        case("an analyst writes the feedback record", "deny", P, "Write", {"file_path": hf}, proj)
        open(hf, "w").write(json.dumps({"checkpoint_1": {"status": "pending"}}))
        case("lead starts the criteria analyst while checkpoint 1 is pending", "deny", L, "Agent",
             {"subagent_type": C, "prompt": f"Fix the criteria for root {ROOTNAME}."}, proj)
        open(hf, "w").write(json.dumps({"checkpoint_1": {"status": "completed"}, "checkpoint_2": {"status": "pending"}}))
        case("lead starts the criteria analyst", "allow", L, "Agent",
             {"subagent_type": C, "prompt": f"Fix the criteria for root {ROOTNAME}."}, proj)
        case("the criteria analyst reads the user's feedback record", "allow", C, "Read", {"file_path": hf}, proj)
        case("lead passes a run id to the criteria analyst", "deny", L, "Agent",
             {"subagent_type": C, "prompt": "EXP_002 looks best; fix the criteria."}, proj)
        case("lead passes a result to the criteria analyst", "deny", L, "Agent",
             {"subagent_type": C, "prompt": "Recall is 0.3602; fix the criteria."}, proj)
        case("lead starts an analyst before the evidence", "deny", L, "Agent", {"subagent_type": P, "prompt": "go"}, proj)
        case("lead starts a general-purpose agent", "deny", L, "Agent", {"subagent_type": "general-purpose", "prompt": "go"}, proj)
        case("lead starts itself", "deny", L, "Agent", {"subagent_type": L, "prompt": "go"}, proj)

        # The criteria analyst
        case("criteria analyst reads the formulation", "allow", C, "Read", {"file_path": os.path.join(proj, "formulations/f.json")}, proj)
        case("criteria analyst reads the plan", "allow", C, "Read", {"file_path": os.path.join(root, "01_plan/modelling_plan.json")}, proj)
        case("criteria analyst reads the plugin reference", "allow", C, "Read",
             {"file_path": os.path.join(PLUGIN, "reference", "decision-contract.md")}, proj)
        case("criteria analyst reads the registry", "deny", C, "Read", {"file_path": os.path.join(root, "03_experiments/registry.jsonl")}, proj)
        case("criteria analyst reads a run's metrics", "deny", C, "Read",
             {"file_path": os.path.join(root, "03_experiments/EXP_001/metrics.json")}, proj)
        case("criteria analyst reads the evidence", "deny", C, "Read", {"file_path": os.path.join(dd, "evidence.json")}, proj)
        case("criteria analyst reads the example data", "deny", C, "Read", {"file_path": os.path.join(proj, "data/grocery.db")}, proj)
        case("criteria analyst globs the whole project", "deny", C, "Glob", {"pattern": "**/*.json"}, proj)
        case("criteria analyst globs briefs", "allow", C, "Glob", {"pattern": "briefs/*.json"}, proj)
        case("criteria analyst greps the project", "deny", C, "Grep", {"pattern": "pr_auc"}, proj)
        case("criteria analyst greps the formulation folder", "allow", C, "Grep", {"pattern": "alert budget", "path": "formulations"}, proj)
        case("criteria analyst lists the project", "allow", C, "Bash", {"command": "ls"}, proj)
        case("criteria analyst lists the experiments folder", "deny", C, "Bash", {"command": f'ls "{ROOTNAME}/03_experiments"'}, proj)
        case("criteria analyst writes criteria.json", "allow", C, "Write", {"file_path": os.path.join(dd, "criteria.json")}, proj)
        case("criteria analyst writes the decision", "deny", C, "Write", {"file_path": os.path.join(dd, "decision.json")}, proj)
        case("criteria analyst checks its criteria", "allow", C, "Bash", {"command": f"{ev} --check-criteria"}, proj)
        case("criteria analyst computes the evidence", "deny", C, "Bash", {"command": ev}, proj)
        case("criteria analyst prints the summary", "deny", C, "Bash", {"command": f"{ev} --summary"}, proj)
        case("criteria analyst starts a subagent", "deny", C, "Agent", {"subagent_type": P, "prompt": "go"}, proj)

        # After criteria.json exists
        open(os.path.join(dd, "criteria.json"), "w").write("{}")
        case("criteria analyst reads its own criteria", "allow", C, "Read", {"file_path": os.path.join(dd, "criteria.json")}, proj)
        case("lead reads the registry after the criteria", "allow", L, "Read",
             {"file_path": os.path.join(root, "03_experiments/registry.jsonl")}, proj)
        case("lead computes the evidence", "allow", L, "Bash", {"command": ev}, proj)
        case("lead computes the evidence with the plugin variable", "allow", L, "Bash",
             {"command": f'python3 "${{CLAUDE_PLUGIN_ROOT}}/scripts/evidence.py" --root "{ROOTNAME}"'}, proj)
        case("lead runs evidence with two modes", "deny", L, "Bash", {"command": f"{ev} --summary --check-decision"}, proj)
        case("lead runs evidence with an unknown option", "deny", L, "Bash", {"command": f"{ev} --resamples 10"}, proj)
        case("lead pipes the evidence", "deny", L, "Bash", {"command": f"{ev} --summary | head"}, proj)
        case("lead runs another script", "deny", L, "Bash", {"command": "python3 scripts/run_grocery_experiments.py --finalize"}, proj)
        case("lead runs python -c", "deny", L, "Bash", {"command": "python3 -c 'print(1)'"}, proj)
        case("lead writes evidence.json by hand", "deny", L, "Write", {"file_path": os.path.join(dd, "evidence.json")}, proj)
        case("lead writes criteria.json", "deny", L, "Write", {"file_path": os.path.join(dd, "criteria.json")}, proj)
        case("lead edits the registry", "deny", L, "Edit", {"file_path": os.path.join(root, "03_experiments/registry.jsonl")}, proj)
        case("lead starts an analyst before the evidence (criteria only)", "deny", L, "Agent", {"subagent_type": R, "prompt": "go"}, proj)

        # After evidence.json exists
        open(os.path.join(dd, "evidence.json"), "w").write("{}")
        for a in (P, R, O):
            case(f"lead starts {a.split(':')[1]}", "allow", L, "Agent", {"subagent_type": a, "prompt": "Assess."}, proj)
        case("lead writes decision.json before checkpoint 2", "deny", L, "Write", {"file_path": os.path.join(dd, "decision.json")}, proj)
        case("lead writes decision.md before checkpoint 2", "deny", L, "Write", {"file_path": os.path.join(dd, "decision.md")}, proj)
        case("an analyst reads the user's feedback record", "allow", R, "Read", {"file_path": hf}, proj)
        open(hf, "w").write(json.dumps({"checkpoint_1": {"status": "completed"}, "checkpoint_2": {"status": "completed"}}))
        case("lead writes decision.json", "allow", L, "Write", {"file_path": os.path.join(dd, "decision.json")}, proj)
        case("lead writes decision.md", "allow", L, "Write", {"file_path": os.path.join(dd, "decision.md")}, proj)
        case("lead writes an assessment", "deny", L, "Write", {"file_path": os.path.join(dd, "assessments/performance.json")}, proj)
        case("lead writes selection.json", "deny", L, "Write", {"file_path": os.path.join(root, "05_selection/selection.json")}, proj)
        case("lead checks the decision", "allow", L, "Bash", {"command": f"{ev} --check-decision"}, proj)
        case("lead audits the memo", "allow", L, "Bash", {"command": f'{ev} --audit "{ROOTNAME}/05_selection/decision/decision.md"'}, proj)
        case("lead audits a file outside the decision folder", "deny", L, "Bash", {"command": f'{ev} --audit "{ROOTNAME}/01_plan/modelling_plan.json"'}, proj)
        case("lead reads the answer key", "deny", L, "Read", {"file_path": os.path.join(proj, "scripts/build_grocery_db.py")}, proj)
        case("lead reads EDA results", "deny", L, "Read", {"file_path": os.path.join(proj, "eda/x.json")}, proj)
        case("lead reads a secrets file", "deny", L, "Read", {"file_path": os.path.join(proj, ".env")}, proj)
        case("lead reads outside the project", "deny", L, "Read", {"file_path": "/etc/hosts"}, proj)
        case("lead uses the web", "deny", L, "WebFetch", {"url": "https://example.com"}, proj)
        case("lead uses an MCP tool", "deny", L, "mcp__db__query", {"sql": "select 1"}, proj)

        # The three analysts
        for a, name in ((P, "performance"), (R, "robustness"), (O, "operations")):
            short = name
            case(f"{short} reads the evidence", "allow", a, "Read", {"file_path": os.path.join(dd, "evidence.json")}, proj)
            case(f"{short} writes its own assessment", "allow", a, "Write",
                 {"file_path": os.path.join(dd, "assessments", f"{name}.json")}, proj)
            other = "operations" if name != "operations" else "performance"
            case(f"{short} writes another analyst's assessment", "deny", a, "Write",
                 {"file_path": os.path.join(dd, "assessments", f"{other}.json")}, proj)
            case(f"{short} reads another analyst's assessment", "deny", a, "Read",
                 {"file_path": os.path.join(dd, "assessments", f"{other}.json")}, proj)
            case(f"{short} audits its own assessment", "allow", a, "Bash",
                 {"command": f'{ev} --audit "{ROOTNAME}/05_selection/decision/assessments/{name}.json"'}, proj)
            case(f"{short} audits another's assessment", "deny", a, "Bash",
                 {"command": f'{ev} --audit "{ROOTNAME}/05_selection/decision/assessments/{other}.json"'}, proj)
            case(f"{short} recomputes the evidence", "deny", a, "Bash", {"command": ev}, proj)
            case(f"{short} starts a subagent", "deny", a, "Agent", {"subagent_type": C, "prompt": "go"}, proj)
        case("performance prints the summary", "allow", P, "Bash", {"command": f"{ev} --summary"}, proj)
        case("an analyst reads the lead's decision", "deny", R, "Read", {"file_path": os.path.join(dd, "decision.md")}, proj)
        case("an analyst reads the registry", "allow", O, "Read", {"file_path": os.path.join(root, "03_experiments/registry.jsonl")}, proj)

        # Symlinks
        link = os.path.join(proj, "linked-data")
        os.symlink(os.path.join(proj, "data"), link)
        case("a symlink into data/ is denied", "deny", L, "Read", {"file_path": os.path.join(link, "grocery.db")}, proj)
        plink = os.path.join(proj, "plug")
        os.symlink(PLUGIN, plink)
        case("the plugin reached through a symlink is allowed", "allow", C, "Read",
             {"file_path": os.path.join(plink, "reference", "decision-contract.md")}, proj)
    finally:
        shutil.rmtree(proj, ignore_errors=True)
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
