#!/usr/bin/env python3
"""Build the EDA report (HTML) and the findings JSON from the agent's content and its computed results.

    python3 build_report.py eda/<name>/report-content.json \\
        --findings eda/<name>/findings.json --out-html eda/<name>.html --out-json eda/<name>.json \\
        [--results eda/<name>/results] [--inputs formulations/<name>.json connections/<name>.json] [--strict]

What it does:
- checks the content: all 16 report sections in order, known block types, complete charts (title,
  axis labels, interpretation, why it matters), discussions with all three scientists and a final decision;
- fills every chart from its `data_ref` in results/, so chart data always comes from computed results;
- replaces inline references `{=key.path|format}` in any text, in both the report and the findings JSON,
  with the value from results/ (formats: int, num0-num3, pct0-pct2, pctv0-pctv1, pp1, pval, date, raw);
- checks the findings JSON has the agreed top-level schema;
- audits every number written as a literal in the text: each must match a computed result, a number in
  the input files, or be a date or small count. Unmatched numbers are listed; with --strict they fail the build;
- writes the HTML from the template (only the data block and <title> change) and the resolved findings JSON,
  plus <content dir>/build-log.json.
Exit code 1 if anything fails, with every problem listed.
"""
import argparse
import bisect
import datetime as dt
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
TEMPLATE = os.path.join(os.path.dirname(HERE), "templates", "report-template.html")
SECTIONS = [
    ("summary", "Executive summary"), ("context", "Business problem and ML context"),
    ("inventory", "Dataset inventory"), ("quality", "Data quality assessment"),
    ("missing", "Missing-value investigation"), ("treatment", "Data treatment discussion"),
    ("univariate", "Univariate EDA"), ("bivariate", "Bivariate and multivariate EDA"),
    ("target", "Target variable analysis"), ("ml-eda", "ML-specific EDA"),
    ("features", "Feature investigation"), ("leakage", "Data leakage investigation"),
    ("segments", "Segment and cohort analysis"), ("findings", "Key findings and recommendations"),
    ("discussion", "Final discussion between the scientists"), ("handoff", "Handoff to the next ML agent"),
]
BLOCKS = {"text", "list", "kpis", "chart", "table", "finding", "findings", "cards", "callout", "scene", "details"}
KINDS = {"line", "bar", "hbar", "hist", "box", "stem", "heatmap", "scatter"}
FINDINGS_KEYS = ["agent_name", "source_inputs", "dataset_inventory", "data_quality", "data_treatment_recommendations",
                 "univariate_findings", "bivariate_findings", "target_analysis", "problem_specific_eda",
                 "feature_investigation", "leakage_investigation", "segment_analysis", "scientific_discussions",
                 "key_findings", "limitations", "recommendations", "downstream_handoff", "human_feedback"]
QUALITY_KEYS = ["missing_values", "duplicates", "invalid_values", "outliers"]
HANDOFF_KEYS = ["next_agent", "recommended_investigations", "data_quality_risks", "feature_candidates_for_investigation",
                "validation_requirements"]
REF = re.compile(r"\{=([a-z0-9][a-z0-9_]*(?:(?:\.[A-Za-z0-9_%-]+|\[[^\]]+\]))*)(?:\|([a-z0-9]+))?\}")

errors, warnings = [], []


def err(msg):
    errors.append(msg)


# ------------------------------------------------------------------------------------------- results
class Results:
    def __init__(self, folder):
        self.folder, self.cache, self.used = folder, {}, set()

    def load(self, key):
        if key not in self.cache:
            path = os.path.join(self.folder, key + ".json")
            if not os.path.exists(path):
                raise KeyError(f"no result '{key}' (expected {os.path.relpath(path)})")
            with open(path) as fh:
                self.cache[key] = json.load(fh)
        self.used.add(key)
        return self.cache[key]

    def get(self, ref):
        """key.a.b[0][group=east].c"""
        m = re.match(r"([a-z0-9][a-z0-9_]*)(.*)$", ref)
        cur = self.load(m.group(1))
        for part in re.findall(r"\.([A-Za-z0-9_%-]+)|\[([^\]]+)\]", m.group(2)):
            name, idx = part
            if name:
                if isinstance(cur, dict) and name in cur:
                    cur = cur[name]
                elif isinstance(cur, list) and name.lstrip("-").isdigit():
                    cur = cur[int(name)]
                else:
                    raise KeyError(f"'{ref}': no field '{name}'")
            elif re.fullmatch(r"-?\d+", idx):
                if not isinstance(cur, list) or not -len(cur) <= int(idx) < len(cur):
                    raise KeyError(f"'{ref}': index {idx} out of range")
                cur = cur[int(idx)]
            else:
                k, _, v = idx.partition("=")
                hit = [x for x in cur if isinstance(x, dict) and str(x.get(k)) == v] if isinstance(cur, list) else []
                if not hit:
                    raise KeyError(f"'{ref}': no item with {k}={v}")
                cur = hit[0]
        return cur

    def numbers(self):
        vals = []

        def walk(o):
            if isinstance(o, bool):
                return
            if isinstance(o, (int, float)):
                if math.isfinite(o):
                    vals.append(float(o))
            elif isinstance(o, dict):
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        for f in sorted(os.listdir(self.folder)) if os.path.isdir(self.folder) else []:
            if f.endswith(".json"):
                try:
                    walk(self.load(f[:-5]))
                except (ValueError, KeyError):
                    pass
        return vals


