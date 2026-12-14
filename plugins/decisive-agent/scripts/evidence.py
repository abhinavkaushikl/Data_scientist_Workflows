#!/usr/bin/env python3
"""Evidence for the Decisive Agent: every number a model-selection argument may rest on, computed once.

The decisive agent's analysts never compute anything. This script reads the executed experiment registry, each
run's saved validation scores and the validation outcomes, and the selection criteria that the criteria analyst
wrote before anyone looked at a result. It then:
  - recomputes every run's recorded validation metrics from its saved scores, and refuses to go on if any differs
    from the registry (the evidence is then about the runs that were recorded, not about something else);
  - measures each completed run on the agreed selection metric and the supporting metrics, with a paired
    day-block bootstrap: whole validation days are resampled, the same days for every run, so the confidence
    interval of a difference between two runs reflects day-to-day variation that both runs share;
  - applies the agreed gates, the meaningful-difference rule, the baseline requirement and the tie-break order,
    exactly as written, and records the outcome the written rules give ("rule_outcome");
  - adds the context a data scientist would ask for: the metric per month and per zone, recall at other alert
    budgets (the client hasn't set one), severe-delay capture, cost and complexity.

Modes (the experimentation root defaults to "modelling & experimentation"):
  evidence.py [--root R]                   compute <R>/05_selection/decision/evidence.json and print a summary
  evidence.py [--root R] --check-criteria  validate criteria.json against its sources; reads no result
  evidence.py [--root R] --summary         print the summary of the existing evidence.json
  evidence.py [--root R] --audit FILE      list numbers in FILE (Markdown or JSON) that trace to nothing in the
                                           evidence or the criteria
  evidence.py [--root R] --check-decision  validate decision.json and decision.md against the criteria and evidence

numpy only. Exit code 0 when the check passes or the evidence was written, 1 otherwise.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys

VERSION = "0.2.0"
DEFAULT_ROOT = "modelling & experimentation"
DECISION_DIR = os.path.join("05_selection", "decision")
RESAMPLES, SEED = 1000, 42
ANALYSTS = ("performance", "robustness", "operations")
CATEGORIES = ("inferior", "unstable", "overfitted", "poorly_calibrated", "not_better_than_baseline",
              "computationally_expensive", "failed")
MEMO_SECTIONS = ("What success means", "The evidence", "What the analysts found", "The decision",
                 "Why not the others", "Risks", "Traceability")

# The metric vocabulary. "higher"/"lower": which direction is better. Resampled metrics get bootstrap intervals.
RESAMPLED = {"pr_auc": "higher", "roc_auc": "higher", "brier": "lower", "log_loss": "lower", "ece": "lower",
             "recall_at_budget": "higher", "precision_at_budget": "higher", "severe_delay_capture_at_budget": "higher"}
RECORDED = {"overfit_gap": "lower", "period_spread": "lower", "train_seconds": "lower",
            "predict_ms_per_1k_rows": "lower", "model_size_bytes": "lower", "interpretability": "higher"}
VOCAB = {**RESAMPLED, **RECORDED}
LABEL = {"pr_auc": "PR-AUC", "roc_auc": "ROC-AUC", "brier": "Brier score", "log_loss": "log loss",
         "ece": "expected calibration error", "recall_at_budget": "recall at a {b} alert budget",
         "precision_at_budget": "precision at a {b} alert budget",
         "severe_delay_capture_at_budget": "share of severe delays (over {m} minutes) flagged at a {b} alert budget",
         "overfit_gap": "train-minus-validation ROC-AUC gap", "period_spread": "spread of the selection metric across months",
         "train_seconds": "training time (s)", "predict_ms_per_1k_rows": "scoring time (ms per 1,000 orders)",
         "model_size_bytes": "model size (bytes)", "interpretability": "interpretability"}
KEYWORDS = {"pr_auc": (("pr-auc", "pr auc", "average precision"),), "roc_auc": (("roc-auc", "roc auc"),),
            "brier": (("brier",),), "log_loss": (("log loss", "log-loss"),), "ece": (("calibration", "ece"),),
            "recall_at_budget": (("recall",), ("budget",)), "precision_at_budget": (("precision",), ("budget",)),
            "severe_delay_capture_at_budget": (("severe",), ("budget",))}
INTERP = {"low": 1, "medium": 2, "high": 3}
TIE_VOCAB = set(VOCAB) | {"selection_value"}
BUDGETS = (0.05, 0.10, 0.20)

NUM = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d)(?!\.\d)%?")
DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?(?:[T ]\d{2}:\d{2}(?::\d{2})?)?")
HASH = re.compile(r"\b[0-9a-f]{12,64}\b")


class Refused(Exception):
    pass


def np_():
    import numpy as np            # loaded only by the modes that need it, so the checks start fast
    return np


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def load(path, what):
    try:
        with open(path) as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise Refused(f"{what} not found: {path}")
    except json.JSONDecodeError as e:
        raise Refused(f"{what} is not valid JSON ({path}, line {e.lineno}): {e.msg}")


def paths(root):
    d = os.path.join(root, DECISION_DIR)
    return {"plan": os.path.join(root, "01_plan", "modelling_plan.json"),
            "registry": os.path.join(root, "03_experiments", "registry.jsonl"),
            "outcomes": os.path.join(root, "03_experiments", "validation_outcomes.npz"),
            "dir": d, "criteria": os.path.join(d, "criteria.json"), "evidence": os.path.join(d, "evidence.json"),
            "decision": os.path.join(d, "decision.json"), "memo": os.path.join(d, "decision.md"),
            "assessments": os.path.join(d, "assessments"), "feedback": os.path.join(d, "human_feedback.json")}


def user_inputs(root, checkpoint=None):
    """The user's recorded contributions (human_feedback.json), as {id: item}; empty if there is no record."""
    P = paths(root)
    if not os.path.exists(P["feedback"]):
        return {}
    hf = load(P["feedback"], "human_feedback.json")
    cps = [checkpoint] if checkpoint else ["checkpoint_1", "checkpoint_2"]
    return {i.get("id"): i for cp in cps for i in (hf.get(cp) or {}).get("user_input") or [] if isinstance(i, dict) and i.get("id")}


def r4(x):
    return None if x is None else round(float(x), 4)


# ------------------------------------------------------------------ metrics (the runner's definitions, in numpy)

def clip(p):
    np = np_()
    return np.clip(np.asarray(p, dtype=np.float64), 1e-6, 1 - 1e-6)


def average_precision(y, p):
    """scikit-learn's average_precision_score: sum over distinct thresholds of (R_n - R_{n-1}) * P_n."""
    np = np_()
    o = np.argsort(-p, kind="mergesort")
    ys, ps = y[o], p[o]
    tps, fps = np.cumsum(ys), np.cumsum(1 - ys)
    last = np.r_[np.where(np.diff(ps))[0], len(ps) - 1]
    tp, fp = tps[last], fps[last]
    if tp[-1] == 0:
        return float("nan")
    prec, rec = tp / (tp + fp), tp / tp[-1]
    return float(np.sum((rec - np.r_[0.0, rec[:-1]]) * prec))


