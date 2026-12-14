#!/usr/bin/env python3
"""Run real ML1 experiments on the grocery database and write the experiment registry.

    python3 scripts/run_grocery_experiments.py [--db data/grocery_delivery.db] [--out "modelling & experimentation"]
    python3 scripts/run_grocery_experiments.py --finalize      (after the decisive agent has decided)

A stand-in for stage 6 (the ML Solution Agent, not built yet). It runs actual
scikit-learn experiments, so the Experimentation DAG agent has a real experiment history
to draw. It writes the registry contract described in
plugins/experimentation-dag-agent/reference/registry-contract.md:

  01_plan/modelling_plan.json        the plan, written before any experiment runs
  03_experiments/registry.jsonl      one record per run, appended as each run ends
  03_experiments/run_log.txt         timestamped launch and finish lines
  03_experiments/<EXP>/              config.json, metrics.json, curves.json and validation_scores.npz per run
  03_experiments/validation_outcomes.npz   each validation order's label, delivery minutes, day, month and zone

The model is not chosen here. The decisive agent (plugins/decisive-agent) reads the agreed success metrics and
this registry and writes 05_selection/decision/. Then --finalize acts on that decision and writes:
  04_models/<EXP>/                   weights, preprocessing, config and history of the selected run
  05_selection/selection.json        the comparison, the decisions and how the selection was made
  05_selection/model_card.md         the selected model's card

Problem (from formulations/2026-12-09-grocery-delivery-delays.json, ML1): for each on-demand
order, at the moment it is placed, estimate P(total delivery time >= 45 min) using only what
was known then. Later checkpoints (landmarks) in the order's life are out of scope here.

How decisions are made, so that no reason is invented:
  - Each next experiment is chosen by the plan's decision rules, applied to the previous
    run's recorded metrics. Its launch_reason is written before it runs, quoting those numbers.
  - observed_outcome and conclusion are written after the run, from its own metrics.
  - Selection is the decisive agent's, against criteria written before it reads any result.
    --finalize refits only the selected run, checks it reproduces its recorded validation metrics,
    and scores the test set once, for the selected model and the baseline only.
  - EXP_003 asks for L1 regularisation with the lbfgs solver, which doesn't support it. This
    reproduces a common configuration mistake, so the registry contains a genuinely failed
    run and the recovery from it.
"""
import argparse
import bisect
import shutil
import datetime as dt
import hashlib
import json
import os
import pickle
import sqlite3
import sys
import time
import warnings

import numpy as np
import sklearn
from sklearn.calibration import calibration_curve
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss, log_loss, precision_recall_curve,
                             roc_auc_score, roc_curve)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FORMULATION = "formulations/2026-12-09-grocery-delivery-delays.json"
TRAIN_END, VAL_END = "2026-09-01", "2026-11-01"          # train < TRAIN_END <= validation < VAL_END <= test
ZONES, STORES = ["central", "east", "north", "south", "west"], ["S1", "S2", "S3", "S4"]
CONDITIONS = ["dry", "light_rain", "heavy_rain", "snow"]
EPOCH = dt.datetime(2025, 1, 1)
SEED = 42
BUDGET_PER_FAMILY = 4
RULES = {
    "primary_metric": "pr_auc",
    "overfitting_metric": "roc_auc",
    "overfitting_metric_why": ("PR-AUC depends on prevalence, and the late share rises sharply in the validation window "
                               "(October 2026), so a train-minus-validation PR-AUC gap mixes overfitting with the shift. "
                               "ROC-AUC does not depend on prevalence, so its gap is used to judge overfitting."),
    "overfitting_gap_threshold": 0.05,
    "improvement_threshold": 0.005,
    "tie_margin": 0.005,
    "baseline_margin_required": 0.02,
    "alert_budget_share": 0.10,
    "selection": ("Chosen by the decisive agent against the success metrics agreed in the formulation. Its criteria "
                  "(selection metric, gates, what counts as a meaningful difference, tie-break) are written before it "
                  "reads any result, in 05_selection/decision/criteria.json."),
}
FAMILIES = [
    {"model_family": "logistic_regression", "model_name": "Logistic Regression", "interpretability": "high",
     "why_shortlisted": "A transparent, well-calibrated linear benchmark. If it matches the tree models, its "
                        "coefficients are easier for dispatch managers and Ops IT to trust and maintain.",
     "assumptions": ["Log-odds of a late delivery are linear in the (scaled) features",
                     "Interactions, such as load mattering more in some zones, exist only if added as features"],
     "advantages": ["Fast to train and score", "Coefficients are interpretable", "Usually well calibrated"],
     "limitations": ["Misses non-linear and interaction effects unless they are engineered",
                     "Sensitive to feature scaling and correlated inputs"],
     "expected_to_improve": ["pr_auc", "brier", "recall_at_10pct_budget"]},
    {"model_family": "random_forest", "model_name": "Random Forest", "interpretability": "medium",
     "why_shortlisted": "Captures non-linear load effects and zone-by-hour interactions without feature "
                        "engineering, and is robust to outliers in distance and basket size.",
     "assumptions": ["Training rows are exchangeable within the training window",
                     "Relationships seen before September 2026 persist into the validation window"],
     "advantages": ["Models interactions automatically", "Little tuning needed for a reasonable result",
                    "Robust to feature scale"],
     "limitations": ["Deep trees overfit and produce poorly calibrated, extreme probabilities",
                     "Large models: memory and scoring time grow with trees and depth",
                     "Can't extrapolate beyond load levels seen in training"],
     "expected_to_improve": ["pr_auc", "roc_auc", "recall_at_10pct_budget"]},
    {"model_family": "hist_gradient_boosting", "model_name": "Histogram Gradient Boosting", "interpretability": "medium",
     "why_shortlisted": "Gradient-boosted trees (scikit-learn's LightGBM-style learner) usually give the best "
                        "accuracy on tabular data like this, train fast, and support early stopping.",
     "assumptions": ["Training rows are exchangeable within the training window",
                     "An internal early-stopping split is representative of the training period"],
     "advantages": ["Strong accuracy on tabular data", "Fast training with binned features",
                    "Built-in early stopping and L2 regularisation"],
     "limitations": ["Overfits without early stopping or regularisation",
                     "Less transparent than a linear model; needs SHAP or similar to explain",
                     "Can't extrapolate beyond load levels seen in training"],
     "expected_to_improve": ["pr_auc", "brier", "recall_at_10pct_budget"]},
]
FAMILY = {f["model_family"]: f for f in FAMILIES}


# --------------------------------------------------------------------- data

def minutes(ts):
    return (dt.datetime.fromisoformat(ts) - EPOCH).total_seconds() / 60.0


