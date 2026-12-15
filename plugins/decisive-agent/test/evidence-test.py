#!/usr/bin/env python3
"""Tests for scripts/evidence.py.

On a temporary copy of the sample experiment registry and test/fixtures/criteria.json, it checks:
  - the numpy metrics equal scikit-learn's (when it is installed), ties included;
  - every recorded validation metric is reproduced, and a tampered registry is refused;
  - the bootstrap is deterministic, and the gates, contenders and rule outcome follow their written definitions;
  - --check-criteria catches unknown metrics, misquotes, untraceable sources and missing agreed metrics;
  - the audit catches invented numbers and accepts rounding, percentages and points;
  - --check-decision accepts a valid decision and rejects 13 broken ones;
  - scripts/run_grocery_experiments.py --finalize acts on the decision, and build_dag.py builds from the result
    (needs scikit-learn and data/grocery_delivery.db; skipped without them).
"""
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
PLUGIN = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(PLUGIN))
FIXTURE = os.path.join(REPO, "test", "fixtures", "grocery")  # the grocery example
SCRIPT = os.path.join(PLUGIN, "scripts", "evidence.py")
SAMPLE = os.path.join(FIXTURE, "modelling & experimentation")
spec = importlib.util.spec_from_file_location("evidence", SCRIPT)
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))


def project():
    """A temporary project: brief, formulation and a copy of the registry without later outputs."""
    tmp = tempfile.mkdtemp()
    for d in ("briefs", "formulations"):
        shutil.copytree(os.path.join(FIXTURE, d), os.path.join(tmp, d))
    root = os.path.join(tmp, "modelling & experimentation")
    shutil.copytree(SAMPLE, root, ignore=shutil.ignore_patterns("04_models", "05_selection", "06_reports"))
    os.makedirs(os.path.join(root, *E.DECISION_DIR.split(os.sep)), exist_ok=True)
    shutil.copy(os.path.join(HERE, "fixtures", "criteria.json"), os.path.join(root, E.DECISION_DIR, "criteria.json"))
    return tmp, root


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        if isinstance(obj, str):
            fh.write(obj)
        else:
            json.dump(obj, fh, indent=1)


def feedback(cp2="completed"):
    """A complete human feedback record: the user's checkpoint-1 limit and a checkpoint-2 'nothing to add'."""
    return {"checkpoint_1": {"status": "completed", "question": "q", "pending_items": [], "incorporated_requirements": [],
                             "user_input": [{"id": "U1", "verbatim": "Scoring must take under 6.5 ms per 1,000 orders.",
                                             "kind": "requirement", "affects": "gates", "handling": "a gate"}]},
            "checkpoint_2": {"status": cp2, "question": "q", "summary_presented": "s", "modifications_requested": [],
                             "incorporated_changes": [], "pending_items": [],
                             "user_input": [{"id": "U2", "verbatim": "Nothing to add.", "kind": "no_additional_input",
                                             "affects": "", "handling": ""}] if cp2 == "completed" else []},
            "user_requirements": [{"id": "UR1", "from": "U1", "requirement": "scoring under 6.5 ms per 1,000 orders",
                                   "status": "incorporated", "where": "criteria gates"}],
            "inherited_from_upstream": [], "priority_decisions": [], "unresolved_conflicts": []}


def valid_decision(ev):
    """A decision, memo and assessments that follow the rule outcome, built from the evidence."""
    cands = {c["experiment_id"]: c for c in ev["candidates"]}
    sid = ev["rule_outcome"]["experiment_id"]
    s = cands[sid]
    rej = []
    for fam, best in ev["best_by_family"].items():
        if fam == s["model_family"]:
            continue
        c = cands[best]
        cat = "inferior" if c["selection_value"] < s["selection_value"] else "computationally_expensive"
        rej.append({"model_family": fam, "best_experiment_id": best, "category": cat,
                    "strongest_result": f"{best} reached {c['selection_value']} recall at the budget.",
                    "limitation": f"It trains in {c['cost']['train_seconds']} s.", "reason": "It lost the tie-break."})
    steps = [{"name": st["name"], "result": st["result"], "text": st["text"]} for st in ev["rule_outcome"]["steps"]]
    dec = {"status": "approved", "selected_experiment_id": sid,
           "selection_statement": f"We agreed BM1, BM2 and BM3. On recall at a 10% alert budget, which serves BM1, "
                                  f"we select {sid}: {s['selection_value']}.",
           "reasoning_steps": steps, "rejected": rej, "follows_rule_outcome": True, "deviation": None,
           "risks": ["The alert budget is an assumption."], "no_model_reason": None,
           "analyst_findings": {a: "See the assessment." for a in E.ANALYSTS}, "human_feedback": feedback()}
    memo = "\n".join([
        "# Model selection", "",
        "## What success means (agreed before any result was read)", "BM1, BM2 and BM3. Selection metric: recall at a 10% alert budget.", "",
        "## The evidence", f"{sid}: {s['selection_value']} {s['selection_ci']}.", "",
        "## What the analysts found", "Performance, robustness and operations agree.", "",
        "## The decision", f"We select {sid}.", "",
        "## Why not the others", "They lost.", "",
        "## Risks and what would change the decision", "The budget.", "",
        "## Traceability", "evidence.json", ""])
    assess = {a: {"analyst": a, "question": "q", "summary": f"{sid} leads at {s['selection_value']}.", "findings": [],
                  "favoured": [sid], "concerns": [], "by_family": {}} for a in E.ANALYSTS}
    return dec, memo, assess