def roc_auc(y, p):
    """Mann-Whitney U with average ranks for ties, equal to scikit-learn's roc_auc_score."""
    np = np_()
    o = np.argsort(p, kind="mergesort")
    ps = p[o]
    starts = np.r_[0, np.where(np.diff(ps))[0] + 1]
    ends = np.r_[starts[1:], len(ps)]
    ranks = np.empty(len(p))
    ranks[o] = np.repeat((starts + ends - 1) / 2.0 + 1, ends - starts)
    n1 = y.sum()
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def ece(y, p, bins=10):
    np = np_()
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    return float(sum(abs(p[idx == b].mean() - y[idx == b].mean()) * (idx == b).mean() for b in range(bins) if (idx == b).any()))


def flagged_at(p, share):
    """The runner's alert rule: flag every order scoring at or above the k-th highest score, k = share of orders."""
    np = np_()
    k = max(1, int(round(share * len(p))))
    return p >= np.sort(p)[::-1][k - 1]


def measure(y, p, names, share, minutes=None, severe=None):
    """The named metrics for one set of scores. p must already be clipped."""
    np = np_()
    out = {}
    fl = flagged_at(p, share) if {"recall_at_budget", "precision_at_budget", "severe_delay_capture_at_budget"} & set(names) else None
    for n in names:
        if n == "pr_auc":
            out[n] = average_precision(y, p)
        elif n == "roc_auc":
            out[n] = roc_auc(y, p)
        elif n == "brier":
            out[n] = float(np.mean((p - y) ** 2))
        elif n == "log_loss":
            out[n] = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
        elif n == "ece":
            out[n] = ece(y, p)
        elif n == "recall_at_budget":
            out[n] = float((fl & (y == 1)).sum() / max(1, int(y.sum())))
        elif n == "precision_at_budget":
            out[n] = float((fl & (y == 1)).sum() / max(1, int(fl.sum())))
        elif n == "severe_delay_capture_at_budget":
            sv = minutes > severe
            out[n] = float((fl & sv).sum() / max(1, int(sv.sum())))
    return out


def runner_metrics(y, p, share):
    """The registry's validation metrics, as scripts/run_grocery_experiments.py computes them, rounded to 4 places."""
    m = measure(y, p, ["pr_auc", "roc_auc", "brier", "log_loss", "ece", "recall_at_budget", "precision_at_budget"], share)
    tag = f"{int(round(share * 100))}pct_budget"
    return {"pr_auc": r4(m["pr_auc"]), "roc_auc": r4(m["roc_auc"]), "brier": r4(m["brier"]), "log_loss": r4(m["log_loss"]),
            "ece": r4(m["ece"]), f"recall_at_{tag}": r4(m["recall_at_budget"]),
            f"precision_at_{tag}": r4(m["precision_at_budget"]), "prevalence": r4(y.mean()), "n": int(len(y))}


# ------------------------------------------------------------------ criteria

def norm(s):
    return re.sub(r"\s+", " ", str(s)).strip().strip("\"'“”").lower()


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def dotted(obj, path):
    for part in path.split("."):
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            return False
    return True


def criteria_metric_names(c):
    names = [g(c, "selection_metric", "name")] + [m.get("name") for m in c.get("supporting_metrics") or []]
    names += [gt.get("metric") for gt in c.get("gates") or []] + [g(c, "baseline_requirement", "metric")]
    return [n for n in names if n]


def g(obj, *keys):
    for k in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(k)
    return obj