def fmt(v, f):
    if f == "raw" or v is None or isinstance(v, (str, bool)):
        if f == "date" and isinstance(v, str):
            return v[:10]
        return "n/a" if v is None else str(v)
    if isinstance(v, (list, dict)):
        raise TypeError("a reference in text must point to a single value, not a list or object")
    x = float(v)
    if f == "int":
        return f"{round(x):,}"
    if f in ("num0", "num1", "num2", "num3"):
        return f"{x:,.{int(f[3])}f}"
    if f in ("pct0", "pct1", "pct2"):
        return f"{x * 100:.{int(f[3])}f}%"
    if f in ("pctv0", "pctv1"):
        return f"{x:.{int(f[4])}f}%"
    if f == "pp1":
        return f"{x * 100:+.1f} pp"
    if f == "pval":
        return "< 0.001" if x < 0.001 else f"{x:.3f}"
    if f is None:
        a = abs(x)
        if x == int(x) and a < 1e15:
            return f"{int(x):,}"
        return f"{x:,.0f}" if a >= 100 else f"{x:.1f}" if a >= 10 else f"{x:.2f}" if a >= 1 else f"{x:.3g}"
    raise ValueError(f"unknown format '{f}'")


def subst(s, R, where, made):
    def one(m):
        try:
            out = fmt(R.get(m.group(1)), m.group(2))
            made.append(out)
            return out
        except (KeyError, TypeError, ValueError, IndexError) as e:
            err(f"{where}: {{={m.group(1)}}} - {e}")
            return m.group(0)
    # "+{=x|pp1}" would print "++7.3 pp": the signed formats already carry their sign
    s = re.sub(r"[+±](?=\{=[^}]*\|pp1\})", "", s)
    return REF.sub(one, s)


# ------------------------------------------------------------------------------------------- charts
def num_list(a, where):
    if not isinstance(a, list):
        err(f"{where}: expected a list of numbers")
        return []
    for v in a:
        if v is not None and not isinstance(v, (int, float)):
            err(f"{where}: non-numeric value {v!r}")
            break
    return a


def dig(o, path):
    for p in path.split("."):
        o = o.get(p) if isinstance(o, dict) else None
    return o