def build_dataset(db):
    """Point-in-time features at placement for on-demand orders that were delivered."""
    con = sqlite3.connect(f"file:{os.path.abspath(db)}?mode=ro", uri=True)
    orders = con.execute("SELECT order_id, zone_id, store_id, order_type, placed_at, item_count, basket_value_gbp, "
                         "distance_km FROM orders").fetchall()
    ends = {}
    for oid, kind, at in con.execute("SELECT order_id, event_type, event_at FROM order_events "
                                     "WHERE event_type IN ('delivered', 'cancelled')"):
        ends[oid] = (kind, at)
    weather = {d: (p, c) for d, p, c in con.execute("SELECT weather_date, precipitation_mm, condition FROM weather_daily")}
    holidays = {d for (d,) in con.execute("SELECT holiday_date FROM holidays")}
    rostered = {}
    for zone, s, e in con.execute("SELECT zone_id, shift_start, shift_end FROM shifts"):
        a, b = dt.datetime.fromisoformat(s), dt.datetime.fromisoformat(e)
        h = a
        while h < b:
            key = (zone, h.strftime("%Y-%m-%d %H"))
            rostered[key] = rostered.get(key, 0) + 1
            h += dt.timedelta(hours=1)
    con.close()

    starts, finishes, done = {z: [] for z in ZONES}, {z: [] for z in ZONES}, {z: [] for z in ZONES}
    for oid, zone, _, typ, placed, *_ in orders:
        starts[zone].append(minutes(placed))
        if oid in ends:
            finishes[zone].append(minutes(ends[oid][1]))
            if typ == "on_demand" and ends[oid][0] == "delivered":
                t_del = minutes(ends[oid][1])
                done[zone].append((t_del, t_del - minutes(placed)))
    for z in ZONES:
        starts[z].sort()
        finishes[z].sort()
        done[z].sort()
    done_t = {z: [d[0] for d in done[z]] for z in ZONES}
    done_cum = {z: np.concatenate([[0.0], np.cumsum([d[1] for d in done[z]])]) for z in ZONES}
    done_late = {z: np.concatenate([[0.0], np.cumsum([d[1] >= 45 for d in done[z]])]) for z in ZONES}

    names = (["hour", "day_of_week", "is_weekend", "is_holiday", "item_count", "basket_value_gbp", "distance_km",
              "precipitation_mm", "orders_placed_zone_last_60m", "open_orders_zone", "drivers_rostered_zone",
              "open_orders_per_rostered_driver", "recent_mean_delivery_min_zone_2h", "recent_late_share_zone_2h"]
             + [f"zone_{z}" for z in ZONES] + [f"store_{s}" for s in STORES] + [f"weather_{c}" for c in CONDITIONS])
    rows, y, month, keys, mins, zone_of = [], [], [], [], [], []
    for oid, zone, store, typ, placed, items, basket, dist in orders:
        if typ != "on_demand" or oid not in ends or ends[oid][0] != "delivered":
            continue
        tau = minutes(placed)
        p = dt.datetime.fromisoformat(placed)
        day = placed[:10]
        precip, cond = weather.get(day, (np.nan, None))
        st, fi = starts[zone], finishes[zone]
        open_now = bisect.bisect_left(st, tau) - bisect.bisect_right(fi, tau)
        drivers = rostered.get((zone, placed[:13]), 0)
        lo, hi = bisect.bisect_right(done_t[zone], tau - 120), bisect.bisect_left(done_t[zone], tau)
        n_recent = hi - lo
        recent_mean = (done_cum[zone][hi] - done_cum[zone][lo]) / n_recent if n_recent else np.nan
        recent_late = (done_late[zone][hi] - done_late[zone][lo]) / n_recent if n_recent else np.nan
        rows.append([p.hour, p.weekday(), int(p.weekday() >= 5), int(day in holidays), items, basket, dist, precip,
                     bisect.bisect_left(st, tau) - bisect.bisect_left(st, tau - 60), open_now, drivers,
                     open_now / max(drivers, 0.5), recent_mean, recent_late]
                    + [int(zone == z) for z in ZONES] + [int(store == s) for s in STORES]
                    + [int(cond == c) for c in CONDITIONS])
        y.append(int(minutes(ends[oid][1]) - tau >= 45))
        mins.append(round(minutes(ends[oid][1]) - tau, 2))
        zone_of.append(zone)
        month.append(placed[:7])
        keys.append(placed)
    X, y, keys, month = np.array(rows, dtype=float), np.array(y), np.array(keys), np.array(month)
    mins, zone_of = np.array(mins, dtype=float), np.array(zone_of)
    order = np.argsort(keys, kind="stable")
    return X[order], y[order], keys[order], month[order], names, mins[order], zone_of[order]


def add_interactions(X, names):
    """Zone x load and zone x peak-hour terms, so a linear model can express zone-specific effects."""
    col = {n: i for i, n in enumerate(names)}
    peak = np.isin(X[:, col["hour"]], [12, 13, 17, 18, 19, 20]).astype(float)
    extra, extra_names = [], []
    for z in ZONES:
        zc = X[:, col[f"zone_{z}"]]
        for base in ("open_orders_zone", "open_orders_per_rostered_driver"):
            extra.append(zc * X[:, col[base]])
            extra_names.append(f"zone_{z}_x_{base}")
        extra.append(zc * peak)
        extra_names.append(f"zone_{z}_x_peak_hour")
    return np.column_stack([X] + extra), names + extra_names


# --------------------------------------------------------------------- metrics

def ece(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    return float(sum(abs(p[idx == b].mean() - y[idx == b].mean()) * (idx == b).mean() for b in range(bins) if (idx == b).any()))


def metrics(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    k = max(1, int(round(RULES["alert_budget_share"] * len(p))))
    flagged = p >= np.sort(p)[::-1][k - 1]
    tp = int((flagged & (y == 1)).sum())
    return {"pr_auc": round(float(average_precision_score(y, p)), 4), "roc_auc": round(float(roc_auc_score(y, p)), 4),
            "brier": round(float(brier_score_loss(y, p)), 4), "log_loss": round(float(log_loss(y, p)), 4),
            "ece": round(ece(y, p), 4), "recall_at_10pct_budget": round(tp / max(1, int(y.sum())), 4),
            "precision_at_10pct_budget": round(tp / max(1, int(flagged.sum())), 4),
            "prevalence": round(float(y.mean()), 4), "n": int(len(y))}


def thin(xs, ys, n=120):
    idx = np.unique(np.linspace(0, len(xs) - 1, min(n, len(xs))).astype(int))
    return [[round(float(xs[i]), 4), round(float(ys[i]), 4)] for i in idx]


def curves(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    fpr, tpr, _ = roc_curve(y, p)
    prec, rec, _ = precision_recall_curve(y, p)
    frac, mean_pred = calibration_curve(y, p, n_bins=10, strategy="quantile")
    k = max(1, int(round(RULES["alert_budget_share"] * len(p))))
    flagged = p >= np.sort(p)[::-1][k - 1]
    return {"roc": thin(fpr, tpr), "pr": thin(rec[::-1], prec[::-1]),
            "calibration": [[round(float(a), 4), round(float(b), 4)] for a, b in zip(mean_pred, frac)],
            "confusion": {"rule": "the riskiest 10% of orders flagged as late",
                          "tp": int((flagged & (y == 1)).sum()), "fp": int((flagged & (y == 0)).sum()),
                          "fn": int((~flagged & (y == 1)).sum()), "tn": int((~flagged & (y == 0)).sum())}}


def loss_curve(model, family, Xtr, ytr, Xva, yva):
    """Train and validation log loss as the model grows, where the model exposes it."""
    rng = np.random.RandomState(SEED)
    sub = rng.choice(len(ytr), size=min(15000, len(ytr)), replace=False)
    out = []
    if family == "hist_gradient_boosting":
        n = model.n_iter_
        marks = set(np.unique(np.linspace(1, n, min(40, n)).astype(int)))
        for i, (ptr, pva) in enumerate(zip(model.staged_predict_proba(Xtr[sub]), model.staged_predict_proba(Xva)), 1):
            if i in marks:
                out.append({"iteration": i, "train_loss": round(float(log_loss(ytr[sub], ptr[:, 1], labels=[0, 1])), 4),
                            "validation_loss": round(float(log_loss(yva, pva[:, 1], labels=[0, 1])), 4)})
        return out
    if family == "random_forest":
        trees = model.estimators_
        acc_tr, acc_va, done = np.zeros(len(sub)), np.zeros(len(yva)), 0
        marks = sorted(set([5, 10, 25, 50, 100, 150, 200, 300, 400, len(trees)]) & set(range(1, len(trees) + 1)))
        for m in marks:
            for t in trees[done:m]:
                acc_tr += t.predict_proba(Xtr[sub])[:, 1]
                acc_va += t.predict_proba(Xva)[:, 1]
            done = m
            out.append({"iteration": m, "train_loss": round(float(log_loss(ytr[sub], np.clip(acc_tr / m, 1e-6, 1 - 1e-6), labels=[0, 1])), 4),
                        "validation_loss": round(float(log_loss(yva, np.clip(acc_va / m, 1e-6, 1 - 1e-6), labels=[0, 1])), 4)})
        return out
    return None


# --------------------------------------------------------------------- runner

def fit_model(family, hp, Xtr, ytr):
    """Impute and scale, then fit the family's model with the run's hyperparameters and the fixed seed."""
    pre = Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)), ("scale", StandardScaler())])
    Ztr = pre.fit_transform(Xtr)
    model = {"logistic_regression": LogisticRegression, "random_forest": RandomForestClassifier,
             "hist_gradient_boosting": HistGradientBoostingClassifier}[family](
        **hp, random_state=SEED, **({"n_jobs": -1} if family == "random_forest" else {}))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        model.fit(Ztr, ytr)
    return model, pre, sorted({str(w.message)[:160] for w in caught})