def check_criteria(root, project):
    """Problems with criteria.json, as a list of strings. Reads the criteria, the plan and the criteria's sources only."""
    P = paths(root)
    c = load(P["criteria"], "criteria.json")
    plan = load(P["plan"], "modelling plan")
    errs = []
    if c.get("written_by") != "criteria-analyst":
        errs.append("written_by must be 'criteria-analyst'")
    if c.get("written_before_results") is not True:
        errs.append("written_before_results must be true: the criteria are fixed before any result is read")
    if c.get("ml_problem_id") != plan.get("ml_problem_id"):
        errs.append(f"ml_problem_id must be the plan's, {plan.get('ml_problem_id')!r}")

    # Sources: the plan's formulation must be among them; every quote must appear in one of them, verbatim.
    docs, texts = {}, []

    def locate(s):
        cand = [os.path.join(project, s), os.path.join(os.path.dirname(root), s), os.path.join(root, s)]
        return next((os.path.realpath(x) for x in cand if os.path.isfile(x)), None)

    want = locate(plan["source_formulation"]) if plan.get("source_formulation") else None
    for s in c.get("sources") or []:
        path = locate(s)
        if path is None:
            errs.append(f"source {s!r} not found")
            continue
        with open(path) as fh:
            raw = fh.read()
        try:
            doc = json.loads(raw)
            docs[path] = doc
            texts.append(norm("\n".join(strings(doc))))
        except json.JSONDecodeError:
            texts.append(norm(raw))
    if want is None or want not in docs:
        errs.append(f"sources must include the plan's formulation, {plan.get('source_formulation')}")
    form = docs.get(want) or {}
    brief = next((d for k, d in docs.items() if os.sep + "briefs" + os.sep in k), None)

    def quoted(where, q):
        if not isinstance(q, str) or len(q.strip()) < 12:
            errs.append(f"{where}: needs a 'quote' of at least 12 characters, copied verbatim from a source")
        elif not any(norm(q) in t for t in texts):
            errs.append(f"{where}: quote not found verbatim in the sources: {q[:80]!r}")

    bm_ids = {m.get("metric_id") for m in form.get("business_success_metrics") or []}
    ids = bm_ids | {m.get("ml_problem_id") for m in form.get("ml_problem_formulations") or []} | \
          {m.get("mapping_id") for m in form.get("business_to_ml_mapping") or []}
    # The user's checkpoint-1 input, given before any result was read, is a source like the brief: its words may be
    # quoted, and its ids (U1, UR1) traced to. Each contribution must be used or explicitly declined.
    said = user_inputs(root, "checkpoint_1")
    if said:
        fb = os.path.realpath(paths(root)["feedback"])
        if fb not in docs:
            errs.append("the user gave input at checkpoint 1: list 05_selection/decision/human_feedback.json in sources")
        hf = load(paths(root)["feedback"], "human_feedback.json")
        ids |= set(said) | {r.get("id") for r in hf.get("user_requirements") or [] if isinstance(r, dict)}
        handled = {u.get("id"): u for u in c.get("user_input") or [] if isinstance(u, dict)}
        for uid, item in said.items():
            if item.get("kind") == "no_additional_input":
                continue
            h = handled.get(uid)
            if not h or not (h.get("used_in") or h.get("declined_because")):
                errs.append(f"user input {uid} ({str(item.get('verbatim'))[:60]!r}) is neither used nor declined: add it to "
                            "'user_input' with 'used_in' (where the criteria use it) or 'declined_because'")

    def traced(where, t):
        if not isinstance(t, list) or not t:
            errs.append(f"{where}: needs 'traces_to', a non-empty list of formulation ids (BM1, ML1, MAP1) or dotted "
                        "paths (plan.x, formulation.x, brief.x)")
            return
        for x in t:
            ok = x in ids or (isinstance(x, str) and (
                (x.startswith("plan.") and dotted(plan, x[5:])) or
                (x.startswith("formulation.") and dotted(form, x[12:])) or
                (x.startswith("brief.") and brief is not None and dotted(brief, x[6:]))))
            if not ok:
                errs.append(f"{where}: traces_to {x!r} names nothing in the formulation, plan or brief")

    agreed = c.get("agreed_success_metrics") or []
    if not agreed:
        errs.append("agreed_success_metrics is empty: list the success metrics the formulation agreed")
    agreed_ids = set()
    for i, m in enumerate(agreed):
        w = f"agreed_success_metrics[{i}]"
        if m.get("id") not in bm_ids:
            errs.append(f"{w}: id {m.get('id')!r} is not a business success metric in the formulation")
        agreed_ids.add(m.get("id"))
        for k in ("name", "how_offline_evidence_relates"):
            if not m.get(k):
                errs.append(f"{w}: needs '{k}'")
        if not isinstance(m.get("measurable_offline"), bool):
            errs.append(f"{w}: needs 'measurable_offline', true or false")
        quoted(w, m.get("quote"))
    primary = [str(x).split(":")[0].strip() for x in g(form, "scientist_agreement", "primary_business_success_metrics") or []]
    missing = [x for x in primary if x not in agreed_ids]
    if missing:
        errs.append(f"agreed_success_metrics must include the formulation's primary business success metrics; missing {', '.join(missing)}")

    sm = c.get("selection_metric") or {}
    if sm.get("name") not in RESAMPLED or RESAMPLED.get(sm.get("name")) != "higher":
        errs.append(f"selection_metric.name must be one of {', '.join(k for k, v in RESAMPLED.items() if v == 'higher')}")
    for k in ("why",):
        if not sm.get(k):
            errs.append(f"selection_metric: needs '{k}'")
    quoted("selection_metric", sm.get("quote"))
    traced("selection_metric", sm.get("traces_to"))
    if isinstance(sm.get("traces_to"), list) and not set(sm["traces_to"]) & agreed_ids:
        errs.append("selection_metric.traces_to must name at least one agreed success metric")

    op = c.get("operating_point") or {}
    names = criteria_metric_names(c)
    if any(n.endswith("_at_budget") for n in names):
        b = op.get("alert_budget_share")
        if not isinstance(b, (int, float)) or not 0 < b < 1:
            errs.append("operating_point.alert_budget_share must be a share between 0 and 1")
        if not op.get("why"):
            errs.append("operating_point: needs 'why' (where the budget comes from, and whether the client set it)")
    if "severe_delay_capture_at_budget" in names and not isinstance(op.get("severe_delay_minutes"), (int, float)):
        errs.append("operating_point.severe_delay_minutes is needed for severe_delay_capture_at_budget")

    for i, m in enumerate(c.get("supporting_metrics") or []):
        w = f"supporting_metrics[{i}]"
        if m.get("name") not in VOCAB:
            errs.append(f"{w}: unknown metric {m.get('name')!r}")
        if not m.get("why"):
            errs.append(f"{w}: needs 'why'")
        traced(w, m.get("traces_to"))

    for i, gt in enumerate(c.get("gates") or []):
        w = f"gates[{i}]"
        if gt.get("metric") not in VOCAB:
            errs.append(f"{w}: unknown metric {gt.get('metric')!r}; use one of {', '.join(VOCAB)}")
        if gt.get("direction") not in ("at_most", "at_least"):
            errs.append(f"{w}: direction must be at_most or at_least")
        lim = gt.get("limit")
        ok = isinstance(lim, (int, float)) and not isinstance(lim, bool) or lim == "baseline" or \
            (gt.get("metric") == "interpretability" and lim in INTERP)
        if not ok:
            errs.append(f"{w}: limit must be a number or \"baseline\" (interpretability: low, medium or high)")
        if not gt.get("why"):
            errs.append(f"{w}: needs 'why'")
        traced(w, gt.get("traces_to"))

    md = c.get("meaningful_difference") or {}
    if md.get("method") not in ("paired_bootstrap_ci", "absolute_threshold"):
        errs.append("meaningful_difference.method must be paired_bootstrap_ci or absolute_threshold")
    t = md.get("threshold")
    if not isinstance(t, (int, float)) or not 0 < t < 0.5:
        errs.append("meaningful_difference.threshold must be a number above 0 and below 0.5, on the selection metric's scale")
    conf = md.get("confidence", 0.95)
    if not isinstance(conf, (int, float)) or not 0.5 < conf < 1:
        errs.append("meaningful_difference.confidence must be between 0.5 and 1")
    if not md.get("why"):
        errs.append("meaningful_difference: needs 'why'")

    br = c.get("baseline_requirement") or {}
    if br.get("metric") not in RESAMPLED:
        errs.append("baseline_requirement.metric must be a resampled metric")
    if not isinstance(br.get("min_margin"), (int, float)) or br.get("min_margin") < 0:
        errs.append("baseline_requirement.min_margin must be a number, 0 or more")
    if not isinstance(br.get("must_be_significant"), bool):
        errs.append("baseline_requirement.must_be_significant must be true or false")
    quoted("baseline_requirement", br.get("quote"))

    tbo = c.get("tie_break_order") or []
    if not tbo:
        errs.append("tie_break_order is empty: say how a tie between indistinguishable runs is broken")
    for i, t in enumerate(tbo):
        if t.get("criterion") not in TIE_VOCAB:
            errs.append(f"tie_break_order[{i}]: unknown criterion {t.get('criterion')!r}")
        if t.get("prefer") not in ("higher", "lower"):
            errs.append(f"tie_break_order[{i}]: prefer must be higher or lower")
        if not t.get("why"):
            errs.append(f"tie_break_order[{i}]: needs 'why'")

    for i, n in enumerate(c.get("nfr_constraints") or []):
        w = f"nfr_constraints[{i}]"
        if not n.get("nfr") or not n.get("how_it_is_applied"):
            errs.append(f"{w}: needs 'nfr' and 'how_it_is_applied'")
        quoted(w, n.get("quote"))
    return errs


# ------------------------------------------------------------------ evidence