def normalise(b, R, where):
    refs = b.get("data_ref")
    if not refs:
        err(f"{where}: chart has no data_ref")
        return None
    kind = b.get("kind")
    items = refs if isinstance(refs, list) else [refs]
    try:
        objs = [(it if isinstance(it, dict) else {"ref": it}) for it in items]
        loaded = [(o, R.get(o["ref"])) for o in objs]
    except KeyError as e:
        err(f"{where}: {e}")
        return None
    o0, d0 = loaded[0]
    if kind == "line":
        x, series = None, []
        for o, d in loaded:
            if isinstance(d, dict) and "x" in d and "series" in d:
                xs, ss = d["x"], d["series"]
            elif isinstance(d, dict) and "x" in d and "values" in d:
                xs, ss = d["x"], [{"name": o.get("name") or b.get("series_name") or (b.get("y") or {}).get("label", "value"), "values": d["values"]}]
                if len(loaded) == 1 and "n" in d:
                    b["_n"] = d["n"]
            else:
                err(f"{where}: line data needs x with series or values")
                return None
            if x is None:
                x = xs
            elif xs != x:
                pos = {v: i for i, v in enumerate(xs)}
                ss = [{**s, "values": [s["values"][pos[v]] if v in pos else None for v in x]} for s in ss]
            for s in ss:
                s = dict(s)
                if o.get("name") and len(ss) == 1:
                    s["name"] = o["name"]
                for k in ("slot", "dash", "thin", "color"):
                    if k in o:
                        s[k] = o[k]
                num_list(s.get("values"), f"{where} series {s.get('name')}")
                series.append(s)
        for sr in series:
            sr.update((b.get("styles") or {}).get(sr.get("name"), {}))
        data = {"x": x, "series": series}
        if b.get("_n"):
            data["n"] = b.pop("_n")
        return data
    if kind in ("bar", "hbar"):
        d = d0
        if isinstance(d, dict) and "categories" in d and "series" in d:
            data = {"categories": d["categories"], "series": d["series"]}
        elif isinstance(d, dict) and "categories" in d and ("counts" in d or "pct" in d):
            key = "pct" if b.get("value") == "pct" else "counts"
            vals = d[key] if key == "counts" else [v / 100.0 for v in d["pct"]]
            data = {"categories": d["categories"], "series": [{"name": b.get("series_name") or ("share" if key == "pct" else "rows"), "values": vals}]}
        elif isinstance(d, list) and d and isinstance(d[0], dict):
            ck = b.get("category_key", "group")
            vks = b.get("value_keys") or [{"key": b.get("value_key", "mean"), "name": b.get("series_name") or (b.get("y") or {}).get("label", "value")}]
            data = {"categories": [str(dig(r, ck)) for r in d], "series": []}
            for vk in vks:
                s = {"name": vk.get("name", vk["key"]), "values": [dig(r, vk["key"]) for r in d]}
                for k in ("lo", "hi", "n"):
                    if vk.get(k):
                        s[k] = [dig(r, vk[k]) for r in d]
                if "slot" in vk:
                    s["slot"] = vk["slot"]
                data["series"].append(s)
        elif isinstance(d, dict) and d and all(isinstance(v, (int, float)) or v is None for v in d.values()):
            data = {"categories": list(d), "series": [{"name": b.get("series_name") or "value", "values": list(d.values())}]}
        else:
            err(f"{where}: bar data needs categories with series or counts, a list of records with category_key/value_keys, or a {{name: number}} map")
            return None
        for s in data["series"]:
            s.update((b.get("styles") or {}).get(s.get("name"), {}))
            num_list(s.get("values"), f"{where} series {s.get('name')}")
            if len(s.get("values") or []) != len(data["categories"]):
                err(f"{where}: series '{s.get('name')}' length differs from categories")
        return data
    if kind == "hist":
        if not (isinstance(d0, dict) and "bins" in d0 and "counts" in d0) or len(d0["bins"]) != len(d0["counts"]) + 1:
            err(f"{where}: hist data needs bins (n+1 edges) and counts (n)")
            return None
        return {k: d0[k] for k in ("bins", "counts", "above", "below", "n") if k in d0}
    if kind == "box":
        g = d0.get("groups") if isinstance(d0, dict) else d0 if isinstance(d0, list) else None
        g = [x for x in (g or []) if isinstance(x, dict) and x.get("n")]
        if not g or not all(all(k in x for k in ("q1", "median", "q3", "whisker_lo", "whisker_hi")) for x in g):
            err(f"{where}: box data needs groups made by edalib.box()")
            return None
        return {"groups": g}
    if kind == "stem":
        if not (isinstance(d0, dict) and "lags" in d0 and "values" in d0):
            err(f"{where}: stem data needs lags and values (edalib.acf/pacf)")
            return None
        return {"lags": d0["lags"], "values": num_list(d0["values"], where), "band": d0.get("band")}
    if kind == "heatmap":
        if not (isinstance(d0, dict) and all(k in d0 for k in ("rows", "cols", "values"))):
            err(f"{where}: heatmap data needs rows, cols and values")
            return None
        out = {k: d0[k] for k in ("rows", "cols", "values", "unit", "scale", "domain") if k in d0}
        return out
    if kind == "scatter":
        if isinstance(d0, dict) and "series" in d0:
            return {"series": d0["series"]}
        if isinstance(d0, dict) and "points" in d0:
            return {"series": [{"name": b.get("series_name") or "", "points": d0["points"]}]}
        if isinstance(d0, dict) and "x" in d0 and "y" in d0:
            return {"series": [{"name": b.get("series_name") or "", "points": [[a, c] for a, c in zip(d0["x"], d0["y"]) if a is not None and c is not None]}]}
        err(f"{where}: scatter data needs points, x and y, or series")
        return None
    err(f"{where}: unknown chart kind '{kind}' (use {', '.join(sorted(KINDS))})")
    return None