class Runner:
    def __init__(self, out, data):
        self.out, self.d = out, data
        self.registry, self.n = [], 0
        os.makedirs(os.path.join(out, "03_experiments"), exist_ok=True)
        self.reg_path = os.path.join(out, "03_experiments", "registry.jsonl")
        self.log_path = os.path.join(out, "03_experiments", "run_log.txt")
        for p in (self.reg_path, self.log_path):
            if os.path.exists(p):
                os.remove(p)

    def log(self, msg):
        with open(self.log_path, "a") as fh:
            fh.write(f"{dt.datetime.now().isoformat(timespec='seconds')}  {msg}\n")

    def rel(self, *parts):
        return "/".join(parts)

    def save_json(self, rel, obj):
        path = os.path.join(self.out, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            json.dump(obj, fh, indent=1)
        return rel

    def save_scores(self, rel, scores):
        """The run's validation scores, one per validation order in time order, so later stages can resample them."""
        path = os.path.join(self.out, *rel.split("/"))
        np.savez_compressed(path, scores=np.asarray(scores, dtype=np.float64))
        return rel

    def run(self, family, hp, feature_set, parent=None, changes=None, reason=None, expected=None):
        exp_id = f"EXP_{self.n:03d}"
        self.n += 1
        d = self.d
        rec = {"experiment_id": exp_id, "model_family": family,
               "model_name": "Zone x hour late-rate rule" if family == "rule_baseline" else FAMILY[family]["model_name"],
               "role": "baseline" if family == "rule_baseline" else "experiment",
               "parent_experiment_id": parent, "launched_at": dt.datetime.now().isoformat(timespec="seconds"),
               "dataset_version": d["version"], "split": d["split"], "feature_set": feature_set,
               "hyperparameters": hp, "changes": changes or [], "launch_reason": reason,
               "expected_improvement": expected}
        self.log(f"LAUNCH {exp_id} {rec['model_name']} parent={parent} hyperparameters={json.dumps(hp)}")
        t0 = time.time()
        try:
            Xtr, Xva = d["X"][feature_set]["train"], d["X"][feature_set]["validation"]
            ytr, yva = d["y"]["train"], d["y"]["validation"]
            if family == "rule_baseline":
                model, pre = baseline_fit(d), None
                ptr, pva = baseline_predict(model, d, "train"), baseline_predict(model, d, "validation")
                iters, lc = None, None
            else:
                model, pre, caught = fit_model(family, hp, Xtr, ytr)
                Ztr, Zva = pre.transform(Xtr), pre.transform(Xva)
                rec["training_warnings"] = caught or None
                train_s = time.time() - t0
                ptr, pva = model.predict_proba(Ztr)[:, 1], model.predict_proba(Zva)[:, 1]
                iters = int(getattr(model, "n_iter_", [None])[0] if family == "logistic_regression" else
                            getattr(model, "n_iter_", None) or len(getattr(model, "estimators_", []) or []) or 0) or None
                lc = loss_curve(model, family, Ztr, ytr, Zva, yva)
            train_s = time.time() - t0
            tm, vm = metrics(ytr, ptr), metrics(yva, pva)
            by_month = {}
            for m in sorted(set(d["month"]["validation"])):
                mask = d["month"]["validation"] == m
                by_month[m] = round(float(average_precision_score(yva[mask], pva[mask])), 4)
            t1 = time.time()
            if family == "rule_baseline":
                baseline_predict(model, d, "validation")
                predict_ms = (time.time() - t1) * 1000 * 1000 / len(yva)
            else:
                model.predict_proba(Zva[:1000])
                predict_ms = (time.time() - t1) * 1000 * 1000 / min(1000, len(yva))
            gap = round(tm["roc_auc"] - vm["roc_auc"], 4)
            size = len(pickle.dumps(model))
            rec["complexity"] = complexity(model, family)
            rec.update({
                "status": "completed",
                "training": {"metrics": tm, "loss": tm["log_loss"], "iterations": iters, "duration_s": round(train_s, 2)},
                "validation": {"metrics": vm, "loss": vm["log_loss"],
                               "primary_metric": {"name": "pr_auc", "value": vm["pr_auc"]},
                               "primary_metric_by_period": by_month},
                "overfitting": {"metric": "roc_auc", "train_minus_validation": gap,
                                "threshold": RULES["overfitting_gap_threshold"],
                                "flagged": gap > RULES["overfitting_gap_threshold"]},
                "cost": {"train_seconds": round(train_s, 2), "predict_ms_per_1k_rows": round(predict_ms, 2),
                         "model_size_bytes": size},
                "error": None,
            })
            cur = curves(yva, pva)
            cur["learning_curve"] = lc
            cur["learning_curve_metric"] = "log_loss" if lc else None
            base = self.rel("03_experiments", exp_id)
            rec["artifacts"] = {
                "config": self.save_json(f"{base}/config.json", {"experiment_id": exp_id, "model_family": family,
                                                                  "hyperparameters": hp, "feature_set": feature_set,
                                                                  "features": d["names"][feature_set], "seed": SEED,
                                                                  "sklearn_version": sklearn.__version__}),
                "metrics": self.save_json(f"{base}/metrics.json", {"training": tm, "validation": vm,
                                                                    "validation_primary_metric_by_period": by_month}),
                "curves": self.save_json(f"{base}/curves.json", cur),
                "validation_scores": self.save_scores(f"{base}/validation_scores.npz", pva),
                "model_weights": None, "preprocessing": None,
            }
            rec["_model"], rec["_pre"] = model, pre
        except Exception as e:
            rec.update({"status": "failed", "training": None, "validation": None, "overfitting": None, "cost": None,
                        "complexity": None,
                        "error": {"type": type(e).__name__, "message": str(e)[:400]},
                        "artifacts": {"config": self.save_json(f"03_experiments/{exp_id}/config.json",
                                                               {"experiment_id": exp_id, "model_family": family,
                                                                "hyperparameters": hp, "feature_set": feature_set,
                                                                "seed": SEED, "sklearn_version": sklearn.__version__}),
                                      "metrics": None, "curves": None, "model_weights": None, "preprocessing": None}})
        rec["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        rec["duration_s"] = round(time.time() - t0, 2)
        self.log(f"FINISH {exp_id} status={rec['status']}"
                 + (f" validation_pr_auc={rec['validation']['metrics']['pr_auc']}" if rec["status"] == "completed"
                    else f" error={rec['error']['type']}: {rec['error']['message'][:120]}"))
        self.registry.append(rec)
        return rec

    def conclude(self, rec, parent, diagnosis, action, stop):
        """observed_outcome and conclusion, from the run's own numbers; written after it ends."""
        worked, didnt = [], []
        if rec["status"] == "failed":
            rec["observed_outcome"] = f"Failed before producing results: {rec['error']['type']}: {rec['error']['message'][:160]}"
            didnt.append(f"The run raised {rec['error']['type']}, so no model was trained.")
        else:
            v, g, t = rec["validation"]["metrics"], rec["overfitting"], rec["training"]["metrics"]
            gap = g["train_minus_validation"]
            parts = [f"Validation PR-AUC {v['pr_auc']:.4f} at prevalence {v['prevalence']:.4f} (ROC-AUC {v['roc_auc']:.4f}, "
                     f"Brier {v['brier']:.4f}, recall at 10% alert budget {v['recall_at_10pct_budget']:.4f}); "
                     f"train-validation ROC-AUC gap {gap:.4f}"]
            months = rec["validation"]["primary_metric_by_period"]
            if len(months) > 1:
                parts.append("validation PR-AUC by month: " + ", ".join(f"{k} {months[k]:.4f}" for k in sorted(months)))
            if parent and parent["status"] == "completed":
                pv = parent["validation"]["metrics"]
                delta = v["pr_auc"] - pv["pr_auc"]
                parts.append(f"{'+' if delta >= 0 else ''}{delta:.4f} PR-AUC vs {parent['experiment_id']}")
                if delta >= RULES["improvement_threshold"]:
                    worked.append(f"Validation PR-AUC rose from {pv['pr_auc']:.4f} to {v['pr_auc']:.4f}.")
                elif delta >= 0:
                    didnt.append(f"Validation PR-AUC rose only {delta:.4f} ({pv['pr_auc']:.4f} to {v['pr_auc']:.4f}), "
                                 f"below the {RULES['improvement_threshold']} improvement threshold.")
                else:
                    didnt.append(f"Validation PR-AUC fell from {pv['pr_auc']:.4f} to {v['pr_auc']:.4f}.")
                pg = parent["overfitting"]
                if pg["flagged"] and not g["flagged"]:
                    worked.append(f"The ROC-AUC gap fell from {pg['train_minus_validation']:.4f} to {gap:.4f}, under the "
                                  f"{g['threshold']} threshold.")
                if v["brier"] > pv["brier"] + 0.001:
                    didnt.append(f"Calibration got worse: Brier {pv['brier']:.4f} to {v['brier']:.4f}.")
                elif v["brier"] < pv["brier"] - 0.001:
                    worked.append(f"Calibration improved: Brier {pv['brier']:.4f} to {v['brier']:.4f}.")
            if g["flagged"]:
                didnt.append(f"Overfitting: train ROC-AUC {t['roc_auc']:.4f} vs validation {v['roc_auc']:.4f}, a gap of "
                             f"{gap:.4f}, above {g['threshold']}.")
            elif not parent:
                worked.append(f"No sign of overfitting: train ROC-AUC {t['roc_auc']:.4f} vs validation {v['roc_auc']:.4f} "
                              f"(gap {gap:.4f}, threshold {g['threshold']}).")
            bm = rec.get("_baseline_val")
            if bm is not None:
                beat = v["pr_auc"] >= bm + RULES["baseline_margin_required"]
                (worked if beat else didnt).append(
                    f"{'Beats' if beat else 'Does not clearly beat'} the rule baseline: validation PR-AUC {v['pr_auc']:.4f} "
                    f"vs {bm:.4f}, required margin {RULES['baseline_margin_required']}.")
            rec["observed_outcome"] = "; ".join(parts) + "."
        rec["conclusion"] = {"worked": worked, "did_not_work": didnt, "learned": diagnosis or stop,
                             "next_step": action or f"Stop this family: {stop}"}

    def write(self, rec):
        clean = {k: v for k, v in rec.items() if not k.startswith("_")}
        with open(self.reg_path, "a") as fh:
            fh.write(json.dumps(clean) + "\n")


def baseline_fit(d):
    """Late rate per zone and hour in the training window; zone rate, then the overall rate, as fallbacks."""
    Xtr, ytr, col = d["X"]["base"]["train"], d["y"]["train"], d["col"]
    zone = np.argmax(Xtr[:, [col[f"zone_{z}"] for z in ZONES]], axis=1)
    hour = Xtr[:, col["hour"]].astype(int)
    table = {}
    for z in range(len(ZONES)):
        zm = zone == z
        table[(z, None)] = float(ytr[zm].mean()) if zm.any() else float(ytr.mean())
        for h in range(24):
            m = zm & (hour == h)
            if m.sum() >= 30:
                table[(z, h)] = float(ytr[m].mean())
    table[(None, None)] = float(ytr.mean())
    return table


def baseline_predict(table, d, part):
    X, col = d["X"]["base"][part], d["col"]
    zone = np.argmax(X[:, [col[f"zone_{z}"] for z in ZONES]], axis=1)
    hour = X[:, col["hour"]].astype(int)
    return np.array([table.get((z, h), table.get((z, None), table[(None, None)])) for z, h in zip(zone, hour)])


# --------------------------------------------------------------------- decision rules

def complexity(model, family):
    """Size of the fitted model, read from the model itself."""
    if family == "rule_baseline":
        return {"lookup_cells": len(model)}
    if family == "logistic_regression":
        coef = model.coef_.ravel()
        return {"coefficients": int(coef.size), "non_zero_coefficients": int((coef != 0).sum())}
    if family == "random_forest":
        return {"trees": len(model.estimators_), "total_nodes": int(sum(t.tree_.node_count for t in model.estimators_)),
                "max_depth_reached": int(max(t.tree_.max_depth for t in model.estimators_))}
    if family == "hist_gradient_boosting":
        return {"trees": int(model.n_iter_),
                "total_leaves": int(sum(int(p.nodes["is_leaf"].sum()) for it in model._predictors for p in it))}
    return None


def change(hp_old, hp_new):
    """{parameter, from, to}; a parameter the parent didn't set is marked added (from is null, the library default)."""
    out = []
    for k in sorted(set(hp_old) | set(hp_new)):
        if hp_old.get(k) != hp_new.get(k) or (k in hp_old) != (k in hp_new):
            c = {"parameter": k, "from": hp_old.get(k), "to": hp_new.get(k)}
            if k not in hp_old:
                c["added"] = True
            if k not in hp_new:
                c["removed"] = True
            out.append(c)
    return out


TREE_LADDER = {
    "random_forest": [({"max_depth": 12, "min_samples_leaf": 25}, "limit tree depth to 12 and require 25 orders per leaf"),
                      ({"min_samples_leaf": 100, "max_features": 0.5}, "require 100 orders per leaf and sample half the features per split"),
                      ({"max_depth": 8, "min_samples_leaf": 200}, "cap depth at 8 with 200 orders per leaf")],
    "hist_gradient_boosting": [({"learning_rate": 0.05, "early_stopping": True, "validation_fraction": 0.1,
                                 "n_iter_no_change": 20, "l2_regularization": 1.0, "max_iter": 1000},
                                "halve the learning rate, add L2 regularisation and stop early on an internal validation split"),
                               ({"max_leaf_nodes": 15, "min_samples_leaf": 100}, "use smaller trees (15 leaves) with 100 orders per leaf"),
                               ({"max_depth": 4, "l2_regularization": 5.0}, "cap depth at 4 and raise L2 regularisation to 5")],
}
TREE_REFINE = {
    "random_forest": ({"n_estimators": 400}, "double the number of trees to 400 to reduce the variance of the averaged prediction"),
    "hist_gradient_boosting": ({"learning_rate": 0.03, "max_iter": 2000}, "lower the learning rate to 0.03 and allow up to 2,000 iterations, for a finer fit under early stopping"),
}


def tree_next(family, history, hp, step):
    """(new_hp, changes, diagnosis, action, expected, new_step), or (None, stop_reason)."""
    last, parent = history[-1], (history[-2] if len(history) > 1 else None)
    if len(history) >= BUDGET_PER_FAMILY:
        return None, f"the experiment budget of {BUDGET_PER_FAMILY} runs for this family is used up."
    if last["status"] != "completed":
        return None, "the last run failed and this family has no automatic fix."
    g, v, t = last["overfitting"], last["validation"]["metrics"], last["training"]["metrics"]
    gap = g["train_minus_validation"]
    if g["flagged"] and step["reduce"] < len(TREE_LADDER[family]):
        upd, words = TREE_LADDER[family][step["reduce"]]
        new = {**hp, **upd}
        diagnosis = (f"{last['experiment_id']} overfitted: train ROC-AUC {t['roc_auc']:.4f} vs validation "
                     f"{v['roc_auc']:.4f} (gap {gap:.4f} > {g['threshold']}).")
        action = f"Reduce model complexity: {words}."
        return (new, change(hp, new), diagnosis, action,
                "A ROC-AUC gap under the threshold and equal or higher validation PR-AUC.", {**step, "reduce": step["reduce"] + 1})
    delta = None if parent is None or parent["status"] != "completed" else v["pr_auc"] - parent["validation"]["metrics"]["pr_auc"]
    improved = delta is None or delta >= RULES["improvement_threshold"]
    if not g["flagged"] and improved and not step["refined"]:
        upd, words = TREE_REFINE[family]
        new = {**hp, **upd}
        diagnosis = (f"{last['experiment_id']} generalises (ROC-AUC gap {gap:.4f} <= {g['threshold']})"
                     + (f" and raised validation PR-AUC by {delta:.4f} to {v['pr_auc']:.4f}." if delta is not None
                        else f", with validation PR-AUC {v['pr_auc']:.4f}."))
        action = words[0].upper() + words[1:] + "."
        return (new, change(hp, new), diagnosis, action,
                "A further gain in validation PR-AUC with the gap still under the threshold.", {**step, "refined": True})
    if g["flagged"]:
        return None, f"still overfitting (ROC-AUC gap {gap:.4f}) after every planned complexity reduction."
    if not improved:
        return None, (f"validation PR-AUC {v['pr_auc']:.4f} moved {delta:+.4f} from {parent['experiment_id']} "
                      f"({parent['validation']['metrics']['pr_auc']:.4f}), less than the {RULES['improvement_threshold']} "
                      "improvement threshold, so further tuning isn't justified.")
    return None, "the planned refinement has been tried and the gap is under control."


# --------------------------------------------------------------------- main

def prepare(db):
    """The point-in-time dataset, split by placement time, with each order's outcome kept for the decision's evidence."""
    X, y, keys, month, names, mins, zone_of = build_dataset(db)
    Xi, names_i = add_interactions(X, names)
    parts = {"train": keys < TRAIN_END, "validation": (keys >= TRAIN_END) & (keys < VAL_END), "test": keys >= VAL_END}
    db_hash = hashlib.sha256(open(db, "rb").read()).hexdigest()[:12]
    feat_hash = hashlib.sha256(X.tobytes() + y.tobytes()).hexdigest()[:12]
    split = {"strategy": "temporal hold-out by order placement time",
             "train": f"2025-09-01 to 2026-08-31 ({int(parts['train'].sum())} orders)",
             "validation": f"2026-09-01 to 2026-10-31 ({int(parts['validation'].sum())} orders; spans the October 2026 change)",
             "test": f"2026-11-01 to 2026-12-07 ({int(parts['test'].sum())} orders; scored once, for the selected model and the baseline)"}
    return {"X": {"base": {k: X[m] for k, m in parts.items()}, "interactions": {k: Xi[m] for k, m in parts.items()}},
            "y": {k: y[m] for k, m in parts.items()}, "month": {k: month[m] for k, m in parts.items()},
            "minutes": {k: mins[m] for k, m in parts.items()}, "zone": {k: zone_of[m] for k, m in parts.items()},
            "day": {k: np.array([x[:10] for x in keys[m]]) for k, m in parts.items()},
            "names": {"base": names, "interactions": names_i}, "col": {n: i for i, n in enumerate(names)},
            "version": f"grocery_delivery.db sha256:{db_hash} / ml1_at_placement features v1 sha256:{feat_hash}",
            "split": split}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", default=os.path.join(ROOT, "data", "grocery_delivery.db"))
    ap.add_argument("--out", default=os.path.join(ROOT, "modelling & experimentation"))
    ap.add_argument("--finalize", action="store_true",
                    help="act on 05_selection/decision/decision.json: refit the selected run, score the test set once, "
                         "save the model and write 05_selection/selection.json")
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    if not os.path.exists(args.db):
        sys.exit(f"Database not found: {args.db}. Build it with python3 scripts/build_grocery_db.py")
    if args.finalize:
        return finalize(args)
    t_start = time.time()
    d = prepare(args.db)
    split, names = d["split"], d["names"]["base"]

    os.makedirs(out, exist_ok=True)
    # A new run of experiments makes every later output stale: the decision, the selected model and the DAG.
    for stale in ("04_models", "05_selection", "06_reports"):
        if os.path.isdir(os.path.join(out, stale)):
            shutil.rmtree(os.path.join(out, stale))
            print(f"Removed {stale}/: it described the previous experiments.")
    plan = {
        "plan_id": "PLAN_ML1_AT_PLACEMENT_V1", "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "project": "grocery-delivery-delays", "source_formulation": FORMULATION, "ml_problem_id": "ML1",
        "business_problem": "Customer complaints about late grocery deliveries have risen; dispatch managers need early "
                            "warnings of orders likely to take 45 minutes or more, against a target of under 45 minutes.",
        "business_objective": "Total delivery time under 45 minutes, with dispatch managers warned early about orders at risk.",
        "ml_problem_type": "Binary classification",
        "prediction_target": "Y = 1 if total delivery time (placed to delivered) is 45 minutes or more, else 0",
        "prediction_unit": "One on-demand order, scored once at the moment it is placed",
        "scope_notes": ["Only the at-placement landmark is modelled here. Later landmarks need in-flight event features "
                        "and are left for a later plan.",
                        "Scheduled-slot orders are excluded (a different population).",
                        "Cancelled orders are excluded from the label, as in the formulation; how to treat them is still "
                        "an open client decision."],
        "primary_metric": {"name": "pr_auc", "direction": "higher_is_better",
                           "why": "Late orders are the minority class, and the formulation lists PR-AUC with prevalence for ML1."},
        "secondary_metrics": ["roc_auc", "brier", "log_loss", "ece"],
        "business_metrics": [{"name": "recall_at_10pct_budget", "meaning": "Share of late orders caught if the riskiest 10% of orders are flagged"},
                             {"name": "precision_at_10pct_budget", "meaning": "Share of flagged orders that do turn out late"}],
        "assumptions": ["The alert budget B is unknown; 10% of orders is used as a working assumption.",
                        "Daily weather stands in for the morning forecast, so precipitation has slight look-ahead within a day."],
        "data_splitting": split,
        "features": {"names": names, "point_in_time": "Every feature uses only orders, events and rosters known before "
                     "the order was placed; recent performance uses only orders delivered before then."},
        "baseline": {"experiment_id": "EXP_000", "name": "Zone x hour late-rate rule",
                     "approach": "Predict the training-window share of late orders for the order's zone and hour of "
                                 "day (zone share, then the overall share, when fewer than 30 orders).",
                     "why": "The formulation says ML is justified only if it clearly beats a rule. At placement no "
                            "elapsed-time rule applies, so the rule uses zone and hour, which a dispatcher could keep "
                            "in a lookup table.",
                     "training_strategy": "Late shares per zone and hour are computed from the training window only.",
                     "validation_methodology": "Scored on the validation window with the same metrics as every model."},
        "candidate_algorithms": FAMILIES,
        "max_model_families": 3,
        "experiment_budget": {"per_family": BUDGET_PER_FAMILY, "total": BUDGET_PER_FAMILY * 3},
        "decision_rules": RULES,
    }
    with open(os.path.join(out, "01_plan_tmp.json"), "w") as fh:
        json.dump(plan, fh, indent=1)
    os.makedirs(os.path.join(out, "01_plan"), exist_ok=True)
    os.replace(os.path.join(out, "01_plan_tmp.json"), os.path.join(out, "01_plan", "modelling_plan.json"))

    R = Runner(out, d)
    base = R.run("rule_baseline", {"lookup": "zone x hour", "min_orders_per_cell": 30}, "base")
    bval = base["validation"]["metrics"]["pr_auc"]
    R.conclude(base, None, f"Zone and hour of day alone give validation PR-AUC {bval:.4f}, against a prevalence of "
                           f"{base['validation']['metrics']['prevalence']:.4f}.",
               f"Every model family must beat validation PR-AUC {bval:.4f} by {RULES['baseline_margin_required']} to be approved.", None)
    R.write(base)
    print(f"EXP_000 baseline: validation PR-AUC {bval}")

    # Logistic regression: underfit check, interactions, L1 (a misconfigured solver, then fixed).
    hp = {"C": 1.0, "penalty": "l2", "solver": "lbfgs", "max_iter": 2000}
    history, rec, parent, fs, changes = [], None, None, "base", []
    reason = "Start the logistic regression family with default L2 regularisation (C=1.0) on the base features."
    expected = "A calibrated linear benchmark above the rule baseline."
    while True:
        rec = R.run("logistic_regression", hp, fs, parent["experiment_id"] if parent else None, changes, reason, expected)
        rec["_baseline_val"] = bval
        history.append(rec)
        nxt, stop = None, None
        if len(history) >= BUDGET_PER_FAMILY:
            stop = f"the experiment budget of {BUDGET_PER_FAMILY} runs for this family is used up."
        elif rec["status"] == "failed" and "lbfgs" in rec["error"]["message"]:
            new = {**hp, "solver": "liblinear"}
            nxt = (new, fs, change(hp, new), f"{rec['experiment_id']} failed before training: {rec['error']['message'][:160]}",
                   "Re-run the same L1 configuration with the liblinear solver, which supports L1.",
                   "A completed run of the intended L1 model.")
        elif rec["status"] == "failed":
            stop = "the last run failed and this family has no automatic fix."
        elif fs == "base":
            t, v, g = rec["training"]["metrics"], rec["validation"]["metrics"], rec["overfitting"]["train_minus_validation"]
            if g < 0.02:
                nxt = (hp, "interactions", [{"parameter": "feature_set", "from": "base", "to": "interactions"}],
                       f"{rec['experiment_id']}: train and validation ROC-AUC are close ({t['roc_auc']:.4f} vs {v['roc_auc']:.4f}, "
                       f"gap {g:.4f}), so the linear model is more likely underfitting than overfitting.",
                       "Add zone x load and zone x peak-hour interaction features so it can express zone-specific load effects.",
                       "Higher validation PR-AUC from zone-specific load effects, with the ROC-AUC gap staying under the threshold.")
            else:
                new = {**hp, "C": 0.1}
                nxt = (new, fs, change(hp, new), f"{rec['experiment_id']}: ROC-AUC gap {g:.4f} suggests variance.",
                       "Strengthen L2 regularisation (C=0.1).", "A smaller gap at similar validation PR-AUC.")
        elif hp["penalty"] == "l2":
            new = {**hp, "penalty": "l1", "C": 0.5}
            nxt = (new, fs, change(hp, new),
                   f"{rec['experiment_id']}: interaction features moved validation PR-AUC from "
                   f"{history[-2]['validation']['metrics']['pr_auc']:.4f} to {rec['validation']['metrics']['pr_auc']:.4f}, "
                   f"using {len(d['names']['interactions'])} features.",
                   "Try L1 regularisation (C=0.5) to keep only the interaction terms that carry signal.",
                   "Similar or better validation PR-AUC with fewer active features.")
        else:
            stop = "L1 has been tried; the planned logistic regression steps are complete."
        R.conclude(rec, parent, nxt[3] if nxt else None, nxt[4] if nxt else None, stop)
        R.write(rec)
        if not nxt:
            break
        parent = rec
        hp, fs, changes, reason, expected = nxt[0], nxt[1], nxt[2], nxt[3] + " " + nxt[4], nxt[5]
    print("logistic regression:", [(r["experiment_id"], r["status"], r["validation"] and r["validation"]["metrics"]["pr_auc"]) for r in history])

    starts = {"random_forest": ({"n_estimators": 200, "max_depth": None, "min_samples_leaf": 1, "max_features": "sqrt"},
                                "Start the random forest family with fully grown trees (scikit-learn defaults, 200 trees)."),
              "hist_gradient_boosting": ({"learning_rate": 0.1, "max_iter": 300, "max_leaf_nodes": 31,
                                          "early_stopping": False, "l2_regularization": 0.0},
                                         "Start the gradient boosting family with 300 iterations at learning rate 0.1, no early stopping.")}
    for family in ("random_forest", "hist_gradient_boosting"):
        hp, reason = starts[family]
        history, parent, changes, expected, step = [], None, [], "A higher validation PR-AUC than the rule baseline.", {"reduce": 0, "refined": False}
        while True:
            rec = R.run(family, hp, "base", parent["experiment_id"] if parent else None, changes, reason, expected)
            rec["_baseline_val"] = bval
            history.append(rec)
            res = tree_next(family, history, hp, step)
            if res[0] is None:
                R.conclude(rec, parent, None, None, res[1])
                R.write(rec)
                break
            new, changes, diagnosis, action, expected, step = res
            reason = diagnosis + " " + action
            R.conclude(rec, parent, diagnosis, action, None)
            R.write(rec)
            parent, hp = rec, new
        print(f"{family}:", [(r["experiment_id"], r["validation"]["metrics"]["pr_auc"], r["overfitting"]["flagged"]) for r in history])

    np.savez_compressed(os.path.join(out, "03_experiments", "validation_outcomes.npz"),
                        y=d["y"]["validation"], delivery_minutes=d["minutes"]["validation"],
                        day=d["day"]["validation"], month=d["month"]["validation"], zone=d["zone"]["validation"])
    print(f"Done in {time.time() - t_start:.0f}s. Registry: {R.reg_path}")
    print("Next: the decisive agent chooses the model (05_selection/decision/), then run this script with --finalize.")


CATEGORIES = ("inferior", "unstable", "overfitted", "poorly_calibrated", "not_better_than_baseline",
              "computationally_expensive", "failed")


def finalize(args):
    """Act on the decisive agent's decision: refit only the selected run, check it reproduces its recorded validation
    metrics, score the untouched test set once (with the baseline), save the model and write selection.json.
    Nothing is chosen here: every choice and reason comes from 05_selection/decision/."""
    out = os.path.abspath(args.out)
    ddir = os.path.join(out, "05_selection", "decision")
    files = {k: os.path.join(ddir, f"{k}.json") for k in ("decision", "criteria", "evidence")}
    missing = [k for k, p in files.items() if not os.path.exists(p)]
    if missing:
        sys.exit(f"Not found in {ddir}: {', '.join(m + '.json' for m in missing)}. Run the decisive agent first.")
    decision, criteria, evidence = (json.load(open(files[k])) for k in ("decision", "criteria", "evidence"))
    plan = json.load(open(os.path.join(out, "01_plan", "modelling_plan.json")))
    reg_path = os.path.join(out, "03_experiments", "registry.jsonl")
    if evidence.get("inputs", {}).get("registry_sha256") != hashlib.sha256(open(reg_path, "rb").read()).hexdigest():
        sys.exit("The evidence was computed on a different registry. Rerun the decisive agent on these experiments.")
    registry = [json.loads(line) for line in open(reg_path) if line.strip()]
    by_id = {r["experiment_id"]: r for r in registry}
    base = next(r for r in registry if r["role"] == "baseline")
    approved = decision.get("status") == "approved"
    sid = decision.get("selected_experiment_id") if approved else None
    if approved and (sid not in by_id or by_id[sid]["status"] != "completed" or by_id[sid]["role"] != "experiment"):
        sys.exit(f"decision.json selects {sid}, which is not a completed experiment in the registry.")
    for rj in decision.get("rejected") or []:
        if rj.get("category") not in CATEGORIES:
            sys.exit(f"decision.json gives {rj.get('model_family')} the category {rj.get('category')!r}; use one of {', '.join(CATEGORIES)}.")
    sel = evidence["selection_metric"]
    ev = {c["experiment_id"]: c for c in evidence["candidates"]}
    bm = base["validation"]["metrics"]

    def stability(r):
        m = r["validation"]["primary_metric_by_period"]
        return round(max(m.values()) - min(m.values()), 4) if len(m) > 1 else None

    def row(fam, name, b, runs, interp):
        return {"model_family": fam, "model_name": name, "best_experiment_id": b["experiment_id"] if b else None,
                "best_by": sel["registry_key"] or sel["name"],
                "experiments_run": len(runs), "failed_runs": sum(r["status"] == "failed" for r in runs),
                "best_validation": b["validation"]["metrics"] if b else None,
                "train_validation_gap": b["overfitting"]["train_minus_validation"] if b else None,
                "overfitting_flagged": b["overfitting"]["flagged"] if b else None,
                "primary_metric_spread_across_periods": stability(b) if b else None,
                "train_seconds": b["cost"]["train_seconds"] if b else None,
                "predict_ms_per_1k_rows": b["cost"]["predict_ms_per_1k_rows"] if b else None,
                "model_size_bytes": b["cost"]["model_size_bytes"] if b else None,
                "complexity": b["complexity"] if b else None, "interpretability": interp}

    comparison = [row("rule_baseline", base["model_name"], base, [base], "high")]
    for f in FAMILIES:
        fam = f["model_family"]
        best = evidence.get("best_by_family", {}).get(fam)
        comparison.append(row(fam, f["model_name"], by_id.get(best), [r for r in registry if r["model_family"] == fam],
                              f["interpretability"]))
    decisions = [{"model_family": rj["model_family"], "decision": "rejected", "category": rj["category"],
                  "best_experiment_id": rj.get("best_experiment_id"), "strongest_result": rj.get("strongest_result"),
                  "limitation": rj.get("limitation"), "reason": rj.get("reason")} for rj in decision.get("rejected") or []]

    def outcome(eid):
        c = ev[eid]
        if eid == sid:
            return "selected"
        if not c["eligible"]:
            return "not eligible"
        if c.get("indistinguishable_from_best"):
            return "indistinguishable from the best on the selection metric; not chosen"
        return "eligible, but meaningfully below the best on the selection metric"

    process = {
        "decided_by": "decisive-agent", "decision_file": "05_selection/decision/decision.json",
        "criteria": {**{k: criteria.get(k) for k in ("agreed_success_metrics", "selection_metric", "supporting_metrics", "gates",
                                                    "meaningful_difference", "baseline_requirement", "tie_break_order",
                                                    "nfr_constraints")}, "source_file": "05_selection/decision/criteria.json"},
        "selection_metric": sel["registry_key"] or sel["name"],
        "tie_margin": criteria["meaningful_difference"]["threshold"],
        "tie_break": ", then ".join(f"{t['criterion'].replace('_', ' ')} ({t['prefer']})" for t in criteria.get("tie_break_order") or []),
        "baseline": {"experiment_id": base["experiment_id"], "validation_primary": bm["pr_auc"], "brier": bm["brier"],
                     "selection_value": evidence["baseline"]["selection_value"],
                     "selection_ci": evidence["baseline"].get("selection_ci"), "metrics": evidence["baseline"].get("metrics"),
                     "cost": evidence["baseline"].get("cost"), "interpretability": evidence["baseline"].get("interpretability")},
        "candidates": [{"experiment_id": eid, "model_family": c["model_family"], "model_name": c["model_name"],
                        "validation_primary": by_id[eid]["validation"]["metrics"]["pr_auc"],
                        "selection_value": c["selection_value"], "selection_ci": c.get("selection_ci"),
                        "diff_vs_best": c.get("diff_vs_best"), "diff_ci": c.get("diff_ci"),
                        "train_seconds": by_id[eid]["cost"]["train_seconds"],
                        "predict_ms_per_1k_rows": by_id[eid]["cost"]["predict_ms_per_1k_rows"],
                        "model_size_bytes": by_id[eid]["cost"]["model_size_bytes"], "interpretability": c.get("interpretability"),
                        "metrics": c.get("metrics"), "vs_baseline": c.get("vs_baseline"),
                        "checks": c["gates"], "eligible": c["eligible"],
                        "within_tie_margin": c.get("indistinguishable_from_best") if c["eligible"] else None,
                        "outcome": outcome(eid)} for eid, c in ev.items()],
        "steps": decision.get("reasoning_steps") or [],
        "rule_outcome": (evidence.get("rule_outcome") or {}).get("experiment_id"),
        "deviation": decision.get("deviation"),
        "selected_experiment_id": sid,
    }

    final = {"status": "no_model_approved", "reason": decision.get("no_model_reason") or decision.get("selection_statement")}
    if approved:
        d = prepare(args.db)
        chosen = by_id[sid]
        fs, fam = chosen["feature_set"], chosen["model_family"]
        model, pre, _ = fit_model(fam, chosen["hyperparameters"], d["X"][fs]["train"], d["y"]["train"])
        vm = metrics(d["y"]["validation"], model.predict_proba(pre.transform(d["X"][fs]["validation"]))[:, 1])
        if vm != chosen["validation"]["metrics"]:
            sys.exit(f"Refitting {sid} did not reproduce its recorded validation metrics ({vm} vs "
                     f"{chosen['validation']['metrics']}). Rerun the experiments before finalizing.")
        Xte, yte = d["X"][fs]["test"], d["y"]["test"]
        pte = model.predict_proba(pre.transform(Xte))[:, 1]
        tm = metrics(yte, pte)
        btm = metrics(yte, baseline_predict(baseline_fit(d), d, "test"))
        mdir = f"04_models/{sid}"
        os.makedirs(os.path.join(out, mdir), exist_ok=True)
        for name, obj in (("model.pkl", model), ("preprocessing.pkl", pre)):
            with open(os.path.join(out, mdir, name), "wb") as fh:
                pickle.dump(obj, fh)

        def save(rel, obj):
            with open(_mk(os.path.join(out, *rel.split("/"))), "w") as fh:
                json.dump(obj, fh, indent=1)

        save(f"{mdir}/model_config.json", {"experiment_id": sid, "model_family": fam, "hyperparameters": chosen["hyperparameters"],
                                           "feature_set": fs, "features": d["names"][fs], "seed": SEED,
                                           "sklearn_version": sklearn.__version__, "trained_on": d["split"]["train"],
                                           "dataset_version": d["version"],
                                           "input": "raw feature columns in 'features' order; apply preprocessing.pkl, then model.pkl"})
        hist = json.load(open(os.path.join(out, chosen["artifacts"]["curves"])))
        save(f"{mdir}/training_history.json", {"experiment_id": sid, "learning_curve": hist.get("learning_curve"),
                                               "training_metrics": chosen["training"]["metrics"], "validation_metrics": vm})
        save(f"{mdir}/test_curves.json", curves(yte, pte))
        v = vm
        limitations = [
            f"Test PR-AUC is {tm['pr_auc']:.4f} vs validation {v['pr_auc']:.4f}; test prevalence is {tm['prevalence']:.4f} "
            f"vs {v['prevalence']:.4f} in validation.",
            f"Trained only on orders placed before September 2026. The late share was {chosen['training']['metrics']['prevalence']:.4f} "
            f"in training, {v['prevalence']:.4f} in validation and {tm['prevalence']:.4f} in test, so retrain or recalibrate before use.",
            "Scores only at placement; it cannot react to what happens after the order is placed.",
            *(decision.get("risks") or []),
        ]
        name = FAMILY[fam]["model_name"]
        card = "\n".join([
            f"# Model card: {name} {sid}", "",
            f"- **Problem:** {plan['prediction_target']} ({plan['prediction_unit'].lower()}).",
            f"- **Why this model:** {decision.get('selection_statement')}",
            f"- **Decision record:** 05_selection/decision/decision.md (criteria agreed before the results, evidence, analysts' assessments).",
            f"- **Training data:** {d['split']['train']}. Dataset version: {d['version']}.",
            f"- **Hyperparameters:** `{json.dumps(chosen['hyperparameters'])}`, feature set `{fs}` ({len(d['names'][fs])} features).",
            f"- **Validation ({d['split']['validation']}):** PR-AUC {v['pr_auc']}, ROC-AUC {v['roc_auc']}, Brier {v['brier']}, "
            f"recall at 10% alert budget {v['recall_at_10pct_budget']}, precision {v['precision_at_10pct_budget']}.",
            f"- **Test ({d['split']['test']}):** PR-AUC {tm['pr_auc']}, ROC-AUC {tm['roc_auc']}, Brier {tm['brier']}, "
            f"recall at 10% alert budget {tm['recall_at_10pct_budget']}, precision {tm['precision_at_10pct_budget']}. "
            f"Rule baseline on the same test set: PR-AUC {btm['pr_auc']}, recall {btm['recall_at_10pct_budget']}.",
            "- **Intended use:** ranking newly placed on-demand orders by risk of taking 45 minutes or more, for dispatch managers.",
            "- **Not for:** scheduled-slot orders, judging individual drivers, or deciding on refunds.",
            "- **Limitations:**", *[f"  - {x}" for x in limitations],
            "- **Business success:** unverified. A model score doesn't shorten deliveries by itself; this needs the "
            "formulation's shadow-mode pilot with defined dispatcher actions.", ""])
        with open(_mk(os.path.join(out, "05_selection", "model_card.md")), "w") as fh:
            fh.write(card)
        final = {"status": "approved", "experiment_id": sid, "model_family": fam, "model_name": name,
                 "hyperparameters": chosen["hyperparameters"], "feature_set": fs, "validation_metrics": v,
                 "test_metrics": tm, "baseline_test_metrics": btm,
                 "test_evaluated_at": dt.datetime.now().isoformat(timespec="seconds"),
                 "test_curves_path": f"{mdir}/test_curves.json",
                 "selection_reason": decision.get("selection_statement"),
                 "business_implications": (f"At a 10% alert budget on the test period, flagging the riskiest orders would have "
                                           f"caught {tm['recall_at_10pct_budget']:.1%} of late orders with {tm['precision_at_10pct_budget']:.1%} "
                                           f"of flags correct, against {btm['recall_at_10pct_budget']:.1%} and "
                                           f"{btm['precision_at_10pct_budget']:.1%} for the zone x hour rule."),
                 "known_limitations": limitations,
                 "business_success_criteria": {"status": "unverified",
                                               "detail": "BM1 (total delivery time under 45 minutes) can only be checked in "
                                                         "the shadow-mode pilot with dispatcher actions; offline metrics measure ranking quality only."},
                 "artifacts": {"model_weights": f"{mdir}/model.pkl", "preprocessing": f"{mdir}/preprocessing.pkl",
                               "model_config": f"{mdir}/model_config.json", "model_card": "05_selection/model_card.md",
                               "training_history": f"{mdir}/training_history.json",
                               "experiment_logs": ["03_experiments/registry.jsonl", "03_experiments/run_log.txt"]}}
        # The registry is left as it is: the decision's evidence is tied to its sha256. selection.json records the saved files.
        print(f"Finalized {sid}: validation reproduced, test PR-AUC {tm['pr_auc']}, test recall at 10% budget {tm['recall_at_10pct_budget']}")
    else:
        print("No model approved: nothing refitted, the test set stays untouched.")
    if isinstance(process, dict) and decision.get("human_feedback"):
        process["human_feedback"] = decision["human_feedback"]      # what the user said at the decision's checkpoints
    with open(_mk(os.path.join(out, "05_selection", "selection.json")), "w") as fh:
        json.dump({"decided_at": decision.get("decided_at") or dt.datetime.now().isoformat(timespec="seconds"),
                   "decision_rules": plan.get("decision_rules"), "comparison": comparison, "decisions": decisions,
                   "selection_process": process, "final_selection": final}, fh, indent=1)
    print(f"Wrote {os.path.join(out, '05_selection', 'selection.json')}")


def _mk(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


if __name__ == "__main__":
    main()
