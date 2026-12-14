#!/usr/bin/env python3
"""Build the experimentation DAG from the experiment registry, check it, and render it.

    python3 build_dag.py [--root "modelling & experimentation"]
        writes <root>/06_reports/experimentation_dag.json and experimentation_dag.html
    python3 build_dag.py --digest [--family F[,F...]] [--root ...]
        prints the built DAG JSON without chart data: the fields a summary needs, small enough to read at once.
        If the runs would make it too long for one tool output, it leaves them out and names the families;
        --family F[,F...] then prints those families' runs.
    python3 build_dag.py --audit "<root>/06_reports/model_comparison.md" [--root ...]
        checks that every number in the summary appears in experimentation_dag.json

It reads only the registry contract (reference/registry-contract.md): 01_plan/modelling_plan.json,
03_experiments/registry.jsonl and the files its records name, and 05_selection/selection.json if present.
It writes only <root>/06_reports/. Standard library only.

Every value in the DAG is copied from those files. The builder computes only counts, the difference between
a run's primary metric and its parent's (two recorded values), and whether each artifact file exists.
Hard checks (the DAG data rules) stop the build and write nothing. Gaps, such as a run with no recorded
reason, are kept in the JSON and shown on the page, with null in place of the missing value.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

VERSION = "0.4.0"
HERE = os.path.dirname(os.path.realpath(__file__))
TEMPLATE = os.path.join(os.path.dirname(HERE), "templates", "dag-template.html")
DEFAULT_ROOT = "modelling & experimentation"
REPORTS = "06_reports"
CURVE_KEYS = ("roc", "pr", "calibration", "confusion", "learning_curve", "learning_curve_metric")
# A number is read whole, with any unit letters after it ignored: "5.61s" is 5.61, not 5.
NUM = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d)(?!\.\d)")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?")


class BuildError(Exception):
    pass


DIGEST_LIMIT = 24000      # characters; Claude Code shows about 30,000 of a command's output
RUN_FIELDS = ("experiment_id", "model_name", "family", "status", "parent_experiment_id", "changes", "launch_reason",
              "expected_improvement", "observations", "overfitting", "improvement_vs_parent", "training_warnings",
              "error", "conclusion")


def digest(dag, family=None, limit=DIGEST_LIMIT):
    """The DAG without chart data or repeated detail: the top-level sections, and per run only RUN_FIELDS.
    Values are copied as they are; nothing is computed. Null and empty fields are left out.
    With family (one family, or several separated by commas), only those families' runs. Without it, if the
    whole digest would pass limit characters, the runs are left out, and the families are listed with
    batches: comma-separated groups of families whose runs fit in one output, each to be read with --family."""
    runs = [{k: n[k] for k in RUN_FIELDS if n.get(k) not in (None, [], {})}
            for n in dag["nodes"] if n.get("experiment_id") and n["node_id"] == n["experiment_id"]]
    families = list(dict.fromkeys(r.get("family") for r in runs))
    if family is not None:
        wanted = [f.strip() for f in family.split(",") if f.strip()]
        unknown = [f for f in wanted if f not in families]
        if unknown or not wanted:
            return {"status": "error", "error": f"no runs in family '{', '.join(unknown) or family}'", "families": families}
        return {"family": ",".join(wanted), "runs": [r for r in runs if r.get("family") in wanted]}
    v = dag["validation"]
    out = {k: dag[k] for k in ("dag_metadata", "model_comparison", "rejected_models", "final_selection", "gaps")}
    out["validation"] = {"passed": v["passed"], "checks_passed": f"{sum(c['passed'] for c in v['checks'])}/{len(v['checks'])}",
                         "failed": [c for c in v["checks"] if not c["passed"]]}
    sp = dag.get("selection_process")
    if sp:
        cr = sp.get("criteria") or {}
        out["selection"] = {
            "decided_by": sp.get("decided_by"), "decision_file": sp.get("decision_file"),
            "selection_metric": sp.get("selection_metric"), "tie_margin": sp.get("tie_margin"), "tie_break": sp.get("tie_break"),
            "agreed_success_metrics": [{k: m.get(k) for k in ("id", "name", "measurable_offline")} for m in cr.get("agreed_success_metrics") or []],
            "selection_metric_why": (cr.get("selection_metric") or {}).get("why"),
            "gates": [{k: x.get(k) for k in ("metric", "direction", "limit")} for x in cr.get("gates") or []],
            "baseline_requirement": {k: (cr.get("baseline_requirement") or {}).get(k) for k in ("metric", "min_margin", "must_be_significant")},
            "candidates": [{k: c.get(k) for k in ("experiment_id", "selection_value", "selection_ci", "diff_vs_best", "eligible",
                                                  "within_tie_margin", "outcome") if c.get(k) is not None} for c in sp.get("candidates") or []],
            "steps": [{k: st.get(k) for k in ("name", "result", "text")} for st in sp.get("steps") or []],
            "rule_outcome": sp.get("rule_outcome"), "deviation": sp.get("deviation"),
            "selected_experiment_id": sp.get("selected_experiment_id")}
        hf = sp.get("human_feedback") or {}
        if hf:      # what the user told the decision stage: carry its requirements and open conflicts forward
            out["selection"]["human_feedback"] = {
                "user_input": [{k: i.get(k) for k in ("id", "verbatim", "kind", "handling")}
                               for cp in ("checkpoint_1", "checkpoint_2") for i in (hf.get(cp) or {}).get("user_input") or []
                               if isinstance(i, dict)],
                "user_requirements": hf.get("user_requirements") or [],
                "unresolved_conflicts": hf.get("unresolved_conflicts") or []}
        out["selection"] = {k: v for k, v in out["selection"].items() if v not in (None, [], {})}
    out["runs"] = runs
    if len(json.dumps(out, separators=(",", ":"), ensure_ascii=False)) > limit:
        batches, size = [], 0
        for f in families:
            n = len(json.dumps([r for r in runs if r.get("family") == f], separators=(",", ":"), ensure_ascii=False))
            if batches and size + n <= limit:
                batches[-1].append(f)
                size += n
            else:
                batches.append([f])
                size = n
        out["runs"] = {"omitted": "too long for one output with the rest; run --digest --family <batch> for each batch",
                       "families": families, "batches": [",".join(b) for b in batches]}
    return out


# ----------------------------------------------------------------------------- reading

def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def read_json(path, what):
    try:
        with open(path) as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise BuildError(f"{what} not found: {path}")
    except ValueError as e:
        raise BuildError(f"{what} is not valid JSON ({path}): {e}")


def read_registry(path):
    if not os.path.exists(path):
        raise BuildError(f"experiment registry not found: {path}")
    records = []
    with open(path) as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except ValueError as e:
                raise BuildError(f"registry line {n} is not valid JSON: {e}")
    if not records:
        raise BuildError("the experiment registry is empty: there are no executed experiments to draw")
    return records


def g(d, *keys):
    """Nested get that returns None for anything missing."""
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


# ----------------------------------------------------------------------------- numbers

def numbers_in_text(text):
    out = set()
    for m in NUM.finditer(DATE.sub(" ", text)):
        try:
            out.add(float(m.group().replace(",", "")))
        except ValueError:
            pass
    return out


def numbers_in(obj, skip=()):
    """Every number in a structure: numeric leaves, numbers written inside strings, and list lengths."""
    out = set()
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, str):
        out |= numbers_in_text(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in skip:
                out |= numbers_in(v, skip)
    elif isinstance(obj, list):
        out.add(float(len(obj)))
        for v in obj:
            out |= numbers_in(v, skip)
    return out


def traces(token, pool):
    """Does a number as written (e.g. '0.5633', '31.1%', '2,000') match a value in pool at its precision?"""
    pct = token.endswith("%")
    t = token.rstrip("%").replace(",", "")
    try:
        x = float(t)
    except ValueError:
        return True
    d = len(t.split(".")[1]) if "." in t else 0
    for v in pool:
        for cand in ((v, v * 100) if pct else (v,)):
            if d == 0:
                if cand == x or (pct and round(cand) == x):
                    return True
            elif round(cand, d) == x or abs(cand - x) < 10 ** -(d + 6):
                return True
    return False


def untraced(text, pool):
    text = DATE.sub(" ", text)
    bad = []
    for m in re.finditer(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d)(?!\.\d)%?", text):
        tok = m.group().lstrip("+")
        # a difference may be written with its sign ("-0.0184") or as a size with the direction in words
        # ("trails by 0.0184"): either traces to the recorded signed value
        mag = tok.lstrip("-")
        if traces(tok, pool) or traces(mag, pool) or traces("-" + mag, pool):
            continue
        bad.append(m.group())
    return bad


# ----------------------------------------------------------------------------- building

def artifact_entry(root, kind, path):
    return {"kind": kind, "path": path, "exists": bool(path) and os.path.exists(os.path.join(root, path))}


def build(root):
    root = os.path.abspath(root)
    plan_path = os.path.join(root, "01_plan", "modelling_plan.json")
    reg_path = os.path.join(root, "03_experiments", "registry.jsonl")
    sel_path = os.path.join(root, "05_selection", "selection.json")
    plan = read_json(plan_path, "modelling plan")
    records = read_registry(reg_path)
    selection = read_json(sel_path, "selection") if os.path.exists(sel_path) else None
    gaps, failures = [], []

    def gap(where, message):
        gaps.append({"where": where, "message": message})

    pm = g(plan, "primary_metric", "name")
    rules = plan.get("decision_rules") or {}
    improve_t = rules.get("improvement_threshold")
    families = plan.get("candidate_algorithms") or []
    fam_by = {f.get("model_family"): f for f in families}
    ids = [r.get("experiment_id") for r in records]
    by_id = {r.get("experiment_id"): r for r in records}
    baseline_recs = [r for r in records if r.get("role") == "baseline"]
    exps = [r for r in records if r.get("role") != "baseline"]

    # ---- hard data rules on the registry itself
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        failures.append(f"duplicate experiment IDs in the registry: {', '.join(map(str, dup))}")
    if any(not i for i in ids):
        failures.append("a registry record has no experiment_id")
    for r in exps:
        f = r.get("model_family")
        if f not in fam_by:
            failures.append(f"{r.get('experiment_id')}: model family '{f}' is not a candidate in the modelling plan")
    used = sorted({r.get("model_family") for r in exps})
    cap = plan.get("max_model_families")
    if cap is not None and len(used) > cap:
        failures.append(f"{len(used)} model families were run, more than the plan's maximum of {cap}")
    if cap is not None and len(families) > cap:
        failures.append(f"the plan lists {len(families)} candidate families, more than its own maximum of {cap}")
    for r in records:
        p = r.get("parent_experiment_id")
        if p is not None:
            if p not in by_id:
                failures.append(f"{r.get('experiment_id')}: parent {p} is not in the registry")
            elif by_id[p].get("model_family") != r.get("model_family"):
                failures.append(f"{r.get('experiment_id')}: parent {p} is in a different family")
        if r.get("status") not in ("completed", "failed"):
            failures.append(f"{r.get('experiment_id')}: status '{r.get('status')}' is neither completed nor failed")
        cfg_path = g(r, "artifacts", "config")
        if cfg_path and os.path.exists(os.path.join(root, cfg_path)):
            cfg = read_json(os.path.join(root, cfg_path), f"config of {r.get('experiment_id')}")
            if "hyperparameters" in cfg and cfg["hyperparameters"] != r.get("hyperparameters"):
                failures.append(f"{r.get('experiment_id')}: hyperparameters in the registry differ from {cfg_path}")
    if failures:
        raise BuildError("; ".join(failures))

    sel_final = g(selection, "final_selection") or {}
    selected_id = sel_final.get("experiment_id") if sel_final.get("status") == "approved" else None
    comparison = (selection or {}).get("comparison") or []
    best_by_family = {row.get("model_family"): row.get("best_experiment_id") for row in comparison}

    nodes, edges = [], []

    def edge(source, target, relationship, **kw):
        edges.append({"edge_id": f"EDGE_{len(edges) + 1:03d}", "source_node": source, "target_node": target,
                      "relationship": relationship, **{k: kw.get(k) for k in (
                          "reason_for_transition", "learned_from_previous", "changes_introduced",
                          "expected_improvement", "observed_outcome", "outcome")}})

    # ---- Stage A
    nodes.append({"node_id": "BUSINESS_PROBLEM", "node_type": "business_problem", "stage": "A",
                  "label": "Business & ML problem", "sublabel": plan.get("project"),
                  "details": {k: plan.get(k) for k in ("project", "source_formulation", "ml_problem_id", "business_problem",
                                                       "business_objective", "ml_problem_type", "prediction_target",
                                                       "prediction_unit", "scope_notes")}})
    nodes.append({"node_id": "MODELLING_PLAN", "node_type": "modelling_plan", "stage": "A",
                  "label": "Modelling plan", "sublabel": plan.get("plan_id"),
                  "details": {"plan_id": plan.get("plan_id"), "created_at": plan.get("created_at"),
                              "ml_problem_type": plan.get("ml_problem_type"),
                              "prediction_target": plan.get("prediction_target"),
                              "business_objective": plan.get("business_objective"),
                              "primary_metric": plan.get("primary_metric"),
                              "secondary_metrics": plan.get("secondary_metrics"),
                              "business_metrics": plan.get("business_metrics"),
                              "data_splitting": plan.get("data_splitting"),
                              "baseline_selection": plan.get("baseline"),
                              "candidate_algorithms": [{k: f.get(k) for k in ("model_family", "model_name", "why_shortlisted")}
                                                       for f in families],
                              "max_model_families": cap, "experiment_budget": plan.get("experiment_budget"),
                              "decision_rules": rules, "assumptions": plan.get("assumptions"),
                              "features": plan.get("features")}})
    edge("BUSINESS_PROBLEM", "MODELLING_PLAN", "framed_as",
         reason_for_transition=f"{plan.get('ml_problem_type')}: {plan.get('prediction_target')}")

    def exp_node(r, node_type, stage):
        eid = r.get("experiment_id")
        tr, va = r.get("training") or {}, r.get("validation") or {}
        arts = r.get("artifacts") or {}
        art_list = [artifact_entry(root, k, v) for k, v in arts.items() if isinstance(v, str)]
        for a in art_list:
            if not a["exists"]:
                gap(eid, f"artifact {a['path']} is listed but not on disk")
        curves = None
        cp = arts.get("curves")
        if cp and os.path.exists(os.path.join(root, cp)):
            c = read_json(os.path.join(root, cp), f"curves of {eid}")
            curves = {k: c.get(k) for k in CURVE_KEYS if c.get(k) is not None} or None
        elif r.get("status") == "completed":
            gap(eid, "no curves file, so no charts are shown for this run")
        parent = by_id.get(r.get("parent_experiment_id"))
        imp = None
        if parent is not None and pm:
            cv, pv = g(r, "validation", "metrics", pm), g(parent, "validation", "metrics", pm)
            if r.get("status") == "failed" or parent.get("status") == "failed" or cv is None or pv is None:
                imp = {"parent": parent.get("experiment_id"), "metric": pm, "delta": None, "threshold": improve_t,
                       "improved": None}
            else:
                delta = round(cv - pv, 4)
                imp = {"parent": parent.get("experiment_id"), "metric": pm, "delta": delta, "threshold": improve_t,
                       "improved": None if improve_t is None else delta >= improve_t}
        return {
            "node_id": eid, "node_type": node_type, "stage": stage, "family": r.get("model_family"),
            "label": f"{r.get('model_name')} · {eid}", "model_name": r.get("model_name"), "experiment_id": eid,
            "status": r.get("status"), "parent_experiment_id": r.get("parent_experiment_id"),
            "launched_at": r.get("launched_at"), "finished_at": r.get("finished_at"),
            "dataset_version": r.get("dataset_version"), "split": r.get("split"), "feature_set": r.get("feature_set"),
            "hyperparameters": r.get("hyperparameters"), "changes": r.get("changes"),
            "launch_reason": r.get("launch_reason"), "expected_improvement": r.get("expected_improvement"),
            "training_metrics": tr.get("metrics"), "training_loss": tr.get("loss"),
            "iterations": tr.get("iterations"), "training_duration_s": tr.get("duration_s"),
            "validation_metrics": va.get("metrics"), "validation_loss": va.get("loss"),
            "primary_metric": va.get("primary_metric"),
            "primary_metric_by_period": va.get("primary_metric_by_period"),
            "overfitting": r.get("overfitting"), "cost": r.get("cost"), "complexity": r.get("complexity"),
            "training_warnings": r.get("training_warnings"), "error": r.get("error"),
            "observations": r.get("observed_outcome"), "conclusion": r.get("conclusion"),
            "decision": g(r, "conclusion", "next_step"), "improvement_vs_parent": imp,
            "is_best_in_family": best_by_family.get(r.get("model_family")) == eid,
            "is_selected": eid == selected_id,
            "artifact_paths": art_list, "curves": curves,
        }

    # ---- Stage B
    if baseline_recs:
        b = baseline_recs[0]
        bnode = exp_node(b, "baseline", "B")
        bnode["label"] = f"Baseline · {b.get('experiment_id')}"
        bnode["details"] = plan.get("baseline")
        nodes.append(bnode)
        base_id = b.get("experiment_id")
        edge("MODELLING_PLAN", base_id, "establishes_baseline", reason_for_transition=g(plan, "baseline", "why"),
             observed_outcome=b.get("observed_outcome"))
        if len(baseline_recs) > 1:
            gap("baseline", f"{len(baseline_recs)} baseline runs recorded; the first, {base_id}, is drawn as the baseline "
                            "and the others as ordinary runs")
            exps = [r for r in records if r is not b]
    else:
        base_id = "MODELLING_PLAN"
        gap("baseline", "no baseline run is recorded in the registry")

    # ---- Stage C and D
    for f in families:
        fam = f.get("model_family")
        runs = [r for r in exps if r.get("model_family") == fam]
        nid = f"FAMILY_{fam}"
        nodes.append({"node_id": nid, "node_type": "algorithm_family", "stage": "C", "family": fam,
                      "label": f.get("model_name"), "model_name": f.get("model_name"),
                      "details": {k: f.get(k) for k in ("model_family", "model_name", "why_shortlisted", "assumptions",
                                                        "advantages", "limitations", "expected_to_improve",
                                                        "interpretability")},
                      "experiment_history": [{"experiment_id": r.get("experiment_id"), "status": r.get("status"),
                                              "parent_experiment_id": r.get("parent_experiment_id"),
                                              "primary_metric": g(r, "validation", "primary_metric")} for r in runs],
                      "best_experiment_id": best_by_family.get(fam)})
        edge(base_id, nid, "shortlisted_family", reason_for_transition=f.get("why_shortlisted"))
        if not runs:
            gap(nid, f"{f.get('model_name')} was shortlisted in the plan but no experiment in it was run")
        budget = g(plan, "experiment_budget", "per_family")
        if budget is not None and len(runs) > budget:
            gap(nid, f"{len(runs)} runs exceed the plan's budget of {budget} per family")
        for r in runs:
            nodes.append(exp_node(r, "experiment", "D"))
            eid, pid = r.get("experiment_id"), r.get("parent_experiment_id")
            for key in ("launch_reason", "expected_improvement", "observed_outcome", "conclusion"):
                if r.get(key) in (None, "", [], {}):
                    gap(eid, f"{key} is not recorded in the registry; shown as null")
            if pid is None:
                edge(nid, eid, "first_experiment", reason_for_transition=r.get("launch_reason"),
                     changes_introduced=r.get("changes") or [], expected_improvement=r.get("expected_improvement"),
                     observed_outcome=r.get("observed_outcome"), outcome="first_run")
            else:
                p = by_id[pid]
                n = next(x for x in nodes if x["node_id"] == eid)
                imp = n["improvement_vs_parent"]
                if r.get("status") == "failed":
                    outcome = "failed"
                elif p.get("status") == "failed":
                    outcome = "recovered"
                elif imp is None or imp["delta"] is None:
                    outcome = "not_comparable"
                elif imp["improved"]:
                    outcome = "improved"
                elif imp["delta"] < 0:
                    outcome = "declined"
                else:
                    outcome = "no_meaningful_change"
                edge(pid, eid, "retry_after_failure" if p.get("status") == "failed" else "next_experiment",
                     reason_for_transition=r.get("launch_reason"), learned_from_previous=g(p, "conclusion", "learned"),
                     changes_introduced=r.get("changes") or [], expected_improvement=r.get("expected_improvement"),
                     observed_outcome=r.get("observed_outcome"), outcome=outcome)

    # ---- Stage F
    rejected = [d for d in (selection or {}).get("decisions") or [] if d.get("decision") == "rejected"]
    if selection is None:
        gap("selection", "05_selection/selection.json is not recorded: no comparison or final selection to draw")
    nodes.append({"node_id": "MODEL_COMPARISON", "node_type": "model_comparison", "stage": "F",
                  "label": "Model comparison", "sublabel": None if selection is None else f"{len(comparison)} candidates",
                  "details": {"recorded": selection is not None, "decided_at": g(selection, "decided_at"),
                              "decision_rules": g(selection, "decision_rules"), "comparison": comparison,
                              "runs": [{"experiment_id": r.get("experiment_id"), "model_family": r.get("model_family"),
                                        "model_name": r.get("model_name"), "status": r.get("status"),
                                        "primary_metric": g(r, "validation", "primary_metric"),
                                        "overfitting_flagged": g(r, "overfitting", "flagged")} for r in records]}})
    for fam, best in best_by_family.items():
        if fam == "rule_baseline" or best is None:
            continue
        if best not in by_id:
            raise BuildError(f"selection.json names {best} as best in {fam}, but it is not in the registry")
        edge(best, "MODEL_COMPARISON", "best_in_family",
             reason_for_transition=f"Best recorded {pm} in {g(fam_by, fam, 'model_name') or fam}",
             observed_outcome=by_id[best].get("observed_outcome"))
    sid_ = sel_final.get("experiment_id") if sel_final.get("status") == "approved" else None
    if sid_ in by_id and sid_ not in best_by_family.values():
        fam_ = by_id[sid_].get("model_family")
        edge(sid_, "MODEL_COMPARISON", "selected_run",
             reason_for_transition=(f"The selected run. The best recorded {pm} in "
                                    f"{g(fam_by, fam_, 'model_name') or fam_} is {best_by_family.get(fam_)}'s"),
             observed_outcome=by_id[sid_].get("observed_outcome"))
    for f in families:
        fam = f.get("model_family")
        if best_by_family.get(fam) is None:
            edge(f"FAMILY_{fam}", "MODEL_COMPARISON", "candidate_family",
                 reason_for_transition=f"No best run is recorded for {f.get('model_name')}")
    if selection is not None and not best_by_family:
        gap("selection", "selection.json has no comparison rows")
    for d in rejected:
        fam = d.get("model_family")
        if fam not in fam_by:
            raise BuildError(f"selection.json rejects '{fam}', which is not a family in the plan")
        for k in ("category", "strongest_result", "limitation", "reason"):
            if d.get(k) in (None, ""):
                gap(f"REJECTED_{fam}", f"the rejection's {k} is not recorded")
        nodes.append({"node_id": f"REJECTED_{fam}", "node_type": "rejected_model", "stage": "F", "family": fam,
                      "label": f"Rejected · {g(fam_by, fam, 'model_name')}", "model_name": g(fam_by, fam, "model_name"),
                      "sublabel": d.get("category"), "details": d})
        edge("MODEL_COMPARISON", f"REJECTED_{fam}", "rejected", reason_for_transition=d.get("reason"))

    # ---- Stage G
    final = None
    if sel_final.get("status") == "approved":
        sid = sel_final.get("experiment_id")
        rec = by_id.get(sid)
        if rec is None:
            raise BuildError(f"the selected experiment {sid} is not in the registry")
        if rec.get("status") != "completed":
            raise BuildError(f"the selected experiment {sid} did not complete")
        if sel_final.get("hyperparameters") is not None and sel_final["hyperparameters"] != rec.get("hyperparameters"):
            raise BuildError(f"the selected configuration differs from {sid}'s recorded hyperparameters")
        if sel_final.get("validation_metrics") is not None and sel_final["validation_metrics"] != g(rec, "validation", "metrics"):
            raise BuildError(f"the selection's validation metrics differ from {sid}'s recorded metrics")
        arts = sel_final.get("artifacts") or {}
        art_list = []
        for kind in ("model_weights", "preprocessing", "model_config", "model_card", "training_history"):
            art_list.append(artifact_entry(root, kind, arts.get(kind)) if arts.get(kind) else
                            {"kind": kind, "path": None, "exists": False})
        for p in arts.get("experiment_logs") or []:
            art_list.append(artifact_entry(root, "experiment_log", p))
        for a in art_list:
            if a["path"] is None:
                gap("FINAL_MODEL", f"no {a['kind'].replace('_', ' ')} path is recorded for the selected model")
            elif not a["exists"]:
                gap("FINAL_MODEL", f"artifact {a['path']} is recorded but not on disk")
        test_curves = None
        tcp = sel_final.get("test_curves_path")
        if tcp and os.path.exists(os.path.join(root, tcp)):
            c = read_json(os.path.join(root, tcp), "test curves")
            test_curves = {k: c.get(k) for k in CURVE_KEYS if c.get(k) is not None} or None
        if sel_final.get("test_metrics") is None:
            gap("FINAL_MODEL", "no untouched test results are recorded for the selected model")
        bsc = sel_final.get("business_success_criteria") or {"status": None, "detail": None}
        if bsc.get("status") is None:
            gap("FINAL_MODEL", "whether the business success criteria were met is not recorded")
        final = {"status": "approved", "model_name": sel_final.get("model_name"), "model_family": sel_final.get("model_family"),
                 "experiment_id": sid, "hyperparameters": sel_final.get("hyperparameters"),
                 "feature_set": sel_final.get("feature_set"), "selection_reason": sel_final.get("selection_reason"),
                 "validation_metrics": sel_final.get("validation_metrics"), "test_metrics": sel_final.get("test_metrics"),
                 "baseline_test_metrics": sel_final.get("baseline_test_metrics"),
                 "test_evaluated_at": sel_final.get("test_evaluated_at"),
                 "business_implications": sel_final.get("business_implications"),
                 "known_limitations": sel_final.get("known_limitations"), "business_success_criteria": bsc,
                 "model_weights_path": arts.get("model_weights"), "preprocessing_path": arts.get("preprocessing"),
                 "model_config_path": arts.get("model_config"), "model_card_path": arts.get("model_card"),
                 "training_history_path": arts.get("training_history"), "experiment_logs": arts.get("experiment_logs"),
                 "artifacts": art_list}
        nodes.append({"node_id": "FINAL_MODEL", "node_type": "final_model", "stage": "G", "family": sel_final.get("model_family"),
                      "label": f"Final model · {sid}", "model_name": sel_final.get("model_name"), "experiment_id": sid,
                      "details": final, "test_curves": test_curves})
        edge("MODEL_COMPARISON", "FINAL_MODEL", "selected", reason_for_transition=sel_final.get("selection_reason"))
        nodes.append({"node_id": "ARTIFACTS", "node_type": "artifacts", "stage": "G", "family": sel_final.get("model_family"),
                      "label": "Saved artifacts", "sublabel": f"{sum(a['exists'] for a in art_list)} of {len(art_list)} on disk",
                      "details": {"root": os.path.basename(root), "artifacts": art_list}})
        edge("FINAL_MODEL", "ARTIFACTS", "saved_artifacts",
             reason_for_transition="Where the selected model's weights, preprocessing and records are stored")
    else:
        reason = sel_final.get("reason") if sel_final else "No final selection is recorded."
        final = {"status": "no_model_approved", "reason": reason}
        nodes.append({"node_id": "FINAL_MODEL", "node_type": "no_model_approved", "stage": "G",
                      "label": "No model approved", "details": final})
        edge("MODEL_COMPARISON", "FINAL_MODEL", "no_model_approved", reason_for_transition=reason)

    completed = [r for r in exps if r.get("status") == "completed"]
    meta = {
        "project": plan.get("project"),
        "ml_problem": f"{plan.get('ml_problem_id')}: {plan.get('prediction_target')}" if plan.get("ml_problem_id") else plan.get("prediction_target"),
        "ml_problem_type": plan.get("ml_problem_type"),
        "primary_metric": pm,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": f"experimentation-dag-agent build_dag.py {VERSION}",
        "experimentation_root": os.path.basename(root),
        "sources": {rel: sha256(os.path.join(root, rel)) for rel in (
            "01_plan/modelling_plan.json", "03_experiments/registry.jsonl", "05_selection/selection.json")
            if os.path.exists(os.path.join(root, rel))},
        "planned_model_families": len(families),
        "max_model_families": cap,
        "total_model_families": len(used),
        "total_experiments": len(exps),
        "completed_experiments": len(completed),
        "failed_experiments": len(exps) - len(completed),
        "baseline_runs": len(baseline_recs),
        "selected_model": final.get("model_name"),
        "selected_experiment_id": final.get("experiment_id"),
        "final_status": final["status"],
    }
    process = selection_process(selection, by_id, pm, final, rules, gap) if selection is not None else None
    path = winning_path(edges, final.get("experiment_id")) if final["status"] == "approved" else None
    if final["status"] == "approved" and path is None:
        gap("FINAL_MODEL", "the winning path from the business problem to the artifacts could not be traced")
    dag = {"dag_metadata": meta, "nodes": nodes, "edges": edges, "model_comparison": comparison,
           "rejected_models": rejected, "selection_process": process, "winning_path": path,
           "final_selection": final, "gaps": gaps}
    dag["validation"] = check(dag, records, plan, root)
    for r in exps:
        if r.get("parent_experiment_id") is None or not r.get("launch_reason"):
            continue
        p = by_id[r["parent_experiment_id"]]
        cfg = read_json(os.path.join(root, g(r, "artifacts", "config")), "config") if g(r, "artifacts", "config") and \
            os.path.exists(os.path.join(root, g(r, "artifacts", "config"))) else {}
        pool = (numbers_in(p, skip=("artifacts",)) | numbers_in(rules) | numbers_in(plan.get("experiment_budget"))
                | numbers_in(r.get("hyperparameters")) | numbers_in(r.get("changes")) | numbers_in(cfg))
        bad = untraced(r["launch_reason"], pool)
        if bad:
            gap(r["experiment_id"], f"its recorded reason cites {', '.join(bad)}, which isn't in {p['experiment_id']}'s "
                                    "record, the plan's rules or this run's configuration")
    return dag


def selection_process(selection, by_id, pm, final, rules, gap):
    """selection.json's record of how the selection was made, copied and checked against the runs.
    A value that differs from its run, or a check whose pass/fail contradicts its own value and limit, stops the
    build. A step citing a number found nowhere in the candidates, the baseline or the rules is a gap."""
    sp = selection.get("selection_process")
    if not sp:
        gap("MODEL_COMPARISON", "selection.json doesn't record its selection steps, so the page shows only the "
                                "recorded reason for the final choice")
        return None
    cands = sp.get("candidates") or []
    ids = [c.get("experiment_id") for c in cands]
    for c in cands:
        eid = c.get("experiment_id")
        rec = by_id.get(eid)
        if rec is None or rec.get("status") != "completed":
            raise BuildError(f"selection_process lists {eid} as a candidate, but it is not a completed run in the registry")
        sel_key = sp.get("selection_metric")
        for key, recorded in (("validation_primary", g(rec, "validation", "metrics", pm)),
                              ("train_seconds", g(rec, "cost", "train_seconds")),
                              ("selection_value", g(rec, "validation", "metrics", sel_key) if sel_key else None),
                              ("predict_ms_per_1k_rows", g(rec, "cost", "predict_ms_per_1k_rows")),
                              ("model_size_bytes", g(rec, "cost", "model_size_bytes"))) + tuple(
                              (f"metrics.{k}", g(rec, "validation", "metrics", k)) for k in (c.get("metrics") or {})):
            mine = (c.get("metrics") or {}).get(key[8:]) if key.startswith("metrics.") else c.get(key)
            if mine is not None and recorded is not None and mine != recorded:
                raise BuildError(f"selection_process gives {eid} {key} {mine}, but the registry records {recorded}")
        for ch in c.get("checks") or []:
            v, lim, d = ch.get("value"), ch.get("limit"), ch.get("direction")
            if not isinstance(ch.get("passed"), bool):
                raise BuildError(f"selection_process check '{ch.get('rule')}' for {eid} has no pass/fail")
            if d in ("at_most", "at_least") and isinstance(v, (int, float)) and isinstance(lim, (int, float)):
                if ch["passed"] != (v <= lim if d == "at_most" else v >= lim):
                    raise BuildError(f"selection_process says {eid} {'passed' if ch['passed'] else 'failed'} "
                                     f"'{ch.get('rule')}', but its value {v} and limit {lim} ({d}) say otherwise")
    for st in sp.get("steps") or []:
        unknown = [x for x in st.get("result") or [] if x not in ids]
        if unknown:
            raise BuildError(f"selection step '{st.get('name')}' names {', '.join(unknown)}, which are not candidates")
    want = final.get("experiment_id") if final.get("status") == "approved" else None
    if sp.get("selected_experiment_id") != want:
        raise BuildError(f"selection_process selects {sp.get('selected_experiment_id')}, but the final selection is {want}")
    pool = numbers_in(cands) | numbers_in(sp.get("baseline")) | numbers_in(rules) | numbers_in(sp.get("criteria")) | numbers_in(
        {k: sp.get(k) for k in ("tie_margin",)}) | {float(len(st.get("result") or [])) for st in sp.get("steps") or []}
    for st in sp.get("steps") or []:
        bad = untraced(st.get("text") or "", pool)
        if bad:
            gap("MODEL_COMPARISON", f"selection step '{st.get('name')}' cites {', '.join(bad)}, which isn't in the "
                                    "candidates, the baseline or the rules")
    return sp


def winning_path(edges, sid):
    """The recorded route to the selected run and on to its artifacts: back from the run along its single incoming
    edge to the business problem, then run -> comparison -> final model -> artifacts. None if any link is missing."""
    incoming = {}
    for e in edges:
        incoming.setdefault(e["target_node"], []).append(e)
    chain, cur = [], sid
    while cur != "BUSINESS_PROBLEM":
        ins = incoming.get(cur) or []
        if len(ins) != 1 or len(chain) > len(edges):
            return None
        chain.append(ins[0])
        cur = ins[0]["source_node"]
    chain.reverse()
    for s, t in ((sid, "MODEL_COMPARISON"), ("MODEL_COMPARISON", "FINAL_MODEL"), ("FINAL_MODEL", "ARTIFACTS")):
        e = next((e for e in edges if e["source_node"] == s and e["target_node"] == t), None)
        if e is None:
            return None
        chain.append(e)
    return {"nodes": ["BUSINESS_PROBLEM"] + [e["target_node"] for e in chain], "edges": [e["edge_id"] for e in chain]}


# ----------------------------------------------------------------------------- checks

def check(dag, records, plan, root):
    nodes, edges = dag["nodes"], dag["edges"]
    ids = [n["node_id"] for n in nodes]
    idset = set(ids)
    out = []

    def rule(name, ok, detail=""):
        out.append({"rule": name, "passed": bool(ok), "detail": detail})

    dup = sorted({i for i in ids if ids.count(i) > 1})
    rule("Every node has a unique ID", not dup, ", ".join(dup))
    eids = [e["edge_id"] for e in edges]
    rule("Every edge has a unique ID", len(eids) == len(set(eids)))
    dangling = [e["edge_id"] for e in edges if e["source_node"] not in idset or e["target_node"] not in idset]
    rule("Every connection references existing nodes", not dangling, ", ".join(dangling))
    # Kahn's algorithm
    indeg = {i: 0 for i in idset}
    succ = {i: [] for i in idset}
    for e in edges:
        if e["source_node"] in idset and e["target_node"] in idset:
            succ[e["source_node"]].append(e["target_node"])
            indeg[e["target_node"]] += 1
    queue, seen = [i for i, d in indeg.items() if d == 0], 0
    while queue:
        i = queue.pop()
        seen += 1
        for j in succ[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                queue.append(j)
    rule("The graph is acyclic", seen == len(idset))
    reach, stack = set(), ["BUSINESS_PROBLEM"]
    while stack:
        i = stack.pop()
        if i in reach or i not in succ:
            continue
        reach.add(i)
        stack.extend(succ[i])
    orphan = sorted(idset - reach)
    rule("Every node is reachable from the business problem", not orphan, ", ".join(orphan))
    by_node = {n["node_id"]: n for n in nodes}
    missing = [r["experiment_id"] for r in records if r["experiment_id"] not in by_node]
    rule("Every recorded run, completed or failed, is a node", not missing, ", ".join(missing))
    wrong = [r["experiment_id"] for r in records if r["experiment_id"] in by_node and
             (by_node[r["experiment_id"]].get("status") != r.get("status")
              or by_node[r["experiment_id"]].get("hyperparameters") != r.get("hyperparameters")
              or by_node[r["experiment_id"]].get("validation_metrics") != g(r, "validation", "metrics")
              or by_node[r["experiment_id"]].get("training_metrics") != g(r, "training", "metrics"))]
    rule("Status, hyperparameters and metrics match the recorded runs", not wrong, ", ".join(wrong))
    links = {(e["source_node"], e["target_node"]) for e in edges}
    broken = [r["experiment_id"] for r in records if r.get("parent_experiment_id")
              and (r["parent_experiment_id"], r["experiment_id"]) not in links]
    rule("Every recorded parent-to-child step is an edge", not broken, ", ".join(broken))
    try:
        json.dumps(dag, allow_nan=False)
        finite = True
    except ValueError:
        finite = False
    rule("No NaN or infinite values: missing results are null", finite)
    fam = {n["family"] for n in nodes if n["node_type"] == "algorithm_family"}
    cap = plan.get("max_model_families")
    rule("Model families are within the plan's maximum", cap is None or len(fam) <= cap, f"{len(fam)} of at most {cap}")
    return {"passed": all(c["passed"] for c in out), "checks": out}


# ----------------------------------------------------------------------------- render and audit

def render(dag, template_path, out_path):
    with open(template_path) as fh:
        html = fh.read()
    marker = "/*__DAG_DATA__*/"
    if html.count(marker) != 1:
        raise BuildError(f"the template must contain {marker} exactly once")
    data = json.dumps(dag, allow_nan=False, separators=(",", ":")).replace("</", "<\\/")
    title = f"Experimentation DAG · {dag['dag_metadata'].get('project') or ''}".strip(" ·")
    html = html.replace(marker, data).replace("__DAG_TITLE__", title.replace("<", "&lt;"))
    tmp = out_path + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(html)
    os.replace(tmp, out_path)


def audit(md_path, dag_path):
    with open(dag_path) as fh:
        dag = json.load(fh)
    with open(md_path) as fh:
        text = fh.read()
    pool = numbers_in(dag, skip=("curves", "test_curves", "sources", "generated_at"))
    # What the user said at this stage's checkpoints is a source too: their own numbers may be quoted.
    fb = os.path.join(os.path.dirname(dag_path), "human_feedback.json")
    if os.path.exists(fb):
        with open(fb) as fh:
            hf = json.load(fh)
        pool |= numbers_in([i.get("verbatim") for cp in ("checkpoint_1", "checkpoint_2")
                            for i in (hf.get(cp) or {}).get("user_input") or [] if isinstance(i, dict)])
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        line = re.sub(r"^\s*(?:\d+\.|[-*])\s+", "", line)        # list markers
        line = re.sub(r"`[^`]*`", lambda m: m.group() if re.search(r"\d\.\d", m.group()) else " ", line)
        line = re.sub(r"\(\.?\.?/?[^()\s]*\.(?:json|md|pkl|jsonl|txt|html)\)", " ", line)  # link targets
        for tok in untraced(line, pool):
            bad.append({"line": n, "number": tok, "text": line.strip()[:160]})
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=DEFAULT_ROOT, help="the experimentation root (default: %(default)s)")
    ap.add_argument("--template", default=TEMPLATE)
    ap.add_argument("--audit", metavar="MD", help="audit a summary's numbers against the built DAG JSON")
    ap.add_argument("--digest", action="store_true", help="print the built DAG JSON without chart data")
    ap.add_argument("--family", help="with --digest: print only these families' runs (comma-separated)")
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    reports = os.path.join(root, REPORTS)
    if args.digest:
        dag_path = os.path.join(reports, "experimentation_dag.json")
        if not os.path.exists(dag_path):
            print(json.dumps({"status": "error", "error": f"build the DAG first: {dag_path} not found"}))
            return 2
        d = digest(read_json(dag_path, "the DAG JSON"), args.family)
        print(json.dumps(d, separators=(",", ":"), ensure_ascii=False))
        return 2 if d.get("status") == "error" else 0
    if args.family:
        ap.error("--family is used only with --digest")
    if args.audit:
        dag_path = os.path.join(reports, "experimentation_dag.json")
        if not os.path.exists(dag_path):
            print(json.dumps({"status": "error", "error": f"build the DAG first: {dag_path} not found"}))
            return 2
        bad = audit(args.audit, dag_path)
        print(json.dumps({"status": "ok" if not bad else "untraced_numbers", "untraced": bad}, indent=1))
        return 0 if not bad else 1
    try:
        dag = build(root)
    except BuildError as e:
        print(json.dumps({"status": "failed", "error": str(e), "written": []}, indent=1))
        return 1
    if not dag["validation"]["passed"]:
        print(json.dumps({"status": "failed", "error": "DAG data rules failed",
                          "checks": [c for c in dag["validation"]["checks"] if not c["passed"]], "written": []}, indent=1))
        return 1
    os.makedirs(reports, exist_ok=True)
    jpath = os.path.join(reports, "experimentation_dag.json")
    with open(jpath + ".tmp", "w") as fh:
        json.dump(dag, fh, indent=1, allow_nan=False)
    os.replace(jpath + ".tmp", jpath)
    hpath = os.path.join(reports, "experimentation_dag.html")
    render(dag, args.template, hpath)
    m = dag["dag_metadata"]
    print(json.dumps({
        "status": "built", "written": [os.path.relpath(jpath), os.path.relpath(hpath)],
        "nodes": len(dag["nodes"]), "edges": len(dag["edges"]),
        "checks_passed": f"{sum(c['passed'] for c in dag['validation']['checks'])}/{len(dag['validation']['checks'])}",
        "experiments": {k: m[k] for k in ("total_experiments", "completed_experiments", "failed_experiments", "baseline_runs")},
        "final": {k: m[k] for k in ("final_status", "selected_model", "selected_experiment_id")},
        "gaps": dag["gaps"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