def check_chart(b, where):
    for k in ("title", "interpretation", "why_it_matters"):
        if not str(b.get(k, "")).strip():
            err(f"{where}: chart needs '{k}'")
    kind = b.get("kind")
    need = {"line": "xy", "bar": "xy", "hbar": "y", "hist": "xy", "box": "y", "scatter": "xy", "stem": "", "heatmap": ""}.get(kind, "")
    for ax in need:
        if not str((b.get(ax) or {}).get("label", "")).strip():
            err(f"{where}: chart needs {ax}.label (with {ax}.unit where there is one)")


# ------------------------------------------------------------------------------------------- content
def walk_strings(o, fn, path="$"):
    """Apply fn to every string, except data references and identifiers."""
    if isinstance(o, dict):
        return {k: (v if k in ("data_ref", "id", "kind", "type", "format", "scale", "who", "severity", "tone", "style", "ref", "key", "category_key", "value_key", "value_keys", "color", "styles")
                    else walk_strings(v, fn, f"{path}.{k}")) for k, v in o.items()}
    if isinstance(o, list):
        return [walk_strings(v, fn, f"{path}[{i}]") for i, v in enumerate(o)]
    if isinstance(o, str):
        return fn(o, path)
    return o


def build_blocks(blocks, R, where):
    out = []
    for i, b in enumerate(blocks or []):
        w = f"{where}.blocks[{i}]"
        t = b.get("type")
        if t not in BLOCKS:
            err(f"{w}: unknown block type '{t}' (use {', '.join(sorted(BLOCKS))})")
            continue
        b = dict(b)
        if t == "chart":
            check_chart(b, w)
            data = normalise(b, R, w)
            if data is not None:
                b["data"] = data
        elif t == "table" and b.get("data_ref"):
            try:
                recs = R.get(b["data_ref"])
                fields = b.get("fields") or []
                if not isinstance(recs, list) or not fields:
                    raise KeyError("a table data_ref must point to a list of records and give fields")
                b["columns"] = [{"label": f.get("label", f["key"]), "num": f.get("num", False), "format": f.get("format")} for f in fields]
                b["rows"] = [[(fmt(dig(r, f["key"]), f.get("format")) if f.get("format") else dig(r, f["key"])) for f in fields] for r in recs]
            except KeyError as e:
                err(f"{w}: {e}")
        elif t == "scene":
            who = {str(x.get("who", "")).upper() for x in b.get("turns") or []}
            if not {"A", "B", "C"} <= who:
                err(f"{w}: a discussion needs all three scientists (A, B and C); it has {sorted(who)}")
            if not str(b.get("decision", "")).strip():
                err(f"{w}: a discussion ends with a final decision ('decision')")
        elif t == "details":
            b["blocks"] = build_blocks(b.get("blocks"), R, w)
        out.append(b)
    return out


# ------------------------------------------------------------------------------------------- number audit
NUM = re.compile(r"(?<![\w.$/#-])(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)(\s?%|\s?pp)?(?![\w.]*\d)")
SKIP = [re.compile(p) for p in (r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?", r"\d{4}-\d{2}\b", r"\b\d{1,2}:\d{2}(?::\d{2})?\b",
                                r"\b(?:19|20)\d{2}\b", r"\b[A-Z][A-Za-z]*\d+\b", r"\b\d+(?:st|nd|rd|th)\b", r"`[^`]*`", r"\{=[^}]*\}")]


def literals(s):
    for rx in SKIP:
        s = rx.sub(" ", s)
    for m in NUM.finditer(s):
        yield m.group(1), (m.group(2) or "").strip()


def text_numbers(path):
    out = []
    try:
        with open(path) as fh:
            def walk(o):
                if isinstance(o, str):
                    out.extend(float(a.replace(",", "")) for a, _ in literals(o))
                elif isinstance(o, (int, float)) and not isinstance(o, bool):
                    out.append(float(o))
                elif isinstance(o, dict):
                    for v in o.values():
                        walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)
            walk(json.load(fh))
    except (OSError, ValueError):
        pass
    return out