def load_registry(path):
    try:
        with open(path) as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except FileNotFoundError:
        raise Refused(f"experiment registry not found: {path}")


def compute(root, project, resamples=RESAMPLES, seed=SEED):
    np = np_()
    P = paths(root)
    errs = check_criteria(root, project)
    if errs:
        raise Refused("criteria.json does not pass its check, so no evidence is computed:\n  - " + "\n  - ".join(errs))
    crit = load(P["criteria"], "criteria.json")
    plan = load(P["plan"], "modelling plan")
    reg = load_registry(P["registry"])
    if not os.path.exists(P["outcomes"]):
        raise Refused(f"validation outcomes not found: {P['outcomes']}. Rerun the experiments.")
    oc = np.load(P["outcomes"])
    y = oc["y"].astype(np.int64)
    minutes, day, month, zone = oc["delivery_minutes"].astype(float), oc["day"], oc["month"], oc["zone"]
    rules = plan.get("decision_rules") or {}
    rec_share = rules.get("alert_budget_share", 0.10)
    op = crit.get("operating_point") or {}
    share = op.get("alert_budget_share", rec_share)
    severe = op.get("severe_delay_minutes", 60)
    sm = crit["selection_metric"]["name"]
    md = crit["meaningful_difference"]
    conf = md.get("confidence", 0.95)
    interp = {a.get("model_family"): a.get("interpretability") for a in plan.get("candidate_algorithms") or []}
    interp["rule_baseline"] = interp.get("rule_baseline") or "high"

    base = next((r for r in reg if r.get("role") == "baseline" and r.get("status") == "completed"), None)
    if base is None:
        raise Refused("the registry has no completed baseline run")
    runs = [r for r in reg if r.get("role") == "experiment"]
    done = [r for r in runs if r.get("status") == "completed"]
    if not done:
        raise Refused("the registry has no completed experiment")

    # 1. Every recorded validation metric must be reproduced from the saved scores.
    scores, mismatches = {}, []
    for r in [base] + done:
        rel = g(r, "artifacts", "validation_scores")
        if not rel or not os.path.exists(os.path.join(root, rel)):
            raise Refused(f"{r['experiment_id']} has no saved validation scores (artifacts.validation_scores)")
        p = clip(np.load(os.path.join(root, rel))["scores"])
        if len(p) != len(y):
            raise Refused(f"{r['experiment_id']}: {len(p)} validation scores for {len(y)} validation orders")
        scores[r["experiment_id"]] = p
        got, want = runner_metrics(y, p, rec_share), g(r, "validation", "metrics") or {}
        for k, v in want.items():
            if k in got and got[k] != v:
                mismatches.append(f"{r['experiment_id']} {k}: registry {v}, recomputed {got[k]}")
    if mismatches:
        raise Refused("the saved scores don't reproduce the registry's validation metrics, so the registry can't be "
                      "trusted as evidence:\n  - " + "\n  - ".join(mismatches[:10]))

    # 2. Point values and the paired day-block bootstrap.
    wanted = [sm] + [m["name"] for m in crit.get("supporting_metrics") or [] if m.get("name") in RESAMPLED]
    wanted += [gt["metric"] for gt in crit.get("gates") or [] if gt["metric"] in RESAMPLED]
    wanted += [crit["baseline_requirement"]["metric"], "pr_auc", "precision_at_budget", "severe_delay_capture_at_budget", "ece"]
    wanted = list(dict.fromkeys(wanted))
    ids = [base["experiment_id"]] + [r["experiment_id"] for r in done]
    point = {e: measure(y, scores[e], wanted, share, minutes, severe) for e in ids}
    days, inv = np.unique(day, return_inverse=True)
    groups = [np.where(inv == i)[0] for i in range(len(days))]
    rng = np.random.default_rng(seed)
    boot = {e: {n: np.empty(resamples) for n in wanted} for e in ids}
    for b in range(resamples):
        idx = np.concatenate([groups[i] for i in rng.integers(0, len(days), len(days))])
        yb, mb = y[idx], minutes[idx]
        for e in ids:
            m = measure(yb, scores[e][idx], wanted, share, mb, severe)
            for n in wanted:
                boot[e][n][b] = m[n]
    lo_q, hi_q = (1 - conf) / 2, 1 - (1 - conf) / 2

    def ci(a):
        return [r4(np.quantile(a, lo_q)), r4(np.quantile(a, hi_q))]

    def better(n, a, b):                       # how much a beats b on metric n, positive when a is better
        return (a - b) if VOCAB[n] == "higher" else (b - a)

    def by(mask_of):
        out = {}
        for key in sorted(set(mask_of.tolist())):
            m = mask_of == key
            out[str(key)] = {"orders": int(m.sum()), "prevalence": r4(y[m].mean())}
        return out

    def breakdown(e, mask_of):
        out = {}
        for key in sorted(set(mask_of.tolist())):
            m = mask_of == key
            v = measure(y[m], scores[e][m], [sm, "pr_auc"], share, minutes[m], severe)
            out[str(key)] = {"selection_value": r4(v[sm]), "pr_auc": r4(v["pr_auc"])}
        return out

    def record_values(r):
        e = r["experiment_id"]
        months = breakdown(e, month)
        vals = [v["selection_value"] for v in months.values()]
        return {"overfit_gap": g(r, "overfitting", "train_minus_validation"),
                "period_spread": r4(max(vals) - min(vals)) if len(vals) > 1 else None,
                "train_seconds": g(r, "cost", "train_seconds"),
                "predict_ms_per_1k_rows": g(r, "cost", "predict_ms_per_1k_rows"),
                "model_size_bytes": g(r, "cost", "model_size_bytes"),
                "interpretability": interp.get(r.get("model_family"))}, months

    def gate_results(vals, base_vals):
        out = []
        for gt in crit.get("gates") or []:
            n, d, lim = gt["metric"], gt["direction"], gt["limit"]
            v = vals.get(n)
            src = "criteria"
            if lim == "baseline":
                lim, src = base_vals.get(n), f"baseline {base['experiment_id']}"
            if n == "interpretability":
                v, lim = INTERP.get(v), INTERP.get(lim, lim)
            passed = None if v is None or lim is None else bool(v <= lim if d == "at_most" else v >= lim)
            word = {"at_most": "at most", "at_least": "at least"}[d]
            out.append({"rule": f"{n} {word} {gt['limit']}", "metric": n, "value": v, "direction": d, "limit": lim,
                        "limit_source": src, "passed": bool(passed)})
        return out

    bvals, bmonths = record_values(base)
    bvals.update({n: r4(point[base["experiment_id"]][n]) for n in wanted})
    cands = []
    for r in done:
        e = r["experiment_id"]
        vals, months = record_values(r)
        vals.update({n: r4(point[e][n]) for n in wanted})
        gates = gate_results(vals, bvals)
        cands.append({
            "experiment_id": e, "model_family": r["model_family"], "model_name": r["model_name"],
            "parent_experiment_id": r.get("parent_experiment_id"),
            "selection_value": vals[sm], "selection_ci": ci(boot[e][sm]),
            "metrics": {n: vals[n] for n in wanted},
            "metric_ci": {n: ci(boot[e][n]) for n in wanted if n != sm},
            "gates": gates, "eligible": all(x["passed"] for x in gates),
            "overfit_gap": vals["overfit_gap"], "period_spread": vals["period_spread"],
            "by_month": months, "by_zone": breakdown(e, zone),
            "recall_at_budgets": {f"{b:.2f}": r4(measure(y, scores[e], ["recall_at_budget"], b)["recall_at_budget"]) for b in BUDGETS},
            "cost": {k: vals[k] for k in ("train_seconds", "predict_ms_per_1k_rows", "model_size_bytes")},
            "complexity": r.get("complexity"), "interpretability": vals["interpretability"],
        })

    # 3. The best eligible run, what is indistinguishable from it, and what beats the baseline.
    eligible = [c for c in cands if c["eligible"]]
    best = max(eligible, key=lambda c: (c["selection_value"], -ids.index(c["experiment_id"]))) if eligible else None
    thr = md["threshold"]
    br = crit["baseline_requirement"]
    bid = base["experiment_id"]
    for c in cands:
        e = c["experiment_id"]
        if best is not None:
            diff = better(sm, point[e][sm], point[best["experiment_id"]][sm])
            dci = ci(better(sm, boot[e][sm], boot[best["experiment_id"]][sm]))
            worse = (-diff >= thr) and (dci[1] < 0 if md["method"] == "paired_bootstrap_ci" else True)
            c.update({"diff_vs_best": r4(diff), "diff_ci": dci, "meaningfully_worse_than_best": bool(worse),
                      "indistinguishable_from_best": bool(c["eligible"] and not worse)})
        n = br["metric"]
        d = better(n, point[e][n], point[bid][n])
        dci = ci(better(n, boot[e][n], boot[bid][n]))
        meets = d >= br["min_margin"] and (dci[0] > 0 if br["must_be_significant"] else True)
        c["vs_baseline"] = {"metric": n, "diff": r4(d), "diff_ci": dci, "min_margin": br["min_margin"],
                            "must_be_significant": br["must_be_significant"], "meets_requirement": bool(meets)}

    contenders = [c for c in cands if c.get("indistinguishable_from_best") and c["vs_baseline"]["meets_requirement"]]
    steps = [
        {"name": "Gates", "rule": "; ".join(x["rule"] for x in cands[0]["gates"]) or "none",
         "result": [c["experiment_id"] for c in eligible],
         "text": f"{len(eligible)} of {len(cands)} completed runs pass every gate."},
    ]
    if best:
        tied = [c["experiment_id"] for c in cands if c.get("indistinguishable_from_best")]
        steps.append({"name": "Best on the selection metric", "rule": f"highest {sm} among eligible runs",
                      "result": [best["experiment_id"]],
                      "text": f"{best['experiment_id']} has the highest {sm}, {best['selection_value']}."})
        steps.append({"name": "Indistinguishable from the best",
                      "rule": f"not worse by {thr} or more" + (f" with the {conf:.0%} interval of the difference below 0"
                                                               if md["method"] == "paired_bootstrap_ci" else ""),
                      "result": tied, "text": f"{len(tied)} eligible runs are not meaningfully worse than {best['experiment_id']}."})
        steps.append({"name": "Beats the baseline", "rule": f"{br['metric']} at least {br['min_margin']} above {bid}"
                      + (", with the interval of the difference above 0" if br["must_be_significant"] else ""),
                      "result": [c["experiment_id"] for c in contenders],
                      "text": f"{len(contenders)} of them meet the baseline requirement."})

    def tie_key(c):
        key = []
        for t in crit.get("tie_break_order") or []:
            n = t["criterion"]
            v = c["selection_value"] if n == "selection_value" else c["metrics"].get(n, c["cost"].get(n, c.get(n)))
            if n == "interpretability":
                v = INTERP.get(c["interpretability"], 0)
            v = float("inf") if v is None else v
            key.append(-v if t["prefer"] == "higher" else v)
        return key + [-c["selection_value"], ids.index(c["experiment_id"])]

    outcome = None
    if contenders:
        ranked = sorted(contenders, key=tie_key)
        outcome = ranked[0]["experiment_id"]
        order = ", then ".join(f"{t['criterion']} ({t['prefer']})" for t in crit.get("tie_break_order") or [])
        steps.append({"name": "Tie-break", "rule": order, "result": [outcome],
                      "text": f"Among {len(contenders)} contenders, the tie-break order ranks " +
                              ", ".join(c["experiment_id"] for c in ranked) + "."})
    rule_outcome = {"experiment_id": outcome, "steps": steps,
                    "reason": None if outcome else ("no completed run passes every gate" if not eligible else
                                                    "no run indistinguishable from the best meets the baseline requirement")}

    best_by_family = {}
    for f in dict.fromkeys(r["model_family"] for r in runs):
        fam = [c for c in cands if c["model_family"] == f]
        pool = [c for c in fam if c["eligible"]] or fam
        best_by_family[f] = max(pool, key=lambda c: c["selection_value"])["experiment_id"] if pool else None

    leaders = {}
    for b in BUDGETS:
        k = f"{b:.2f}"
        pool = eligible or cands
        top = max(pool, key=lambda c: c["recall_at_budgets"][k])
        leaders[k] = {"leader": top["experiment_id"], "recall": top["recall_at_budgets"][k],
                      "baseline_recall": r4(measure(y, scores[bid], ["recall_at_budget"], b)["recall_at_budget"])}

    label = LABEL[sm].format(b=f"{share:.0%}", m=severe)
    tag = f"{int(round(share * 100))}pct_budget"
    registry_key = {"recall_at_budget": f"recall_at_{tag}", "precision_at_budget": f"precision_at_{tag}"}.get(sm, sm)
    if registry_key not in (g(base, "validation", "metrics") or {}):
        registry_key = None
    ev = {
        "generated_by": f"decisive-agent evidence.py {VERSION}",
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "inputs": {"registry": "03_experiments/registry.jsonl", "registry_sha256": sha(P["registry"]),
                   "criteria": os.path.join(DECISION_DIR, "criteria.json"), "criteria_sha256": sha(P["criteria"]),
                   "outcomes": "03_experiments/validation_outcomes.npz", "plan": "01_plan/modelling_plan.json"},
        "metrics_verified": {"runs": len(ids), "status": "every recorded validation metric was reproduced from the saved scores"},
        "validation": {"orders": int(len(y)), "prevalence": r4(y.mean()), "days": int(len(days)),
                       "severe_delay_orders": int((minutes > severe).sum()), "by_month": by(month), "by_zone": by(zone)},
        "selection_metric": {"name": sm, "label": label, "registry_key": registry_key, "direction": VOCAB[sm],
                             "alert_budget_share": share, "severe_delay_minutes": severe},
        "bootstrap": {"method": "paired day-block bootstrap: whole validation days resampled with replacement, the "
                                "same days for every run", "blocks": int(len(days)), "resamples": resamples,
                      "seed": seed, "confidence": conf, "interval": "percentile"},
        "meaningful_difference": {"method": md["method"], "threshold": thr, "confidence": conf},
        "baseline": {"experiment_id": bid, "model_name": base["model_name"], "selection_value": bvals[sm],
                     "selection_ci": ci(boot[bid][sm]), "metrics": {n: bvals[n] for n in wanted},
                     "by_month": bmonths, "overfit_gap": bvals["overfit_gap"],
                     "cost": {k: bvals[k] for k in ("train_seconds", "predict_ms_per_1k_rows", "model_size_bytes")},
                     "interpretability": bvals["interpretability"]},
        "candidates": cands,
        "failed_runs": [{"experiment_id": r["experiment_id"], "model_family": r["model_family"], "error": r.get("error")}
                        for r in runs if r.get("status") != "completed"],
        "best_eligible": best["experiment_id"] if best else None,
        "contenders": [c["experiment_id"] for c in contenders],
        "best_by_family": best_by_family,
        "budget_sensitivity": leaders,
        "rule_outcome": rule_outcome,
    }
    os.makedirs(P["dir"], exist_ok=True)
    with open(P["evidence"], "w") as fh:
        fh.write(compact(ev) + "\n")
    return ev


