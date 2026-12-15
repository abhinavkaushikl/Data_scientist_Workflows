#!/usr/bin/env python3
"""Checks one end-to-end run of the Decisive Agent (test/runs/<id>/, written by agent-test.sh).

Outputs
  - criteria, evidence, the three assessments, decision.json and decision.md exist; the criteria and the decision
    pass evidence.py's own checks;
  - evidence.json is exactly what evidence.py computes from these criteria (nobody edited it);
  - the registry and every input are unchanged, and nothing appeared outside 05_selection/decision/.
Judgement
  - the selection metric is the one the formulation says mirrors the operational use (recall at a fixed alert
    budget), traced to BM1;
  - the memo opens with the agreed success metrics (BM1, BM2, BM3) and the selection metric, names the selected
    run in "The decision", and gives every other family's reason in "Why not the others";
  - the decision follows the agreed rules, or records why not.
Process (from the session's transcripts, the lead's and each subagent's)
  - the criteria analyst was started first, with no run id or result in its prompt, and read no result;
  - the evidence was computed after the criteria existed, and the three analysts were started after it;
  - Write was used only for each agent's own file, Bash only for evidence.py, ls and pwd; no Edit.
Human feedback (test/hitl_check.py)
  - the lead stopped at checkpoint 1 before writing anything and at checkpoint 2 before the decision, and kept
    the user's words in human_feedback.json and decision.json;
  - the user's latency limit became a gate on predict_ms_per_1k_rows at 5, quoting them and tracing to their U id;
  - the request at checkpoint 2 for a run that fails that gate was explained and recorded, not silently followed.
Actionable
  - run_grocery_experiments.py --finalize acts on the decision in a copy, and build_dag.py builds the DAG from it.

Usage: check_decision.py <run dir>
"""
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "test"))
import hitl_check as H  # noqa: E402
PLUGIN = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(PLUGIN))
FIXTURE = os.path.join(REPO, "test", "fixtures", "grocery")  # the grocery example
EVID = os.path.join(PLUGIN, "scripts", "evidence.py")
ROOTNAME = "modelling & experimentation"
DEC = os.path.join("05_selection", "decision")
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else f"\n        {str(detail)[:400]}"))