class Auditor:
    def __init__(self, result_numbers, input_numbers):
        self.r = sorted(result_numbers)
        self.inp = set(round(v, 6) for v in input_numbers)
        self.unverified, self.checked = [], 0

    def near(self, x, tol):
        i = bisect.bisect_left(self.r, x - tol)
        return i < len(self.r) and self.r[i] <= x + tol

    def ok(self, raw, unit):
        x = float(raw.replace(",", ""))
        dec = len(raw.split(".")[1]) if "." in raw else 0
        tol = 0.5 * 10 ** -dec + 1e-9
        if abs(x) <= 12 and dec == 0 and not unit:
            return True                     # small counts and ordinals ("three tables", "lag 7")
        if round(x, 6) in self.inp or round(-x, 6) in self.inp:
            return True                     # thresholds and facts from the formulation or connection map
        cands = [x, -x]
        if unit in ("%", "pp"):
            cands += [x / 100, -x / 100]
        for c in cands:
            t = tol / 100 if c is not x and c is not -x else tol
            if self.near(c, max(t, abs(c) * 1e-6)):
                return True
        if dec == 0 and abs(x) >= 1000 and self.near(x, max(0.5, abs(x) * 0.0005)):
            return True
        return False

    def scan(self, s, where):
        for raw, unit in literals(s):
            self.checked += 1
            if not self.ok(raw, unit):
                self.unverified.append({"where": where, "number": raw + unit, "text": s[:160]})


