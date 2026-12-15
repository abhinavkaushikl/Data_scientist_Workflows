#!/usr/bin/env python3
"""Tests for build_dag.py, on a copy of the sample experiment registry. No model calls.

    python3 test/builder-test.py [--root "<repo>/modelling & experimentation"]

It builds the DAG from the sample registry, then breaks the registry one way at a time and checks that
each DAG data rule catches it: duplicate IDs, unknown parents, cycles, hyperparameters that differ from the
recorded config, families outside the plan, too many families, NaN values, an empty registry and a tampered
selection. It checks that missing reasons and artifacts become nulls and gaps, not invented values, that
the summary audit catches untraced numbers, the digest copies the DAG without chart data, and, if Chrome is installed, that the page renders every node
with no script errors.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
PLUGIN = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(PLUGIN))
FIXTURE = os.path.join(REPO, "test", "fixtures", "grocery")  # the grocery example
BUILD = os.path.join(PLUGIN, "scripts", "build_dag.py")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok    {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def fresh(src, tmp, name):
    root = os.path.join(tmp, name, "modelling & experimentation")
    shutil.copytree(src, root, ignore=shutil.ignore_patterns("06_reports"))
    return root


def run(root, *extra):
    r = subprocess.run([sys.executable, BUILD, "--root", root, *extra], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


def records(root):
    with open(os.path.join(root, "03_experiments", "registry.jsonl")) as fh:
        return [json.loads(l) for l in fh if l.strip()]


def write_records(root, recs, raw=None):
    with open(os.path.join(root, "03_experiments", "registry.jsonl"), "w") as fh:
        fh.write(raw if raw is not None else "\n".join(json.dumps(r) for r in recs) + "\n")


def edit_json(path, fn):
    with open(path) as fh:
        d = json.load(fh)
    fn(d)
    with open(path, "w") as fh:
        json.dump(d, fh)


def dag_of(root):
    with open(os.path.join(root, "06_reports", "experimentation_dag.json")) as fh:
        return json.load(fh)


def nothing_written(root):
    return not os.path.exists(os.path.join(root, "06_reports", "experimentation_dag.json"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(FIXTURE, "modelling & experimentation"))
    src = ap.parse_args().root
    if not os.path.exists(os.path.join(src, "03_experiments", "registry.jsonl")):
        sys.exit(f"No sample registry at {src}. Run: python3 test/fixtures/grocery/scripts/run_grocery_experiments.py")
    tmp = tempfile.mkdtemp(prefix="dag-test-")
    try:
        print("Sample registry")
        root = fresh(src, tmp, "ok")
        code, res = run(root)
        check("builds", code == 0 and res.get("status") == "built", res)
        dag = dag_of(root)
        recs = records(root)
        check("all DAG data rules pass", dag["validation"]["passed"] and len(dag["validation"]["checks"]) >= 10)
        nodes = {n["node_id"]: n for n in dag["nodes"]}
        check("every run is a node, failed ones included", all(r["experiment_id"] in nodes for r in recs)
              and any(n.get("status") == "failed" for n in dag["nodes"]))
        check("hyperparameters and metrics are copied unchanged",
              all(nodes[r["experiment_id"]]["hyperparameters"] == r["hyperparameters"]
                  and nodes[r["experiment_id"]]["validation_metrics"] == (r.get("validation") or {}).get("metrics")
                  for r in recs))
        fail_node = next(n for n in dag["nodes"] if n.get("status") == "failed")
        check("a failed run keeps null results", fail_node["validation_metrics"] is None and fail_node["training_loss"] is None
              and fail_node["error"] is not None)
        steps = [e for e in dag["edges"] if e["relationship"] in ("next_experiment", "retry_after_failure")]
        check("every parent-to-child step is an edge with the recorded reason",
              len(steps) == sum(1 for r in recs if r.get("parent_experiment_id"))
              and all(e["reason_for_transition"] == next(r["launch_reason"] for r in recs if r["experiment_id"] == e["target_node"]) for e in steps))
        check("stages A to G are all present", {n["stage"] for n in dag["nodes"]} >= set("ABCDFG"))
        fams = [n for n in dag["nodes"] if n["node_type"] == "algorithm_family"]
        plan = json.load(open(os.path.join(root, "01_plan", "modelling_plan.json")))
        check("families are the plan's, within its maximum", [f["family"] for f in fams] == [c["model_family"] for c in plan["candidate_algorithms"]]
              and len(fams) <= plan["max_model_families"])
        sel = json.load(open(os.path.join(root, "05_selection", "selection.json")))
        fin = dag["final_selection"]
        check("final selection matches selection.json", fin["experiment_id"] == sel["final_selection"]["experiment_id"]
              and fin["test_metrics"] == sel["final_selection"]["test_metrics"]
              and fin["model_weights_path"] == sel["final_selection"]["artifacts"]["model_weights"])
        check("every rejected family has a node with its recorded category",
              all(nodes[f"REJECTED_{d['model_family']}"]["details"]["category"] == d["category"] for d in sel["decisions"]))
        check("artifact paths are recorded as existing", all(a["exists"] for a in fin["artifacts"]))
        check("no gaps on the complete sample", dag["gaps"] == [], dag["gaps"])
        html = open(os.path.join(root, "06_reports", "experimentation_dag.html")).read()
        urls = [u for u in re.findall(r"""(?:src|href)\s*=\s*["'](https?://[^"']+)""", html)]
        check("HTML is standalone: no external scripts, styles or links", not urls and "<link" not in html, urls)
        check("HTML embeds the DAG JSON once and safely", html.count('id="dag-data"') == 1 and "/*__DAG_DATA__*/" not in html
              and '"node_id":"FINAL_MODEL"' in html)

        wp = dag["winning_path"]
        by_edge = {e["edge_id"]: e for e in dag["edges"]}
        check("the winning path runs from the problem through the selected run to the artifacts, along recorded edges",
              wp and wp["nodes"][0] == "BUSINESS_PROBLEM" and wp["nodes"][-1] == "ARTIFACTS"
              and fin["experiment_id"] in wp["nodes"] and len(wp["edges"]) == len(wp["nodes"]) - 1
              and all(by_edge[e]["source_node"] == wp["nodes"][i] and by_edge[e]["target_node"] == wp["nodes"][i + 1]
                      for i, e in enumerate(wp["edges"])), wp)
        sp = dag["selection_process"]
        recs_by = {x["experiment_id"]: x for x in recs}
        check("the selection steps are copied, and every candidate's values equal its run's",
              sp == sel["selection_process"] and sp["selected_experiment_id"] == fin["experiment_id"]
              and all(c["validation_primary"] == recs_by[c["experiment_id"]]["validation"]["metrics"]["pr_auc"]
                      and c["train_seconds"] == recs_by[c["experiment_id"]]["cost"]["train_seconds"] for c in sp["candidates"]))
        sk = sp.get("selection_metric")
        check("each candidate's selection value equals its run's recorded selection metric, with an interval",
              sk and all(c["selection_value"] == recs_by[c["experiment_id"]]["validation"]["metrics"][sk]
                         and len(c.get("selection_ci") or []) == 2 for c in sp["candidates"]), sk)
        check("the agreed criteria are carried: success metrics, selection metric, gates and tie-break",
              sp.get("criteria") and [m["id"] for m in sp["criteria"]["agreed_success_metrics"]][:3] == ["BM1", "BM2", "BM3"]
              and sp["criteria"]["selection_metric"]["name"] and sp["criteria"]["gates"] and sp["criteria"]["tie_break_order"])
        other_id = next(c["experiment_id"] for c in sp["candidates"] if c["experiment_id"] != fin["experiment_id"])

        print("Hard rules stop the build and write nothing")

        def broken(name, mutate, expect):
            r = fresh(src, tmp, name)
            mutate(r)
            code, res = run(r)
            msg = json.dumps(res)
            check(f"{name}: refused", code == 1 and res.get("status") == "failed" and re.search(expect, msg, re.I) is not None
                  and nothing_written(r), msg[:300])

        def dup(r):
            rs = records(r)
            rs[2]["experiment_id"] = rs[1]["experiment_id"]
            write_records(r, rs)
        broken("duplicate experiment ID", dup, "duplicate")

        def orphan(r):
            rs = records(r)
            rs[2]["parent_experiment_id"] = "EXP_999"
            write_records(r, rs)
        broken("unknown parent", orphan, "not in the registry")

        def cycle(r):
            rs = records(r)
            a, b = rs[1], rs[2]
            a["parent_experiment_id"] = b["experiment_id"]
            b["parent_experiment_id"] = a["experiment_id"]
            write_records(r, rs)
        broken("cycle", cycle, "acyclic|reachable")

        def hp(r):
            rs = records(r)
            rs[1]["hyperparameters"] = {**rs[1]["hyperparameters"], "C": 123.0}
            write_records(r, rs)
        broken("hyperparameters differ from config.json", hp, "differ")

        def alien(r):
            rs = records(r)
            rs[1]["model_family"] = "xgboost"
            write_records(r, rs)
        broken("family not in the plan", alien, "not a candidate")

        broken("more families than the plan allows",
               lambda r: edit_json(os.path.join(r, "01_plan", "modelling_plan.json"), lambda d: d.update(max_model_families=2)), "maximum")

        def nan(r):
            path = os.path.join(r, "03_experiments", "registry.jsonl")
            raw = open(path).read()
            raw = re.sub(r'"brier": [0-9.]+', '"brier": NaN', raw, count=1)
            write_records(r, None, raw)
        broken("NaN in a metric", nan, "NaN")
        broken("empty registry", lambda r: write_records(r, None, ""), "empty")

        def tamper(r):
            edit_json(os.path.join(r, "05_selection", "selection.json"),
                      lambda d: d["final_selection"]["validation_metrics"].update(pr_auc=0.99))
        broken("selection's metrics differ from the run", tamper, "differ")

        def unrun(r):
            edit_json(os.path.join(r, "05_selection", "selection.json"),
                      lambda d: d["final_selection"].update(experiment_id="EXP_003", hyperparameters=None, validation_metrics=None))
        broken("selected run that failed", unrun, "did not complete")

        def sp_value(r):
            edit_json(os.path.join(r, "05_selection", "selection.json"),
                      lambda d: d["selection_process"]["candidates"][0].update(validation_primary=0.99))
        broken("a selection candidate's value differs from its run", sp_value, "registry records")

        def sp_contradiction(r):
            def m(d):
                c = next(c for c in d["selection_process"]["candidates"] if not c["eligible"])
                c["checks"][0]["passed"] = True          # the run overfitted, so its gap is above the limit
            edit_json(os.path.join(r, "05_selection", "selection.json"), m)
        broken("a selection check that contradicts its own value and limit", sp_contradiction, "say otherwise")

        def sp_winner(r):
            edit_json(os.path.join(r, "05_selection", "selection.json"),
                      lambda d: d["selection_process"].update(selected_experiment_id=other_id))
        broken("selection steps that pick a different winner", sp_winner, "final selection is")

        def sp_selection_value(r):
            edit_json(os.path.join(r, "05_selection", "selection.json"),
                      lambda d: d["selection_process"]["candidates"][0].update(selection_value=0.99))
        broken("a candidate's selection value that differs from its run's selection metric", sp_selection_value, "selection_value")

        print("Missing values become nulls and gaps")
        r = fresh(src, tmp, "noprocess")
        edit_json(os.path.join(r, "05_selection", "selection.json"), lambda d: d.pop("selection_process"))
        code, res = run(r)
        d = dag_of(r)
        check("no recorded selection steps: built, steps null, winning path still traced, gap recorded",
              code == 0 and d["selection_process"] is None and d["winning_path"] is not None
              and any("selection steps" in x["message"] for x in d["gaps"]), d["gaps"])

        # A tie-break may pick a run that isn't its family's best: it must still reach the comparison.
        r = fresh(src, tmp, "tiebreak")
        best_ids = {c["best_experiment_id"] for c in sel["comparison"]}
        alt = next(x for x in records(r) if x["role"] == "experiment" and x["status"] == "completed"
                   and x["experiment_id"] not in best_ids and x["experiment_id"] != fin["experiment_id"])
        aid = alt["experiment_id"]
        def pick_alt(d):
            d["final_selection"].update(experiment_id=aid, hyperparameters=alt["hyperparameters"],
                                        validation_metrics=alt["validation"]["metrics"])
            d["selection_process"]["selected_experiment_id"] = aid
        edit_json(os.path.join(r, "05_selection", "selection.json"), pick_alt)
        code, res = run(r)
        d = dag_of(r)
        sel_edge = [e for e in d["edges"] if e["source_node"] == aid and e["target_node"] == "MODEL_COMPARISON"]
        check("a selected run that isn't its family's best still reaches the comparison, and the winning path goes through it",
              code == 0 and len(sel_edge) == 1 and sel_edge[0]["relationship"] == "selected_run"
              and d["winning_path"] and d["winning_path"]["nodes"][-4:] == [aid, "MODEL_COMPARISON", "FINAL_MODEL", "ARTIFACTS"]
              and d["validation"]["passed"], (res, d.get("winning_path")))
        r = fresh(src, tmp, "noreason")
        rs = records(r)
        child = next(x for x in rs if x.get("parent_experiment_id"))
        child["launch_reason"] = None
        child["expected_improvement"] = None
        write_records(r, rs)
        code, res = run(r)
        d = dag_of(r)
        e = next(e for e in d["edges"] if e["target_node"] == child["experiment_id"])
        check("missing reason: built, edge reason null, gap recorded", code == 0 and e["reason_for_transition"] is None
              and any(g["where"] == child["experiment_id"] and "launch_reason" in g["message"] for g in d["gaps"]))

        r = fresh(src, tmp, "invented")
        rs = records(r)
        child = next(x for x in rs if x.get("parent_experiment_id") and x["status"] == "completed")
        child["launch_reason"] = "The previous run reached validation PR-AUC 0.7777, so add more trees."
        write_records(r, rs)
        code, res = run(r)
        d = dag_of(r)
        check("a reason citing a number not in the parent's record is flagged", code == 0 and
              any(g["where"] == child["experiment_id"] and "0.7777" in g["message"] for g in d["gaps"]), d["gaps"])

        r = fresh(src, tmp, "noweights")
        sel = json.load(open(os.path.join(r, "05_selection", "selection.json")))
        os.remove(os.path.join(r, sel["final_selection"]["artifacts"]["model_weights"]))
        code, res = run(r)
        d = dag_of(r)
        w = next(a for a in d["final_selection"]["artifacts"] if a["kind"] == "model_weights")
        check("a missing weights file is shown as missing, with a gap", code == 0 and w["exists"] is False
              and any("not on disk" in g["message"] for g in d["gaps"]))

        r = fresh(src, tmp, "noselection")
        os.remove(os.path.join(r, "05_selection", "selection.json"))
        code, res = run(r)
        d = dag_of(r)
        check("no selection.json: built, 'no model approved', gap recorded", code == 0
              and d["final_selection"]["status"] == "no_model_approved"
              and any(n["node_type"] == "no_model_approved" for n in d["nodes"])
              and not any(n["node_type"] == "artifacts" for n in d["nodes"])
              and any(g["where"] == "selection" for g in d["gaps"]))

        r = fresh(src, tmp, "nomodel")
        def nomodel(d):
            d.update(final_selection={"status": "no_model_approved", "reason": "Nothing beat the baseline."})
            d["selection_process"]["selected_experiment_id"] = None
        edit_json(os.path.join(r, "05_selection", "selection.json"), nomodel)
        code, res = run(r)
        d = dag_of(r)
        check("no model approved: shown explicitly with its reason", code == 0
              and d["final_selection"] == {"status": "no_model_approved", "reason": "Nothing beat the baseline."}
              and d["dag_metadata"]["selected_experiment_id"] is None and d["winning_path"] is None)

        print("Summary audit")
        dag = dag_of(root)
        fin = dag["final_selection"]
        good = (f"# Model comparison\n\n1. Selected {fin['experiment_id']} on 2026-12-13, validation PR-AUC "
                f"{fin['validation_metrics']['pr_auc']} and test {fin['test_metrics']['pr_auc']} "
                f"({fin['test_metrics']['recall_at_10pct_budget'] * 100:.1f}% recall at the 10% budget).\n"
                f"- Runs: {dag['dag_metadata']['total_experiments']}, failed {dag['dag_metadata']['failed_experiments']}.\n"
                f"- Weights: [{fin['model_weights_path']}](../{fin['model_weights_path']})\n")
        md = os.path.join(root, "06_reports", "model_comparison.md")
        open(md, "w").write(good)
        code, res = run(root, "--audit", md)
        check("a summary copied from the JSON passes", code == 0 and res["status"] == "ok", res)
        open(md, "w").write(good + "\nThe final model improves recall by 0.6123 over the rule.\n")
        code, res = run(root, "--audit", md)
        check("an invented number is caught", code == 1 and [u["number"] for u in res["untraced"]] == ["0.6123"], res)
        neg = next(c["diff_vs_best"] for c in dag["selection_process"]["candidates"] if (c.get("diff_vs_best") or 0) < 0)
        open(md, "w").write(good + f"\nIt trails the best by {-neg}, a difference of {neg}.\n")
        code, res = run(root, "--audit", md)
        check("a recorded negative difference traces whether written signed or as a size", code == 0, res)
        open(md, "w").write(good + "\nIt trains in 5.99s.\n")
        code, res = run(root, "--audit", md)
        check("a number with a unit, such as 5.99s, is read whole and caught", code == 1
              and [u["number"] for u in res["untraced"]] == ["5.99"], res)

        print("Digest")
        r = subprocess.run([sys.executable, BUILD, "--root", root, "--digest"], capture_output=True, text=True)
        dg = json.loads(r.stdout)
        run_nodes = {n["node_id"]: n for n in dag["nodes"] if n.get("experiment_id") == n["node_id"]}
        digest_runs = dg["runs"]
        if isinstance(digest_runs, dict):        # too long for one output: read the batches it names
            digest_runs = [x for b in digest_runs["batches"] for x in json.loads(subprocess.run(
                [sys.executable, BUILD, "--root", root, "--digest", "--family", b], capture_output=True, text=True).stdout)["runs"]]
            check("each batch the digest names fits in one tool output",
                  all(len(subprocess.run([sys.executable, BUILD, "--root", root, "--digest", "--family", b],
                                         capture_output=True, text=True).stdout) < 30000 for b in dg["runs"]["batches"]))
        check("the digest, with its batches if it names any, lists every run once",
              sorted(x["experiment_id"] for x in digest_runs) == sorted(run_nodes))
        check("the digest copies values unchanged",
              all(v == run_nodes[x["experiment_id"]][k] for x in digest_runs for k, v in x.items())
              and all(dg[k] == dag[k] for k in ("dag_metadata", "model_comparison", "rejected_models", "final_selection", "gaps")))
        check("the digest leaves out chart data", '"curves"' not in r.stdout and '"test_curves"' not in r.stdout)
        dsel = dg.get("selection") or {}
        check("the digest carries how the selection was decided: agreed success metrics, selection metric, candidates, steps",
              [m["id"] for m in dsel.get("agreed_success_metrics", [])][:3] == ["BM1", "BM2", "BM3"]
              and dsel.get("selection_metric") == dag["selection_process"]["selection_metric"]
              and len(dsel.get("candidates", [])) == len(dag["selection_process"]["candidates"]) and dsel.get("steps"), list(dsel))
        check("the digest fits in one tool output (under 30,000 characters)", len(r.stdout) < 30000, len(r.stdout))
        spec = importlib.util.spec_from_file_location("build_dag", BUILD)
        bd = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bd)
        small = bd.digest(dag, limit=1000)
        fams = small["runs"].get("families") if isinstance(small["runs"], dict) else None
        per_family = [x for f in fams or [] for x in bd.digest(dag, family=f)["runs"]]
        check("a digest too long for one output leaves the runs out and names the families; per-family digests "
              "hold every run once", fams and sorted(x["experiment_id"] for x in per_family) == sorted(run_nodes)
              and small["final_selection"] == dag["final_selection"], fams)
        batches = small["runs"].get("batches") if isinstance(small["runs"], dict) else None
        per_batch = [x for b in batches or [] for x in bd.digest(dag, family=b)["runs"]]
        check("its batches cover every family once, and together hold every run once",
              batches and [f for b in batches for f in b.split(",")] == fams
              and sorted(x["experiment_id"] for x in per_batch) == sorted(run_nodes), batches)
        whole = bd.digest(dag, limit=10 ** 9)
        check("with room, the batches join families: a large limit gives the runs inline",
              isinstance(whole["runs"], list) and len(whole["runs"]) == len(run_nodes))
        code, res = run(root, "--digest", "--family", f"{fams[0]},no_such_family")
        check("a batch with an unknown family is refused", code == 2 and res.get("families"), res)
        code, res = run(root, "--digest", "--family", "no_such_family")
        check("an unknown family is refused, with the families listed", code == 2 and res.get("families"), res)
        unbuilt = fresh(src, tmp, "unbuilt")
        code, res = run(unbuilt, "--digest")
        check("a digest before the build is refused, and writes nothing", code == 2 and res.get("status") == "error"
              and nothing_written(unbuilt), res)

        print("Human feedback")
        hfroot = fresh(src, tmp, "feedback")
        selp = os.path.join(hfroot, "05_selection", "selection.json")
        sel = json.load(open(selp))
        hf = {"checkpoint_1": {"status": "completed", "question": "q", "user_input": [
                  {"id": "U1", "verbatim": "Scoring must take under 7 ms per 1,000 orders.", "kind": "requirement",
                   "affects": "gates", "handling": "became a gate on scoring time"}],
                  "incorporated_requirements": [], "pending_items": []},
              "checkpoint_2": {"status": "completed", "question": "q", "summary_presented": "s", "user_input": [
                  {"id": "U2", "verbatim": "Nothing to add.", "kind": "no_additional_input", "affects": "", "handling": ""}],
                  "modifications_requested": [], "incorporated_changes": [], "pending_items": []},
              "user_requirements": [{"id": "UR1", "from": "U1", "requirement": "scoring under 7 ms per 1,000 orders",
                                     "status": "incorporated", "where": "criteria gates"}],
              "inherited_from_upstream": [], "priority_decisions": [],
              "unresolved_conflicts": [{"id": "C1", "conflict": "the user prefers a tree model", "between": "user, rules",
                                        "proposed_resolution": "pilot challenger", "status": "open"}]}
        sel["selection_process"]["human_feedback"] = hf
        json.dump(sel, open(selp, "w"))
        code, res = run(hfroot)
        hdag = json.load(open(os.path.join(hfroot, "06_reports", "experimentation_dag.json")))
        check("the decision stage's feedback record is carried into the DAG unchanged",
              code == 0 and hdag["selection_process"].get("human_feedback") == hf, res.get("error"))
        code, hdg = run(hfroot, "--digest")
        hsel = (hdg.get("selection") or {}).get("human_feedback") or {}
        check("the digest carries the user's words, requirements and open conflicts forward",
              [u["verbatim"] for u in hsel.get("user_input", [])] == ["Scoring must take under 7 ms per 1,000 orders.", "Nothing to add."]
              and hsel.get("user_requirements") == hf["user_requirements"] and hsel.get("unresolved_conflicts") == hf["unresolved_conflicts"], hsel)
        hmd = os.path.join(hfroot, "06_reports", "model_comparison.md")
        open(hmd, "w").write("# Summary\n\nYou asked us to keep scoring under 8.75 ms per 1,000 orders.\n")
        code, res = run(hfroot, "--audit", hmd)
        check("a number the user never gave is still caught", code == 1 and [u["number"] for u in res["untraced"]] == ["8.75"], res)
        json.dump({"checkpoint_1": {"user_input": [{"id": "U1", "verbatim": "Keep scoring under 8.75 ms per 1,000 orders."}]}},
                  open(os.path.join(hfroot, "06_reports", "human_feedback.json"), "w"))
        code, res = run(hfroot, "--audit", hmd)
        check("a number from the user's own words at this stage's checkpoints traces", code == 0, res)

        print("Rendering")
        bad_tpl = os.path.join(tmp, "bad.html")
        open(bad_tpl, "w").write("<html>no marker</html>")
        r = fresh(src, tmp, "badtpl")
        code, res = run(r, "--template", bad_tpl)
        check("a template without the data marker is refused", code == 1 and "marker" in json.dumps(res).lower() or "DAG_DATA" in json.dumps(res))
        if os.path.exists(CHROME):
            page = os.path.join(root, "06_reports", "experimentation_dag.html")
            dom = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--virtual-time-budget=4000", "--dump-dom",
                                  "file://" + page], capture_output=True, text=True, timeout=120).stdout
            n_nodes = len(re.findall(r'class="node t-', dom))
            check("the page renders every node in headless Chrome", n_nodes == len(dag["nodes"]), f"{n_nodes} of {len(dag['nodes'])}")
            check("the page renders every edge", len(re.findall(r'class="edge', dom)) == len(dag["edges"]))
            check("the inspector shows the overview", "DAG data rules passed" in dom)
            dom2 = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--virtual-time-budget=4000", "--dump-dom",
                                   "file://" + page + "#node=" + fin["experiment_id"]], capture_output=True, text=True, timeout=120).stdout
            check("a deep link opens a run's inspector with its charts", "Why this run was started" in dom2 and "ROC curve (validation)" in dom2)
            dom3 = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--virtual-time-budget=4000", "--dump-dom",
                                   "file://" + page + "#mode=winner"], capture_output=True, text=True, timeout=120).stdout
            win_edges = len(re.findall(r'class="edge[^"]*\bwin\b', dom3))
            check("'Winning path' numbers the route, draws its edges, and opens what success means, the race with intervals, and the decision steps",
                  len(re.findall(r'class="stepn"', dom3)) == len(dag["winning_path"]["nodes"]) and win_edges == len(dag["winning_path"]["edges"])
                  and "The final race" in dom3 and "How the selection decided" in dom3 and "[object " not in dom3
                  and "What success means (agreed before any result was read)" in dom3 and "lines: 95% interval" in dom3
                  and all(b in dom3 for b in ("BM1", "BM2", "BM3")),
                  f"steps {len(re.findall(r'class=.stepn.', dom3))}, edges {win_edges}")
            sp_ = dag["selection_process"]
            fn = re.findall(r'class="fn">(\d+)<', dom3)
            check("the winner panel opens with the decision in brief: the agreed metrics, the recorded statement word for word, "
                  "and a funnel from every candidate down to the one selected",
                  dom3.index("The decision in brief") < dom3.index("What success means")
                  and dag["final_selection"]["selection_reason"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") in dom3
                  and fn and int(fn[0]) == len(sp_["candidates"]) and fn[-1] == "1"
                  and all(int(a) >= int(b) for a, b in zip(fn, fn[1:])), fn)
            hpage = os.path.join(hfroot, "06_reports", "experimentation_dag.html")
            dom4 = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--virtual-time-budget=4000", "--dump-dom",
                                   "file://" + hpage + "#mode=winner"], capture_output=True, text=True, timeout=120).stdout
            shown = dom4.split("What the user told us</h3>", 1)[-1].split("<h3>", 1)[0] if "What the user told us</h3>" in dom4 else ""
            check("the winner panel shows what the user told the decision, verbatim, and the open conflict, "
                  "leaving out 'nothing to add' replies",
                  "Scoring must take under 7 ms per 1,000 orders." in shown and "before any result was read" in shown
                  and "the user prefers a tree model" in shown and "Nothing to add." not in shown, shown[:300])
            tied = [c["experiment_id"] for c in dag["selection_process"]["candidates"]
                    if c["within_tie_margin"] and c["experiment_id"] != dag["selection_process"]["selected_experiment_id"]]
            check("runs tied with the winner carry a '≈ tied' badge", dom.count("≈ tied") >= len(tied) > 0, tied)
        else:
            print("  skip  Chrome not found: render checks skipped")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