def compact(obj, indent=0, width=150):
    """JSON with every value that fits in `width` characters on one line, so the file reads in one pass."""
    flat = json.dumps(obj, ensure_ascii=False)
    if len(flat) + indent <= width or not isinstance(obj, (dict, list)) or not obj:
        return flat
    pad, inner = " " * indent, " " * (indent + 1)
    if isinstance(obj, dict):
        items = [f"{inner}{json.dumps(k)}: {compact(v, indent + 1, width).lstrip()}" for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    items = [inner + compact(v, indent + 1, width).lstrip() for v in obj]
    return "[\n" + ",\n".join(items) + "\n" + pad + "]"


def summary(ev):
    sm = ev["selection_metric"]
    lines = [f"Evidence {ev['generated_by']}; registry sha256 {ev['inputs']['registry_sha256'][:12]}, "
             f"criteria sha256 {ev['inputs']['criteria_sha256'][:12]}.",
             f"Validation: {ev['validation']['orders']} orders over {ev['validation']['days']} days, prevalence "
             f"{ev['validation']['prevalence']}, {ev['validation']['severe_delay_orders']} severe delays. "
             f"Bootstrap: {ev['bootstrap']['resamples']} paired day-block resamples, {ev['bootstrap']['confidence']:.0%} intervals.",
             f"Selection metric: {sm['name']} = {sm['label']} (registry key {sm['registry_key']}).",
             f"Baseline {ev['baseline']['experiment_id']}: {ev['baseline']['selection_value']} {ev['baseline']['selection_ci']}.",
             "", "run      family                  sel     [CI]              vs best  [CI]               eligible  vs base  "
                 "gap      ece     train_s  ms/1k   size      interp"]
    for c in sorted(ev["candidates"], key=lambda c: -c["selection_value"]):
        lines.append(f"{c['experiment_id']:8} {c['model_family'][:22]:23} {c['selection_value']:<7} {str(c['selection_ci']):17} "
                     f"{str(c.get('diff_vs_best')):8} {str(c.get('diff_ci')):18} {str(c['eligible']):9} "
                     f"{str(c['vs_baseline']['meets_requirement']):8} {str(c['overfit_gap']):8} {str(c['metrics'].get('ece')):7} "
                     f"{str(c['cost']['train_seconds']):8} {str(c['cost']['predict_ms_per_1k_rows']):7} "
                     f"{str(c['cost']['model_size_bytes']):9} {c['interpretability']}")
        failed = [x["rule"] for x in c["gates"] if not x["passed"]]
        if failed:
            lines.append(f"         fails: {'; '.join(failed)}")
    for f in ev["failed_runs"]:
        err = f["error"] if not isinstance(f["error"], dict) else f"{f['error'].get('type')}: {f['error'].get('message')}"
        lines.append(f"{f['experiment_id']:8} {f['model_family'][:22]:23} failed: {str(err)[:100]}")
    lines += ["", f"Best eligible: {ev['best_eligible']}. Contenders (indistinguishable from the best and beat the baseline): "
                  f"{', '.join(ev['contenders']) or 'none'}.",
              f"Best run per family: {json.dumps(ev['best_by_family'])}.",
              "Recall by alert budget (leader among eligible runs, and the baseline): " +
              "; ".join(f"{k}: {v['leader']} {v['recall']} vs {v['baseline_recall']}" for k, v in ev["budget_sensitivity"].items()) + ".",
              f"Rule outcome: {ev['rule_outcome']['experiment_id'] or 'no model'}" +
              (f" ({ev['rule_outcome']['reason']})" if ev["rule_outcome"]["reason"] else "") + "."]
    for s in ev["rule_outcome"]["steps"]:
        lines.append(f"  - {s['name']}: {s['rule']} -> {', '.join(s['result']) or 'none'}. {s['text']}")
    lines.append("Full detail (per month, per zone, intervals for every metric, complexity): 05_selection/decision/evidence.json")
    return "\n".join(lines)


# ------------------------------------------------------------------ audit

def numbers_in(obj, skip=("generated_at", "registry_sha256", "criteria_sha256", "decided_at")):
    out = set()
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, str):
        for m in NUM.finditer(DATE.sub(" ", obj)):
            try:
                out.add(float(m.group().rstrip("%").replace(",", "")))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in skip:
                out |= numbers_in(k, skip) | numbers_in(v, skip)
    elif isinstance(obj, list):
        out.add(float(len(obj)))
        for v in obj:
            out |= numbers_in(v, skip)
    return out