# ------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("content")
    ap.add_argument("--findings", help="findings JSON written by the agent (may contain {=ref} references)")
    ap.add_argument("--out-html", required=True)
    ap.add_argument("--out-json", help="where to write the resolved findings JSON")
    ap.add_argument("--results", help="results folder (default: <content dir>/results)")
    ap.add_argument("--template", default=TEMPLATE)
    ap.add_argument("--inputs", nargs="*", default=[], help="formulation and connection map, for the number audit")
    ap.add_argument("--strict", action="store_true", help="fail on numbers that match no result or input")
    a = ap.parse_args()

    with open(a.content) as fh:
        C = json.load(fh)
    R = Results(a.results or os.path.join(os.path.dirname(os.path.abspath(a.content)), "results"))
    if not os.path.isdir(R.folder):
        err(f"results folder not found: {R.folder}")

    # sections
    secs = C.get("sections") or []
    ids = [s.get("id") for s in secs]
    want = [i for i, _ in SECTIONS]
    if ids != want:
        missing = [i for i in want if i not in ids]
        extra = [i for i in ids if i not in want]
        err(f"sections must be exactly, in order: {', '.join(want)}" + (f"; missing {missing}" if missing else "") + (f"; unexpected {extra}" if extra else "")
            + ("" if missing or extra else "; the order differs"))
    for s in secs:
        if not s.get("title"):
            s["title"] = dict(SECTIONS).get(s.get("id"), s.get("id"))
        if not s.get("blocks"):
            err(f"section '{s.get('id')}' has no blocks")
        s["blocks"] = build_blocks(s.get("blocks"), R, f"section '{s.get('id')}'")
    if not C.get("meta", {}).get("title"):
        err("meta.title is required")

    # references in text
    made = []
    C = walk_strings(C, lambda s, w: subst(s, R, w, made))
    F = None
    if a.findings:
        with open(a.findings) as fh:
            F = json.load(fh)
        F = walk_strings(F, lambda s, w: subst(s, R, "findings " + w, made))
        miss = [k for k in FINDINGS_KEYS if k not in F]
        if miss:
            err(f"findings JSON is missing top-level keys: {miss}")
        if F.get("agent_name") != "Principal Data Scientist EDA Investigation Agent":
            err("findings agent_name must be 'Principal Data Scientist EDA Investigation Agent'")
        dq = F.get("data_quality") or {}
        if [k for k in QUALITY_KEYS if k not in dq]:
            err(f"findings data_quality needs {QUALITY_KEYS}")
        ho = F.get("downstream_handoff") or {}
        if [k for k in HANDOFF_KEYS if k not in ho] or ho.get("next_agent") != "ML Solution Agent":
            err(f"findings downstream_handoff needs {HANDOFF_KEYS} with next_agent 'ML Solution Agent'")
        hf = F.get("human_feedback")
        if not isinstance(hf, dict) or any((hf.get(cp) or {}).get("status") != "completed" for cp in ("checkpoint_1", "checkpoint_2")):
            err("findings human_feedback must record both checkpoints as completed: finalize only after the user has answered checkpoint 2")
        for k in FINDINGS_KEYS:
            if k not in ("agent_name", "source_inputs", "data_quality", "downstream_handoff", "human_feedback") and k in F and not isinstance(F[k], list):
                err(f"findings '{k}' must be a list")

    # number audit (text only: chart data comes from results by construction)
    inputs = []
    for p in a.inputs:
        inputs += text_numbers(p)
    aud = Auditor(R.numbers() if os.path.isdir(R.folder) else [], inputs + [float(n.replace(",", "")) for v in made for n in re.findall(r"[+-]?\d[\d,]*(?:\.\d+)?", v)])

    def audit_text(o, where):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("data", "data_ref", "id", "kind", "type", "markers", "hlines", "x", "y", "fields", "domain", "columns"):
                    if k in ("x", "y") and isinstance(v, dict):
                        audit_text({kk: vv for kk, vv in v.items() if kk == "label"}, f"{where}.{k}")
                    if k == "markers" and isinstance(v, list):
                        for j, mk in enumerate(v):
                            audit_text({"label": (mk or {}).get("label", "")}, f"{where}.markers[{j}]")
                    continue
                audit_text(v, f"{where}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                audit_text(v, f"{where}[{i}]")
        elif isinstance(o, str):
            aud.scan(o, where)
    audit_text(C, "report")
    if F is not None:
        audit_text(F, "findings")
    for u in aud.unverified:
        warnings.append(f"unverified number {u['number']} at {u['where']}: \"{u['text']}\"")
    if a.strict and aud.unverified:
        err(f"{len(aud.unverified)} numbers match no computed result or input (see warnings). Use {{=key.path|format}} references, or compute and save the number first.")

    # counts
    nch = sum(1 for s in secs for b in s["blocks"] if b.get("type") == "chart") + \
        sum(1 for s in secs for b in s["blocks"] if b.get("type") == "details" for x in b.get("blocks") or [] if x.get("type") == "chart")
    nsc = sum(1 for s in secs for b in s["blocks"] if b.get("type") == "scene")
    log = {"built_at": dt.datetime.now().isoformat(timespec="seconds"), "sections": len(secs), "charts": nch, "discussions": nsc,
           "results_used": sorted(R.used), "references_resolved": len(made), "numbers_checked": aud.checked,
           "unverified_numbers": aud.unverified, "errors": errors, "warnings": warnings}
    log_path = os.path.join(os.path.dirname(os.path.abspath(a.content)), "build-log.json")
    if not errors:
        with open(a.template) as fh:
            tpl = fh.read()
        s0, s1 = tpl.find("<!-- REPORT-DATA:START -->"), tpl.find("<!-- REPORT-DATA:END -->")
        if s0 < 0 or s1 < 0:
            err("template has no REPORT-DATA markers")
        else:
            blob = json.dumps(C, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\u0021--")
            html = tpl[:s0] + '<!-- REPORT-DATA:START -->\n<script type="application/json" id="report-data">\n' + blob + "\n</script>\n" + tpl[s1:]
            title = C["meta"]["title"]
            html = re.sub(r"<title>.*?</title>", "<title>" + title.replace("&", "&amp;").replace("<", "&lt;") + "</title>", html, count=1)
            os.makedirs(os.path.dirname(os.path.abspath(a.out_html)), exist_ok=True)
            with open(a.out_html, "w") as fh:
                fh.write(html)
            if F is not None and a.out_json:
                with open(a.out_json, "w") as fh:
                    json.dump(F, fh, indent=2, ensure_ascii=False)
    log["errors"] = errors
    with open(log_path, "w") as fh:
        json.dump(log, fh, indent=1)

    print(f"sections {len(secs)}/16 · charts {nch} · discussions {nsc} · references resolved {len(made)} · "
          f"results used {len(R.used)} · numbers checked {aud.checked}, unverified {len(aud.unverified)}")
    for w in warnings[:40]:
        print("WARN ", w)
    if len(warnings) > 40:
        print(f"WARN  ... {len(warnings) - 40} more in {log_path}")
    for e in errors:
        print("ERROR", e)
    if errors:
        print("Build failed: nothing written. Fix the errors above and run again.")
        return 1
    print(f"Wrote {a.out_html}" + (f" and {a.out_json}" if F is not None and a.out_json else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