def put_decision(root, dec, memo, assess):
    d = os.path.join(root, E.DECISION_DIR)
    write(os.path.join(d, "decision.json"), dec)
    write(os.path.join(d, "decision.md"), memo)
    if dec.get("human_feedback") is not None:
        write(os.path.join(d, "human_feedback.json"), dec["human_feedback"])
    for a, doc in assess.items():
        write(os.path.join(d, "assessments", f"{a}.json"), doc)


def main():
    np = E.np_()
    # 1. numpy metrics against scikit-learn
    try:
        from sklearn.metrics import average_precision_score, roc_auc_score
        rng = np.random.default_rng(0)
        ok = True
        for trial in range(20):
            n = int(rng.integers(50, 3000))
            y = (rng.random(n) < rng.uniform(0.05, 0.5)).astype(np.int64)
            p = np.round(rng.random(n), int(rng.integers(1, 4)))       # rounding makes ties
            p = E.clip(p)
            ok &= abs(E.average_precision(y, p) - average_precision_score(y, p)) < 1e-10
            ok &= abs(E.roc_auc(y, p) - roc_auc_score(y, p)) < 1e-10
        check("numpy PR-AUC and ROC-AUC equal scikit-learn's on 20 random sets with ties", ok)
    except ImportError:
        print("SKIP scikit-learn comparison (not installed)")

    tmp, root = project()
    cwd = os.getcwd()
    os.chdir(tmp)
    try:
        # 2. evidence on the sample
        ev = E.compute(root, tmp, resamples=200)
        check("evidence reproduces every recorded metric and writes evidence.json",
              os.path.exists(os.path.join(root, E.DECISION_DIR, "evidence.json")) and ev["metrics_verified"]["runs"] >= 2)
        ev2 = E.compute(root, tmp, resamples=200)
        check("the bootstrap is deterministic", [c["selection_ci"] for c in ev["candidates"]] ==
              [c["selection_ci"] for c in ev2["candidates"]])
        check("each interval contains its point value",
              all(c["selection_ci"][0] <= c["selection_value"] <= c["selection_ci"][1] for c in ev["candidates"]))
        reg = [json.loads(l) for l in open(os.path.join(root, "03_experiments", "registry.jsonl")) if l.strip()]
        rk = ev["selection_metric"]["registry_key"]
        check("selection values equal the registry's recorded metric",
              all(c["selection_value"] == next(r for r in reg if r["experiment_id"] == c["experiment_id"])["validation"]["metrics"][rk]
                  for c in ev["candidates"]), rk)
        gate_ok = all(gt["passed"] == (gt["value"] <= gt["limit"] if gt["direction"] == "at_most" else gt["value"] >= gt["limit"])
                      for c in ev["candidates"] for gt in c["gates"])
        check("every gate's pass or fail agrees with its value and limit", gate_ok)
        check("eligible means every gate passed", all(c["eligible"] == all(g["passed"] for g in c["gates"]) for c in ev["candidates"]))
        best = next(c for c in ev["candidates"] if c["experiment_id"] == ev["best_eligible"])
        check("the best eligible run has the highest selection value among eligible runs",
              best["selection_value"] == max(c["selection_value"] for c in ev["candidates"] if c["eligible"]))
        thr = ev["meaningful_difference"]["threshold"]
        check("meaningfully worse = behind by the threshold and the interval below 0",
              all(c["meaningfully_worse_than_best"] == (-c["diff_vs_best"] >= thr and c["diff_ci"][1] < 0) for c in ev["candidates"]))
        check("contenders are eligible, not meaningfully worse and beat the baseline",
              set(ev["contenders"]) == {c["experiment_id"] for c in ev["candidates"] if c["eligible"] and
                                        not c["meaningfully_worse_than_best"] and c["vs_baseline"]["meets_requirement"]})
        check("the rule outcome is a contender and the tie-break's first", ev["rule_outcome"]["experiment_id"] in ev["contenders"]
              and ev["rule_outcome"]["steps"][-1]["result"] == [ev["rule_outcome"]["experiment_id"]])
        check("failed runs are reported, not scored", ev["failed_runs"] and all(
            f["experiment_id"] not in {c["experiment_id"] for c in ev["candidates"]} for f in ev["failed_runs"]))
        check("the summary prints without error and names the rule outcome",
              str(ev["rule_outcome"]["experiment_id"]) in E.summary(ev))

        # 3. a tampered registry is refused
        rp = os.path.join(root, "03_experiments", "registry.jsonl")
        orig = open(rp).read()
        bad = [json.loads(l) for l in orig.splitlines() if l.strip()]
        done = next(r for r in bad if r["role"] == "experiment" and r["status"] == "completed")
        done["validation"]["metrics"]["pr_auc"] = round(done["validation"]["metrics"]["pr_auc"] + 0.01, 4)
        write(rp, "\n".join(json.dumps(r) for r in bad) + "\n")
        try:
            E.compute(root, tmp, resamples=10)
            check("a registry metric that the scores don't reproduce is refused", False)
        except E.Refused as e:
            check("a registry metric that the scores don't reproduce is refused", "reproduce" in str(e))
        write(rp, orig)

        # 4. criteria checks
        cp = os.path.join(root, E.DECISION_DIR, "criteria.json")
        good = json.load(open(cp))
        check("the fixture criteria pass", E.check_criteria(root, tmp) == [], E.check_criteria(root, tmp))
        broken = {
            "an unknown gate metric": lambda c: c["gates"].append({"metric": "f1", "direction": "at_least", "limit": 0.5,
                                                                   "why": "x", "traces_to": ["BM1"]}),
            "a misquoted selection metric": lambda c: c["selection_metric"].update(quote="This is the best metric for everything we do"),
            "an untraceable traces_to": lambda c: c["selection_metric"].update(traces_to=["BM99"]),
            "a missing agreed metric (BM3)": lambda c: c.update(agreed_success_metrics=c["agreed_success_metrics"][:2]),
            "a lower-is-better selection metric": lambda c: c["selection_metric"].update(name="brier"),
            "no tie-break": lambda c: c.update(tie_break_order=[]),
            "not written before results": lambda c: c.update(written_before_results=False),
        }
        for name, mut in broken.items():
            c = copy.deepcopy(good)
            mut(c)
            write(cp, c)
            check(f"--check-criteria rejects {name}", E.check_criteria(root, tmp))
        write(cp, good)
        # the user's checkpoint-1 input: a source the criteria must use or decline
        hfp = os.path.join(root, E.DECISION_DIR, "human_feedback.json")
        write(hfp, feedback("pending"))
        errs = E.check_criteria(root, tmp)
        check("--check-criteria rejects criteria that ignore the user's checkpoint-1 input",
              any("neither used nor declined" in e for e in errs) and any("human_feedback.json in sources" in e for e in errs), errs)
        c = copy.deepcopy(good)
        c["sources"] = c["sources"] + ["modelling & experimentation/05_selection/decision/human_feedback.json"]
        c["gates"].append({"metric": "predict_ms_per_1k_rows", "direction": "at_most", "limit": 6.5,
                           "why": "The user's limit.", "quote": "Scoring must take under 6.5 ms per 1,000 orders.", "traces_to": ["U1", "UR1"]})
        c["user_input"] = [{"id": "U1", "used_in": "gates[-1]"}]
        write(cp, c)
        errs = E.check_criteria(root, tmp)
        check("criteria that quote the user verbatim, trace to U1 and record its use pass", errs == [], errs)
        c["user_input"] = [{"id": "U1", "declined_because": "no source supports it"}]
        c["gates"].pop()
        write(cp, c)
        check("a contribution may be declined, with a reason", E.check_criteria(root, tmp) == [], E.check_criteria(root, tmp))
        os.remove(hfp)
        write(cp, good)
        ev = E.compute(root, tmp, resamples=200)

        # 5. the audit
        pool = E.evidence_pool(root)
        s = best["selection_value"]
        check("the audit accepts values, rounding and percentages",
              not E.untraced(f"{s} and {round(s, 2)} and {s * 100:.1f}% at a 10% budget over 2026-09-01", pool))
        check("the audit accepts a difference written in points",
              not E.untraced(f"{abs(best['vs_baseline']['diff']) * 100:.1f} points", pool))
        check("the audit flags invented numbers", E.untraced("recall 0.4123 and 77%", pool) == ["0.4123", "77%"])

        # 6. decision checks
        dec, memo, assess = valid_decision(ev)
        put_decision(root, dec, memo, assess)
        errs = E.check_decision(root)
        check("a decision that follows the rules passes --check-decision", errs == [], errs)
        cands = {c["experiment_id"]: c for c in ev["candidates"]}
        inelig = next((c["experiment_id"] for c in ev["candidates"] if not c["eligible"]), None)
        worse = next((c["experiment_id"] for c in ev["candidates"] if c["meaningfully_worse_than_best"] and c["eligible"]), None)
        sid = dec["selected_experiment_id"]
        other = next(x for x in dec["rejected"])

        def dev(d, eid):
            d.update(selected_experiment_id=eid, follows_rule_outcome=False,
                     deviation={"rule_outcome": sid, "why": "test"},
                     selection_statement=d["selection_statement"].replace(sid, eid))
            d["rejected"] = [x for x in d["rejected"] if x["model_family"] != cands[eid]["model_family"]] + \
                ([] if cands[eid]["model_family"] == cands[sid]["model_family"] else
                 [{"model_family": cands[sid]["model_family"], "best_experiment_id": sid, "category": "inferior",
                   "strongest_result": "x", "limitation": "x", "reason": "x"}])

        cases = {
            "selecting a run that fails a gate": lambda d, m, a: dev(d, inelig) if inelig else None,
            "selecting a run meaningfully worse than the best": lambda d, m, a: dev(d, worse) if worse else None,
            "a deviation without a reason": lambda d, m, a: d.update(selected_experiment_id=next(
                x for x in ev["contenders"] if x != sid), follows_rule_outcome=True),
            "a missing family in rejected": lambda d, m, a: d["rejected"].pop(),
            "an 'overfitted' category for a run that passes the overfitting gate":
                lambda d, m, a: other.update(category="overfitted"),
            "a statement that doesn't name the agreed success metric": lambda d, m, a: d.update(
                selection_statement=f"We select {sid} on recall at the alert budget."),
            "a statement that doesn't name the selection metric": lambda d, m, a: d.update(
                selection_statement=f"For BM1 we select {sid}."),
            "an invented number in decision.json": lambda d, m, a: d["risks"].append("Recall could fall to 0.2222."),
            "a memo missing a section": lambda d, m, a: None,
            "a memo with an invented number": lambda d, m, a: None,
            "a memo whose success section omits BM2": lambda d, m, a: None,
            "a missing assessment": lambda d, m, a: a.pop("robustness"),
            "criteria changed after the evidence": lambda d, m, a: None,
            "a decision with no feedback record": lambda d, m, a: d.pop("human_feedback"),
            "a decision written before checkpoint 2 was answered": lambda d, m, a: d.update(human_feedback=feedback("pending")),
        }
        memo_mut = {"a memo missing a section": lambda m: m.replace("## Why not the others", "## Others"),
                    "a memo with an invented number": lambda m: m.replace("They lost.", "They lost by 0.0777."),
                    "a memo whose success section omits BM2": lambda m: m.replace("BM1, BM2 and BM3", "BM1 and BM3")}
        expect = {"selecting a run that fails a gate": "fails an agreed gate",
                  "selecting a run meaningfully worse than the best": "meaningfully worse",
                  "a deviation without a reason": "set follows_rule_outcome false",
                  "a missing family in rejected": "exactly once",
                  "an 'overfitted' category for a run that passes the overfitting gate": "passes the overfitting gate",
                  "a statement that doesn't name the agreed success metric": "must name the success metric",
                  "a statement that doesn't name the selection metric": "must name the agreed selection metric",
                  "an invented number in decision.json": "0.2222",
                  "a memo missing a section": "needs a section '## Why not the others'",
                  "a memo with an invented number": "0.0777",
                  "a memo whose success section omits BM2": "must name agreed success metric BM2",
                  "a missing assessment": "assessments/robustness.json is missing",
                  "criteria changed after the evidence": "criteria.json changed",
                  "a decision with no feedback record": "must record both checkpoints",
                  "a decision written before checkpoint 2 was answered": "must record both checkpoints"}
        for name, mut in cases.items():
            d, m, a = valid_decision(ev)
            other = next(x for x in d["rejected"])
            if mut(d, m, a) is None and name in ("selecting a run that fails a gate", "selecting a run meaningfully worse than the best") \
                    and not (inelig if "gate" in name else worse):
                print(f"SKIP --check-decision rejects {name} (no such run in the sample)")
                continue
            m = memo_mut.get(name, lambda x: x)(m)
            shutil.rmtree(os.path.join(root, E.DECISION_DIR, "assessments"), ignore_errors=True)
            put_decision(root, d, m, a)
            if name == "criteria changed after the evidence":
                c = copy.deepcopy(good)
                c["meaningful_difference"]["threshold"] = 0.02
                write(cp, c)
            errs = E.check_decision(root)
            want = expect[name]
            check(f"--check-decision rejects {name}", any(want in e for e in errs), errs or "passed")
            write(cp, good)

        d, m, a = valid_decision(ev)
        put_decision(root, d, m, a)
        f2 = feedback()
        f2["checkpoint_1"]["user_input"][0]["verbatim"] = "Something else."
        write(os.path.join(root, E.DECISION_DIR, "human_feedback.json"), f2)
        errs = E.check_decision(root)
        check("--check-decision rejects a record that differs from human_feedback.json",
              any("differs from human_feedback.json" in e for e in errs), errs or "passed")
        write(os.path.join(root, E.DECISION_DIR, "human_feedback.json"), d["human_feedback"])
        check("a number the user stated (6.5 ms) counts as traced; one they didn't (7.5 ms) doesn't",
              not E.untraced("You asked for under 6.5 ms.", E.evidence_pool(root))
              and E.untraced("You asked for under 7.5 ms.", E.evidence_pool(root)) == ["7.5"])

        # 7. finalize and the DAG
        db = os.path.join(FIXTURE, "data", "grocery_delivery.db")
        try:
            import sklearn  # noqa: F401
            have_sk = True
        except ImportError:
            have_sk = False
        if os.path.exists(db) and have_sk:
            # the fixture's record has checkpoint-1 input, so the criteria must account for it
            c = copy.deepcopy(good)
            c["sources"] = c["sources"] + ["modelling & experimentation/05_selection/decision/human_feedback.json"]
            c["user_input"] = [{"id": "U1", "declined_because": "a test fixture"}]
            write(cp, c)
            ev = E.compute(root, tmp, resamples=200)
            d, m, a = valid_decision(ev)
            shutil.rmtree(os.path.join(root, E.DECISION_DIR, "assessments"), ignore_errors=True)
            put_decision(root, d, m, a)
            r = subprocess.run([sys.executable, os.path.join(FIXTURE, "scripts", "run_grocery_experiments.py"), "--finalize",
                                "--out", root, "--db", db], capture_output=True, text=True)
            sel_path = os.path.join(root, "05_selection", "selection.json")
            ok = r.returncode == 0 and os.path.exists(sel_path)
            check("--finalize acts on the decision and writes selection.json", ok, r.stdout[-300:] + r.stderr[-300:])
            if ok:
                sel = json.load(open(sel_path))
                sp = sel["selection_process"]
                check("selection.json records the agreed criteria, the selection metric and each candidate's interval",
                      sp["criteria"]["selection_metric"]["name"] == "recall_at_budget" and sp["selection_metric"] == rk
                      and all(c.get("selection_ci") for c in sp["candidates"]))
                check("selection.json carries the decision's human feedback record for the DAG",
                      sp.get("human_feedback") == d["human_feedback"])
                check("the final selection is the decided run, with test metrics",
                      sel["final_selection"]["experiment_id"] == d["selected_experiment_id"] and sel["final_selection"]["test_metrics"])
                b = subprocess.run([sys.executable, os.path.join(REPO, "plugins", "experimentation-dag-agent", "scripts", "build_dag.py"),
                                    "--root", root], capture_output=True, text=True)
                check("build_dag.py builds the DAG from the finalized decision", b.returncode == 0, b.stdout[-400:] + b.stderr[-300:])
        else:
            print("SKIP --finalize and DAG build (needs scikit-learn and data/grocery_delivery.db)")
    finally:
        os.chdir(cwd)
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