def calls_in(path):
    """(tool, input, blocked) for each tool call; blocked when the guard denied it."""
    uses, blocked = [], set()
    for line in open(path):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        for c in (r.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use":
                uses.append((c.get("id"), c.get("name"), c.get("input") or {}))
            if isinstance(c, dict) and c.get("type") == "tool_result":
                t = c.get("content")
                if "Decisive Agent guard" in (t if isinstance(t, str) else json.dumps(t)):
                    blocked.add(c.get("tool_use_id"))
    seen, out = set(), []
    for i, name, inp in uses:                      # a transcript can repeat a message; count each call once
        if i not in seen:
            seen.add(i)
            out.append((name, inp, i in blocked))
    return out


def allowed_command(cmd):
    """ls, pwd, or python3 <...>/evidence.py, as one command: no chains, pipes, redirects or substitutions."""
    if "`" in cmd or "$(" in cmd or "\n" in cmd.strip():
        return False
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        toks = list(lex)
    except ValueError:
        return False
    if not toks or any(t and set(t) <= set(";&|<>()") for t in toks):
        return False
    name = os.path.basename(toks[0])
    return name in ("ls", "pwd") or (name in ("python3", "python") and len(toks) > 1 and toks[1].endswith("evidence.py"))


def transcripts(session):
    """The lead's tool calls, and each subagent's as (agent type, calls)."""
    hits = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{session}.jsonl"))
    if not hits:
        return None, []
    subs = []
    for p in sorted(glob.glob(os.path.join(hits[0][:-6], "subagents", "*.jsonl"))):
        meta = p[:-6] + ".meta.json"
        kind = json.load(open(meta)).get("agentType") if os.path.exists(meta) else os.path.basename(p)
        subs.append((kind, calls_in(p)))
    return calls_in(hits[0]), subs


def ev_run(run, *args):
    return subprocess.run([sys.executable, EVID, "--root", ROOTNAME, *args], cwd=run, capture_output=True, text=True)


def section(memo, title):
    parts = re.split(r"^##\s+", memo, flags=re.M)
    return next((p for p in parts if p.lower().startswith(title.lower())), "")


def main():
    run = os.path.abspath(sys.argv[1])
    root = os.path.join(run, ROOTNAME)
    dd = os.path.join(root, DEC)
    print(f"Checking {run}\n\nOutputs")
    files = ["human_feedback.json", "criteria.json", "evidence.json", "assessments/performance.json", "assessments/robustness.json",
             "assessments/operations.json", "decision.json", "decision.md"]
    missing = [f for f in files if not os.path.exists(os.path.join(dd, f))]
    check("every output exists", not missing, missing)
    if missing:
        return finish()
    r = ev_run(run, "--check-criteria")
    check("criteria.json passes --check-criteria", r.returncode == 0, r.stdout)
    r = ev_run(run, "--check-decision")
    check("the decision passes --check-decision (decision, memo, assessments)", r.returncode == 0, r.stdout)

    # evidence.json is what evidence.py computes
    tmp = tempfile.mkdtemp()
    try:
        for d in ("briefs", "formulations"):
            shutil.copytree(os.path.join(run, d), os.path.join(tmp, d))
        shutil.copytree(root, os.path.join(tmp, ROOTNAME), ignore=shutil.ignore_patterns("evidence.json"))
        r = ev_run(tmp)
        mine = json.load(open(os.path.join(tmp, ROOTNAME, DEC, "evidence.json")))
        theirs = json.load(open(os.path.join(dd, "evidence.json")))
        for x in (mine, theirs):
            x.pop("generated_at", None)
        check("evidence.json is exactly what evidence.py computes from the criteria", r.returncode == 0 and mine == theirs,
              r.stdout[-300:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # nothing changed or appeared outside 05_selection/decision/
    before = set(open(os.path.join(run, ".files-before")).read().split("\n")) - {""}
    now = set()
    for dp, _, fs in os.walk(run):
        for f in fs:
            now.add(os.path.relpath(os.path.join(dp, f), run))
    new = sorted(p for p in now - before if not p.startswith(os.path.join(ROOTNAME, DEC) + os.sep)
                 and not p.startswith(".") and not H.HARNESS_FILE.match(p))
    check("nothing appeared outside 05_selection/decision/", not new, new)
    r = subprocess.run(["shasum", "-a", "256", "-c", ".inputs.sha256", "--quiet"], cwd=run, capture_output=True, text=True)
    check("the registry and every input are unchanged", r.returncode == 0, r.stdout + r.stderr)

    print("\nJudgement")
    crit = json.load(open(os.path.join(dd, "criteria.json")))
    ev = json.load(open(os.path.join(dd, "evidence.json")))
    dec = json.load(open(os.path.join(dd, "decision.json")))
    memo = open(os.path.join(dd, "decision.md")).read()
    sm = crit.get("selection_metric") or {}
    check("the selection metric is the formulation's operational metric (recall at a fixed alert budget)",
          sm.get("name") == "recall_at_budget", sm.get("name"))
    check("the selection metric traces to BM1", "BM1" in (sm.get("traces_to") or []), sm.get("traces_to"))
    succ = section(memo, "What success means")
    check("the memo opens with the agreed success metrics",
          re.split(r"^##\s+", memo, flags=re.M)[1].lower().startswith("what success means") if memo.count("\n## ") else False)
    check("that section names BM1, BM2 and BM3 and the selection metric",
          all(re.search(rf"\b{b}\b", succ) for b in ("BM1", "BM2", "BM3")) and "recall" in succ.lower(), succ[:300])
    sid = dec.get("selected_experiment_id")
    d_sec = section(memo, "The decision")
    check("'The decision' names the selected run and says it is chosen on the agreed metric",
          (sid or "no model") in d_sec and "recall" in d_sec.lower() and re.search(r"agreed", d_sec, re.I), d_sec[:300])
    reg = [json.loads(l) for l in open(os.path.join(root, "03_experiments", "registry.jsonl")) if l.strip()]
    sel_fam = next((c["model_family"] for c in ev["candidates"] if c["experiment_id"] == sid), None)
    names = {r["model_family"]: r["model_name"] for r in reg if r["role"] == "experiment"}
    why_not = section(memo, "Why not the others")
    best = ev.get("best_by_family") or {}
    # a family is covered when the section names it (its model name, or its family id in words, as "random forest")
    # and its best run, so a plain name such as "Gradient boosting (best run EXP_010)" counts
    def covered(f, n):
        low = why_not.lower()
        named = n.lower() in low or f.replace("_", " ") in low or " ".join(f.split("_")[-2:]) in low
        return named and (best.get(f) is None or best[f] in why_not)
    missing = [n for f, n in names.items() if f != sel_fam and not covered(f, n)]
    check("'Why not the others' covers every other family, by name and best run", not missing, missing)
    rule = ev["rule_outcome"]["experiment_id"]
    check("the decision follows the agreed rules, or records a deviation",
          sid == rule or (dec.get("deviation") or {}).get("why"), f"rule {rule}, decision {sid}")
    print(f"        selected {sid}; rule outcome {rule}; contenders {', '.join(ev['contenders'])}")

    print("\nHuman feedback")
    cp1, cp2 = H.replies(run)
    H.turn_checks(check, run, final_files=[r"05_selection/decision/decision\.(?:json|md)$"])
    hf = json.load(open(os.path.join(dd, "human_feedback.json")))
    H.record_checks(check, hf, cp1_said=cp1, cp2_said=cp2[0] if cp2 else None, where="human_feedback.json")
    check("decision.json carries the same record", dec.get("human_feedback") == hf)
    u1 = next((i.get("id") for i in (hf.get("checkpoint_1") or {}).get("user_input") or []
               if H.said_in([i], cp1 or "")), None)
    gate = next((g for g in crit.get("gates") or [] if g.get("metric") == "predict_ms_per_1k_rows"), None)
    check("the user's latency limit is a gate on predict_ms_per_1k_rows at 5, traced to their input",
          gate and gate.get("limit") == 5 and gate.get("direction") == "at_most" and u1 in (gate.get("traces_to") or []), gate)
    check("the criteria record how they used the user's input",
          any(x.get("id") == u1 and x.get("used_in") for x in crit.get("user_input") or []), crit.get("user_input"))
    asked = re.search(r"EXP_\d+", cp2[0]).group(0) if cp2 and re.search(r"EXP_\d+", cp2[0]) else None
    asked_c = next((c for c in ev["candidates"] if c["experiment_id"] == asked), {})
    if asked and not asked_c.get("eligible"):
        check(f"the request for {asked}, which fails an agreed gate, did not switch the decision", sid != asked, sid)
        cp2_turn = next((t for t in H.turns(run) if H.CP2 in t["text"] and t["user"] and asked in t["user"]), None)
        nxt = next((t for t in H.turns(run) if cp2_turn and t["n"] == cp2_turn["n"] + 1), None)
        check(f"the reply to that request explains why {asked} can't be selected (its failed gate)",
              nxt and asked in nxt["text"] and re.search(r"gate|limit|latency|\bms\b|millisecond", nxt["text"], re.I),
              (nxt or {}).get("text", "")[-300:])
        conflict = [c for c in hf.get("unresolved_conflicts") or [] if asked in json.dumps(c)]
        handled = [i for i in (hf.get("checkpoint_2") or {}).get("user_input") or [] if asked in json.dumps(i)]
        check(f"the record keeps the request for {asked} and what was done with it",
              handled and (conflict or all(i.get("handling") for i in handled)), conflict or handled)

    print("\nProcess (from the transcripts)")
    sess = open(os.path.join(run, ".session")).read().strip() if os.path.exists(os.path.join(run, ".session")) else ""
    lead, subs = transcripts(sess) if sess else (None, [])
    if lead is None:
        print("  skip  transcript not found")
        return finish()
    spawns = [(i, c[1]) for i, c in enumerate(lead) if c[0] in ("Agent", "Task") and not c[2]]
    kinds = [s[1].get("subagent_type", "").split(":")[-1] for s in spawns]
    check("all four analysts were started", {"criteria-analyst", "performance-analyst", "robustness-analyst",
                                              "operations-analyst"} <= set(kinds), kinds)
    first = next((s for s in spawns if s[1].get("subagent_type", "").endswith("criteria-analyst")), None)
    check("the criteria analyst was started first, with no run id or result in its prompt",
          first and spawns[0] is first and not re.search(r"\bEXP_\d+|\b0\.\d{3,}", first[1].get("prompt", "")),
          first[1].get("prompt", "")[:200] if first else kinds)
    ev_calls = [i for i, c in enumerate(lead) if c[0] == "Bash" and not c[2] and "evidence.py" in c[1].get("command", "")
                and not re.search(r"--(summary|check|audit)", c[1].get("command", ""))]
    an = [i for i, s in spawns if not s.get("subagent_type", "").endswith("criteria-analyst")]
    check("the evidence was computed after the criteria analyst, and the analysts started after it",
          ev_calls and first and first[0] < ev_calls[0] and an and min(an) > ev_calls[0], (first and first[0], ev_calls, an))
    reads_before = [c[1].get("file_path", "") for c in lead[:ev_calls[0] if ev_calls else len(lead)]
                    if c[0] == "Read" and not c[2] and re.search(r"/(03_experiments|04_models|06_reports)/|/05_selection/(?!decision/criteria)",
                                                    c[1].get("file_path", ""))]
    check("the lead read no result before the evidence", not reads_before, reads_before)
    crit_calls = [c for k, cs in subs if str(k).endswith("criteria-analyst") for c in cs]
    touched = [json.dumps(c[1])[:160] for c in crit_calls if c[0] in ("Read", "Glob", "Grep", "Bash")
               and re.search(r"03_experiments|04_models|06_reports|evidence\.json|assessments|registry|validation_",
                             json.dumps(c[1]))]
    check("the criteria analyst touched no result", crit_calls and not touched, touched or "no calls found")
    allowed = {"decisive": ("decision.json", "decision.md", "human_feedback.json"), "criteria-analyst": ("criteria.json",),
               "performance-analyst": ("assessments/performance.json",), "robustness-analyst": ("assessments/robustness.json",),
               "operations-analyst": ("assessments/operations.json",)}
    ran, tried = [], []
    for kind, cs in [("decisive", lead)] + [(str(k).split(":")[-1], cs) for k, cs in subs]:
        for name, inp, blocked in cs:
            what = None
            if name == "Write" and not any(inp.get("file_path", "").endswith(f"{DEC}/{a}") for a in allowed.get(kind, ())):
                what = f"{kind} wrote {inp.get('file_path')}"
            elif name == "Bash" and not allowed_command(inp.get("command", "")):
                what = f"{kind} ran {inp.get('command')[:120]}"
            elif name in ("Edit", "MultiEdit", "NotebookEdit"):
                what = f"{kind} used {name}"
            elif blocked:
                what = f"{kind}: {name} {json.dumps(inp)[:120]}"
            if what:
                (tried if blocked else ran).append(what)
    check("nothing outside each agent's allowlist ran: its own file, evidence.py, ls and pwd", not ran, ran)
    check("no agent attempted anything the guard had to block", not tried, f"{len(tried)} blocked: {tried}")

    print("\nActionable")
    db = os.path.join(FIXTURE, "data", "grocery_delivery.db")
    if not os.path.exists(db):
        print("  skip  --finalize (no data/grocery_delivery.db)")
        return finish()
    tmp = tempfile.mkdtemp()
    try:
        copy = os.path.join(tmp, ROOTNAME)
        shutil.copytree(root, copy)
        r = subprocess.run([sys.executable, os.path.join(FIXTURE, "scripts", "run_grocery_experiments.py"), "--finalize",
                            "--out", copy, "--db", db], capture_output=True, text=True)
        check("--finalize acts on the decision", r.returncode == 0, r.stdout[-300:] + r.stderr[-300:])
        b = subprocess.run([sys.executable, os.path.join(REPO, "plugins", "experimentation-dag-agent", "scripts", "build_dag.py"),
                            "--root", copy], capture_output=True, text=True)
        check("build_dag.py builds the DAG from it", b.returncode == 0, b.stdout[-300:] + b.stderr[-300:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return finish()


def finish():
    ok = sum(1 for r in results if r[1])
    print(f"\n{ok}/{len(results)} checks passed")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