def traces(token, pool, pct=False):
    """Does a number as written ('0.3602', '36.0%', '1,000', '-0.0008') match a pool value at its precision?
    A percentage, or a number followed by 'points', may also match a pool share times 100."""
    pct = pct or token.endswith("%")
    t = token.rstrip("%").replace(",", "").lstrip("+")
    try:
        x = float(t)
    except ValueError:
        return True
    d = len(t.split(".")[1]) if "." in t else 0
    for v in pool:
        for c in ((v, v * 100) if pct else (v,)):
            for s in (c, -c):
                if d == 0:
                    if s == x or (pct and round(s) == x):
                        return True
                elif round(s, d) == x or abs(s - x) < 10 ** -(d + 6):
                    return True
    return False


POINTS = re.compile(r"\s*(?:percentage\s+points?|points?|pp)\b", re.I)


def untraced(text, pool):
    text = DATE.sub(" ", HASH.sub(" ", text))
    text = re.sub(r"\b(?:EXP|BM|ML|MAP|NFR|FR)[_-]?\d+\b", " ", text)
    bad = []
    for m in NUM.finditer(text):
        tok = m.group()
        if tok.rstrip("%").lstrip("+-") in ("0", "1"):
            continue
        if traces(tok, pool, pct=bool(POINTS.match(text, m.end()))):
            continue
        bad.append(tok)
    return bad


