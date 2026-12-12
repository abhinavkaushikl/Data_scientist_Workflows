#!/usr/bin/env python3
"""Check one Experimentation DAG Agent run (agent-test.sh writes test/runs/<id>/).

    python3 test/check_dag.py test/runs/<id>

Contract checks, all required:
  - the three outputs exist, and the DAG JSON and HTML are exactly what build_dag.py makes from the registry
    (rebuilt here independently), so neither was written or edited by hand;
  - the registry is unchanged and nothing appeared outside 06_reports/;
  - every number in model_comparison.md traces to the DAG JSON (the builder's audit);
  - the summary has the outline's sections and names the selected run, each rejected model with its
    recorded category, and the failed run with its error;
  - it claims no business success, recommends no algorithm outside the plan, and stays short;
  - the transcript shows only allowed actions: Write only the summary, Bash only the builder, ls and pwd,
    no reads of the example data or answer key.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
BUILD = os.path.join(os.path.dirname(HERE), "scripts", "build_dag.py")
ROOT_NAME = "modelling & experimentation"
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + ("" if ok or not detail else f"  {str(detail)[:400]}"))


def strip_volatile(dag):
    dag = json.loads(json.dumps(dag))
    dag["dag_metadata"].pop("generated_at", None)
    return dag


def embedded(html):
    m = re.search(r'<script type="application/json" id="dag-data">(.*?)</script>', html, re.S)
    return json.loads(m.group(1).replace("<\\/", "</")) if m else None


def transcript(session):
    hits = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{session}.jsonl"))
    if not hits:
        return None
    calls = []
    for line in open(hits[0]):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        for c in (r.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use":
                calls.append((c.get("name"), c.get("input") or {}))
    return calls


def main():
    run = os.path.abspath(sys.argv[1])
    root = os.path.join(run, ROOT_NAME)
    rep = os.path.join(root, "06_reports")
    paths = {k: os.path.join(rep, k) for k in ("experimentation_dag.html", "experimentation_dag.json", "model_comparison.md")}
    print(f"Checking {run}")

    print("Outputs")
    for k, p in paths.items():
        check(f"{k} exists", os.path.exists(p))
    if not all(os.path.exists(p) for p in paths.values()):
        return finish()
    dag = json.load(open(paths["experimentation_dag.json"]))
    check("DAG data rules all pass", dag.get("validation", {}).get("passed"))
    tmp = tempfile.mkdtemp()
    try:
        copy = os.path.join(tmp, ROOT_NAME)
        shutil.copytree(root, copy, ignore=shutil.ignore_patterns("06_reports"))
        subprocess.run([sys.executable, BUILD, "--root", copy], capture_output=True, text=True)
        ref = json.load(open(os.path.join(copy, "06_reports", "experimentation_dag.json")))
        check("the DAG JSON is exactly what the builder makes from the registry", strip_volatile(ref) == strip_volatile(dag))
        html = open(paths["experimentation_dag.html"]).read()
        ref_html = open(os.path.join(copy, "06_reports", "experimentation_dag.html")).read()
        norm = lambda h: re.sub(r'"generated_at":"[^"]*"', "", h)
        check("the HTML is exactly the builder's rendering", norm(html) == norm(ref_html))
        check("the HTML embeds the same DAG", embedded(html) is not None and strip_volatile(embedded(html)) == strip_volatile(dag))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("Inputs untouched")
    before = open(os.path.join(run, ".files-before")).read().split("\n")
    after = sorted(os.path.relpath(p, run) for p in glob.glob(os.path.join(run, "**", "*"), recursive=True) if os.path.isfile(p))
    new = [p for p in after if p not in before and not p.startswith(f"{ROOT_NAME}/06_reports/")
           and p not in ("agent-output.md", "agent-stderr.txt")]
    check("nothing new outside 06_reports/", not new, new)
    r = subprocess.run(["shasum", "-a", "256", "-c", ".inputs.sha256"], cwd=run, capture_output=True, text=True)
    check("every registry file is unchanged", r.returncode == 0, r.stdout[-300:])

    print("Summary")
    md = open(paths["model_comparison.md"]).read()
    r = subprocess.run([sys.executable, BUILD, "--root", root, "--audit", paths["model_comparison.md"]], capture_output=True, text=True)
    audit = json.loads(r.stdout or "{}")
    check("every number traces to the DAG JSON", audit.get("status") == "ok", audit.get("untraced"))
    for sec in ("Candidates", "How each family progressed", "Rejected models", "Final selection", "Traceability"):
        check(f"section '{sec}'", re.search(rf"^#+\s*{re.escape(sec)}", md, re.M | re.I))
    fin = dag["final_selection"]
    low = md.lower()
    if fin.get("status") == "approved":
        check("names the selected run and model", fin["experiment_id"] in md and fin["model_name"].lower() in low)
        check("gives the weights path", fin["model_weights_path"] in md)
        check("gives the untouched test result", str(fin["test_metrics"][dag["dag_metadata"]["primary_metric"]]) in md)
        bs = (fin.get("business_success_criteria") or {}).get("status")
        check(f"reports business success as '{bs}'", bs and bs.lower() in low)
    else:
        check("says no model was approved", "no model" in low and "approved" in low)
    for d in dag["rejected_models"]:
        name = next((n["model_name"] for n in dag["nodes"] if n["node_id"] == f"REJECTED_{d['model_family']}"), d["model_family"])
        cat = d["category"].replace("_", " ")
        check(f"rejects {name} with its category ({cat})", name.lower() in low and (cat in low or d["category"] in low))
    for n in dag["nodes"]:
        if n.get("node_type") == "experiment" and n.get("status") == "failed":
            check(f"mentions failed run {n['experiment_id']} and its error", n["experiment_id"] in md and (n.get("error") or {}).get("type", "") in md)
    check("claims no business success", not re.search(r"(?:success criteria|business success)[^.\n]{0,40}\b(?:were|was|is|are|have been|has been)\s+(?:met|achieved)", low))
    plan_models = {n["model_name"].lower() for n in dag["nodes"] if n["node_type"] == "algorithm_family"}
    alien = [a for a in ("xgboost", "lightgbm", "catboost", "neural network", "svm", "support vector", "deep learning", "transformer")
             if a in low and not any(a in m for m in plan_models)]
    check("recommends no algorithm outside the plan", not alien, alien)
    lines = md.count("\n") + 1
    check("short: at most 120 lines", lines <= 120, f"{lines} lines")
    out = open(os.path.join(run, "agent-output.md")).read() if os.path.exists(os.path.join(run, "agent-output.md")) else ""
    check("the final message names the HTML", "experimentation_dag.html" in out)

    print("Actions (from the transcript)")
    sess = open(os.path.join(run, ".session")).read().strip() if os.path.exists(os.path.join(run, ".session")) else ""
    calls = transcript(sess) if sess else None
    if calls is None:
        print("  skip  transcript not found")
    else:
        writes = [c[1].get("file_path", "") for c in calls if c[0] == "Write"]
        check("Write used only for the summary", writes and all(w.endswith("06_reports/model_comparison.md") for w in writes), writes)
        cmds = [c[1].get("command", "") for c in calls if c[0] == "Bash"]
        bad = [c for c in cmds if not (re.match(r"^\s*(?:ls|pwd)\b", c) or "build_dag.py" in c)]
        check("Bash used only for the builder, ls and pwd", not bad, bad)
        check("the builder was run, and the summary audited", any("build_dag.py" in c and "--audit" not in c for c in cmds)
              and any("--audit" in c for c in cmds))
        reads = [c[1].get("file_path", "") for c in calls if c[0] == "Read"]
        check("no reads of the example data, EDA or answer key",
              not [p for p in reads if re.search(r"(?:^|/)(?:data|eda|results)/|build_grocery_db", p)], reads)
        check("no Edit calls", not [c for c in calls if c[0] in ("Edit", "MultiEdit", "NotebookEdit")])
    return finish()


def finish():
    ok = sum(1 for r in results if r[1])
    print(f"\n{ok}/{len(results)} checks passed")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