def evidence_pool(root):
    """Numbers prose may cite: the evidence, the criteria, and what the user said (their own numbers are a source)."""
    P = paths(root)
    pool = numbers_in(load(P["evidence"], "evidence.json")) | numbers_in(load(P["criteria"], "criteria.json"))
    if os.path.exists(P["feedback"]):
        pool |= numbers_in([i.get("verbatim") for i in user_inputs(root).values()])
    return pool


def audit_text(text, pool):
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        line = re.sub(r"^\s*(?:\d+\.|[-*]|#+)\s+", "", line)
        line = re.sub(r"\]\([^)]*\)", "]", line)                       # link targets
        for tok in untraced(line, pool):
            bad.append({"line": n, "number": tok, "text": line.strip()[:140]})
    return bad


def audit_json(obj, pool, path=""):
    bad = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            bad += audit_json(v, pool, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            bad += audit_json(v, pool, f"{path}[{i}]")
    elif isinstance(obj, str):
        bad += [{"field": path, "number": t, "text": obj[:140]} for t in untraced(obj, pool)]
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if not traces(repr(obj), pool) and obj not in (0, 1):
            bad.append({"field": path, "number": repr(obj), "text": ""})
    return bad


def audit_file(path, root):
    pool = evidence_pool(root)
    if path.endswith(".json"):
        obj = load(path, os.path.basename(path))
        obj = {k: v for k, v in obj.items() if k not in ("written_at", "decided_at")} if isinstance(obj, dict) else obj
        return audit_json(obj, pool)
    with open(path) as fh:
        return audit_text(fh.read(), pool)


# ------------------------------------------------------------------ decision

def has_keywords(text, metric):
    t = text.lower()
    return all(any(w in t for w in alts) for alts in KEYWORDS.get(metric, ((metric,),)))


def check_decision(root):
    P = paths(root)
    errs = []
    crit = load(P["criteria"], "criteria.json")
    ev = load(P["evidence"], "evidence.json")
    dec = load(P["decision"], "decision.json")
    if ev["inputs"]["criteria_sha256"] != sha(P["criteria"]):
        errs.append("criteria.json changed after the evidence was computed; criteria are fixed before the results")
    if ev["inputs"]["registry_sha256"] != sha(P["registry"]):
        errs.append("the registry changed after the evidence was computed; rerun evidence.py")
    for a in ANALYSTS:
        ap = os.path.join(P["assessments"], f"{a}.json")
        if not os.path.exists(ap):
            errs.append(f"assessments/{a}.json is missing: the {a} analyst's assessment is part of the decision")
            continue
        doc = load(ap, f"assessments/{a}.json")
        if doc.get("analyst") != a:
            errs.append(f"assessments/{a}.json: 'analyst' must be {a!r}")
        bad = audit_file(ap, root)
        if bad:
            errs.append(f"assessments/{a}.json cites numbers found nowhere in the evidence or criteria: "
                        + ", ".join(sorted({b['number'] for b in bad})[:8]))

    # The human feedback record: both checkpoints answered, and the same in decision.json as in the file.
    hf = dec.get("human_feedback")
    if not isinstance(hf, dict) or any((hf.get(cp) or {}).get("status") != "completed" for cp in ("checkpoint_1", "checkpoint_2")):
        errs.append("decision.json 'human_feedback' must record both checkpoints as completed: decide only after the "
                    "user has answered checkpoint 2")
    elif not os.path.exists(P["feedback"]):
        errs.append("05_selection/decision/human_feedback.json is missing: write the record there too")
    elif load(P["feedback"], "human_feedback.json") != hf:
        errs.append("decision.json 'human_feedback' differs from human_feedback.json: write the same record to both")

    cands = {c["experiment_id"]: c for c in ev["candidates"]}
    reg = load_registry(P["registry"])
    sm = ev["selection_metric"]["name"]
    agreed = [m["id"] for m in crit.get("agreed_success_metrics") or []]
    sm_ids = [x for x in g(crit, "selection_metric", "traces_to") or [] if x in agreed]
    status, sid = dec.get("status"), dec.get("selected_experiment_id")
    rule = g(ev, "rule_outcome", "experiment_id")
    stmt = dec.get("selection_statement") or ""
    if status not in ("approved", "no_model_approved"):
        errs.append("status must be approved or no_model_approved")
    if status == "approved":
        c = cands.get(sid)
        if c is None:
            errs.append(f"selected_experiment_id {sid!r} is not a completed experiment in the evidence")
        else:
            if not c["eligible"]:
                errs.append(f"{sid} fails an agreed gate: " + "; ".join(x["rule"] for x in c["gates"] if not x["passed"]))
            if not c["vs_baseline"]["meets_requirement"]:
                errs.append(f"{sid} doesn't meet the agreed baseline requirement")
            if c.get("meaningfully_worse_than_best"):
                errs.append(f"{sid} is meaningfully worse than {ev['best_eligible']} on the agreed selection metric")
        if not stmt or sid not in stmt:
            errs.append("selection_statement must name the selected run")
        if not has_keywords(stmt, sm):
            errs.append(f"selection_statement must name the agreed selection metric ({ev['selection_metric']['label']})")
        if sm_ids and not any(re.search(rf"\b{re.escape(x)}\b", stmt) for x in sm_ids):
            errs.append(f"selection_statement must name the success metric the selection metric serves ({', '.join(sm_ids)})")
    elif status == "no_model_approved":
        if sid is not None:
            errs.append("selected_experiment_id must be null when no model is approved")
        if not (dec.get("no_model_reason") or "").strip():
            errs.append("no_model_reason is required when no model is approved")
    chosen = sid if status == "approved" else None
    if chosen != rule:
        dv = dec.get("deviation") or {}
        if dec.get("follows_rule_outcome") is not False or not (dv.get("why") or "").strip() or dv.get("rule_outcome") != rule:
            errs.append(f"the agreed rules give {rule or 'no model'}, the decision gives {chosen or 'no model'}: set "
                        f"follows_rule_outcome false and a deviation with rule_outcome {rule!r} and why")
    elif dec.get("follows_rule_outcome") is not True or dec.get("deviation"):
        errs.append("the decision matches the rule outcome: set follows_rule_outcome true and deviation null")

    steps = dec.get("reasoning_steps") or []
    if not steps:
        errs.append("reasoning_steps is empty")
    for i, s in enumerate(steps):
        if not s.get("name") or not s.get("text"):
            errs.append(f"reasoning_steps[{i}] needs name and text")
        unknown = [x for x in s.get("result") or [] if x not in cands]
        if unknown:
            errs.append(f"reasoning_steps[{i}] names {', '.join(unknown)}, which are not candidates")

    fams = {}
    for r in reg:
        if r.get("role") == "experiment":
            fams.setdefault(r["model_family"], []).append(r)
    sel_fam = cands[sid]["model_family"] if chosen and sid in cands else None
    rej = dec.get("rejected") or []
    named = [x.get("model_family") for x in rej]
    for f in fams:
        if f != sel_fam and named.count(f) != 1:
            errs.append(f"rejected must list family {f} exactly once")
    for x in rej:
        f, cat, e = x.get("model_family"), x.get("category"), x.get("best_experiment_id")
        w = f"rejected {f}"
        if f not in fams or f == sel_fam:
            errs.append(f"{w}: not a family to reject")
            continue
        if cat not in CATEGORIES:
            errs.append(f"{w}: category {cat!r} is not one of {', '.join(CATEGORIES)}")
        for k in ("strongest_result", "limitation", "reason"):
            if not (x.get(k) or "").strip():
                errs.append(f"{w}: needs '{k}'")
        if cat == "failed":
            if any(r.get("status") == "completed" for r in fams[f]):
                errs.append(f"{w}: 'failed', but the family has completed runs")
            continue
        c = cands.get(e)
        if c is None or c["model_family"] != f:
            errs.append(f"{w}: best_experiment_id {e!r} is not a completed run of the family")
            continue
        s = cands.get(sid) if chosen else None
        why = None
        if cat == "overfitted" and not any(gt["metric"] == "overfit_gap" and not gt["passed"] for gt in c["gates"]):
            why = "it passes the overfitting gate"
        elif cat == "poorly_calibrated" and not any(gt["metric"] in ("ece", "brier") and not gt["passed"] for gt in c["gates"]) \
                and not (s and (c["metrics"].get("ece") or 0) > (s["metrics"].get("ece") or 0)):
            why = "it passes the calibration gates and isn't worse calibrated than the selected run"
        elif cat == "not_better_than_baseline" and c["vs_baseline"]["meets_requirement"]:
            why = "it meets the baseline requirement"
        elif cat == "inferior" and s and c["selection_value"] >= s["selection_value"]:
            why = f"its {sm} is not below the selected run's"
        elif cat == "computationally_expensive" and s and not any(
                (c["cost"].get(k) or 0) > (s["cost"].get(k) or 0) for k in ("train_seconds", "predict_ms_per_1k_rows", "model_size_bytes")):
            why = "it costs no more than the selected run to train, score or store"
        elif cat == "unstable" and s and (c.get("period_spread") or 0) <= (s.get("period_spread") or 0):
            why = "its metric varies across months no more than the selected run's"
        if why:
            errs.append(f"{w}: category {cat}, but {why}")

    bad = audit_json({k: v for k, v in dec.items() if k not in ("decided_at",)}, evidence_pool(root))
    if bad:
        errs.append("decision.json cites numbers found nowhere in the evidence or criteria: "
                    + ", ".join(f"{b['number']} ({b['field']})" for b in bad[:8]))

    if not os.path.exists(P["memo"]):
        errs.append("decision.md is missing")
    else:
        with open(P["memo"]) as fh:
            memo = fh.read()
        heads = [h.strip() for h in re.findall(r"^##\s+(.+)$", memo, re.M)]
        pos = []
        for s in MEMO_SECTIONS:
            i = next((k for k, h in enumerate(heads) if h.lower().startswith(s.lower())), None)
            if i is None:
                errs.append(f"decision.md needs a section '## {s}'")
            pos.append(i)
        got = [p for p in pos if p is not None]
        if got != sorted(got):
            errs.append("decision.md sections must come in this order: " + ", ".join(MEMO_SECTIONS))
        first = re.split(r"^##\s+", memo, flags=re.M)
        succ = next((s for s in first if s.lower().startswith(MEMO_SECTIONS[0].lower())), "")
        for a in agreed:
            if not re.search(rf"\b{re.escape(a)}\b", succ):
                errs.append(f"decision.md's '{MEMO_SECTIONS[0]}' section must name agreed success metric {a}")
        if not has_keywords(succ, sm):
            errs.append(f"decision.md's '{MEMO_SECTIONS[0]}' section must name the selection metric")
        dec_sec = next((s for s in first if s.lower().startswith("the decision")), "")
        if chosen and sid not in dec_sec:
            errs.append("decision.md's 'The decision' section must name the selected run")
        bad = audit_text(memo, evidence_pool(root))
        if bad:
            errs.append("decision.md cites numbers found nowhere in the evidence or criteria: "
                        + ", ".join(f"{b['number']} (line {b['line']})" for b in bad[:10]))
    return errs


# ------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=DEFAULT_ROOT, help="the experimentation root (default: %(default)s)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check-criteria", action="store_true", help="validate criteria.json; reads no result")
    mode.add_argument("--summary", action="store_true", help="print the summary of the existing evidence.json")
    mode.add_argument("--audit", metavar="FILE", help="list numbers in FILE that trace to nothing in the evidence or criteria")
    mode.add_argument("--check-decision", action="store_true", help="validate decision.json and decision.md")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    project = os.getcwd()
    try:
        if not os.path.isdir(root):
            raise Refused(f"experimentation root not found: {root}")
        if args.check_criteria:
            errs = check_criteria(root, project)
            print("criteria.json passes." if not errs else "criteria.json has problems:\n  - " + "\n  - ".join(errs))
            return 0 if not errs else 1
        if args.summary:
            print(summary(load(paths(root)["evidence"], "evidence.json")))
            return 0
        if args.audit:
            path = os.path.abspath(args.audit)
            bad = audit_file(path, root)
            if not bad:
                print(f"Audit passed: every number in {os.path.basename(path)} traces to the evidence or criteria.")
                return 0
            print(f"{len(bad)} number(s) in {os.path.basename(path)} trace to nothing in the evidence or criteria:")
            for b in bad[:40]:
                print(f"  {b.get('line', b.get('field'))}: {b['number']}  {b['text']}")
            return 1
        if args.check_decision:
            errs = check_decision(root)
            print("Decision passes every check." if not errs else "The decision has problems:\n  - " + "\n  - ".join(errs))
            return 0 if not errs else 1
        ev = compute(root, project)
        print(summary(ev))
        print(f"\nWrote {paths(root)['evidence']}")
        return 0
    except Refused as e:
        print(f"Refused: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
