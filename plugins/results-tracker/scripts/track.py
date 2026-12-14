#!/usr/bin/env python3
"""Results tracker: keep every version of every stage's result in results/, the results repository.

    python3 track.py [--root DIR] [--rebuild] [--quiet]
    python3 track.py --hook          # how the plugin's Stop and SubagentStop hooks run it

It scans the stage folders of a project folder (briefs/, formulations/, explanations/,
connections/, eda/) for dated results, <folder>/<YYYY-MM-DD>-<name>.<ext>, and groups them by
problem: <name> without its date and without the -2, -3 suffix agents add when a file exists.

For each file whose content it has not recorded yet, it copies the file, read-only, to
results/<problem>/versions/<result>/v<N>/ and records that version in results/<problem>/manifest.json:
its hash, when it was written and recorded, what changed since the last version, and what it was
built from. Then it regenerates results/<problem>/README.md (the current results and a summary for
modelling, copied from them), results/<problem>/CHANGELOG.md and results/README.md.

It reads only the stage folders and writes only under results/. It never deletes a recorded copy.
Standard library only. In hook mode it never disturbs the session: it prints nothing, always exits
0 and appends any error to results/.tracker.log. RESULTS_TRACKER=off switches it off; the agent
tests set it, because they check that nothing appears outside each agent's own output folder.
"""
import argparse
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import traceback

try:
    import fcntl
except ImportError:  # Windows: run without a lock
    fcntl = None

SCHEMA = "1.0"
RESULTS = "results"

# Stage order matters: upstream results are recorded first, so lineage can point at them.
ARTIFACTS = [
    {"key": "brief", "stage": 1, "label": "Brief", "folder": "briefs", "ext": ".json",
     "produced_by": "problem-screening-agent:problem-screener", "upstream": []},
    {"key": "formulation", "stage": 2, "label": "Formulation", "folder": "formulations", "ext": ".json",
     "produced_by": "problem-formulation-agent:formulation-debate", "upstream": ["brief"]},
    {"key": "formulation-debate", "stage": 2, "label": "Formulation debate", "folder": "formulations",
     "ext": ".debate.md", "produced_by": "problem-formulation-agent:formulation-debate", "upstream": ["brief"]},
    {"key": "explanation", "stage": 3, "label": "Explainer report", "folder": "explanations", "ext": ".html",
     "produced_by": "formulation-explainer-agent:formulation-explainer", "upstream": ["formulation"]},
    {"key": "connection-map", "stage": 4, "label": "Connection map", "folder": "connections", "ext": ".json",
     "produced_by": "data-connector-agent:data-connector", "upstream": ["formulation"]},
    {"key": "eda-findings", "stage": 5, "label": "EDA findings", "folder": "eda", "ext": ".json",
     "produced_by": "eda-investigation-agent:eda-investigator", "upstream": ["formulation", "connection-map"]},
    {"key": "eda-report", "stage": 5, "label": "EDA report", "folder": "eda", "ext": ".html",
     "produced_by": "eda-investigation-agent:eda-investigator", "upstream": ["formulation", "connection-map"]},
]
SPEC = {a["key"]: a for a in ARTIFACTS}
ORDER = {a["key"]: i for i, a in enumerate(ARTIFACTS)}
FOLDERS = sorted({a["folder"] for a in ARTIFACTS})
# The index shows one column per stage, using that stage's main result.
INDEX_COLUMNS = ["brief", "formulation", "explanation", "connection-map", "eda-findings"]
NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-([A-Za-z0-9][\w.-]*?)(?:-(\d{1,2}))?$")
INFERRED = "inferred: newest version written before this file"


# ---------------------------------------------------------------- small helpers

def now():
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def iso_of_mtime(st):
    return dt.datetime.fromtimestamp(st.st_mtime).astimezone().replace(microsecond=0).isoformat()


def when(ts):
    """'2026-12-11T17:02:11+05:30' -> '2026-12-11 17:02'."""
    return ts[:16].replace("T", " ") if ts else ""


def parse_ts(ts):
    try:
        return dt.datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_if_changed(path, text):
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    return True


def txt(x):
    """Any JSON value as one line of plain text."""
    if x is None:
        return ""
    if isinstance(x, list):
        return "; ".join(t for t in (txt(i) for i in x) if t)
    if isinstance(x, dict):
        return "; ".join(f"{k}: {txt(v)}" for k, v in x.items() if txt(v))
    return " ".join(str(x).split())


def cell(x):
    return txt(x).replace("|", "\\|")


def lst(x):
    return x if isinstance(x, list) else []


def dct(x):
    return x if isinstance(x, dict) else {}


def some(names, limit=6):
    names = list(names)
    head = ", ".join(names[:limit])
    return head + (f" and {len(names) - limit} more" if len(names) > limit else "")


def sentences(*parts):
    """Join text parts as sentences: 'a. b'."""
    out = ""
    for t in (txt(p) for p in parts):
        if t:
            out = t if not out else out + ("" if out.endswith((".", "!", "?", ":")) else ".") + " " + t
    return out


def human(key):
    return key.replace("_", " ").replace("-", " ").strip().capitalize()


class Lock:
    """One tracker at a time per results folder (a turn's Stop and a subagent's can overlap)."""

    def __init__(self, folder):
        self.path = os.path.join(folder, ".lock")
        self.f = None

    def __enter__(self):
        self.f = open(self.path, "a")
        if fcntl:
            fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if fcntl:
            fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


# ---------------------------------------------------------------- finding results

def classify(folder, fname):
    """(spec, date, problem, suffix) for a dated result file, else None."""
    for a in ARTIFACTS:
        if a["folder"] != folder or not fname.endswith(a["ext"]):
            continue
        stem = fname[: -len(a["ext"])]
        if a["ext"] == ".json" and stem.endswith(".debate"):
            continue
        m = NAME.match(stem)
        if not m:
            return None
        try:
            dt.date.fromisoformat(m.group(1))
        except ValueError:
            return None
        return a, m.group(1), m.group(2), int(m.group(3) or 1)
    return None


def classify_rel(rel):
    parts = rel.split("/")
    return classify(parts[0], parts[1]) if len(parts) == 2 else None


def norm_rel(path, root):
    if os.path.isabs(path):
        path = os.path.relpath(path, root)
    path = os.path.normpath(path).replace(os.sep, "/")
    return path[2:] if path.startswith("./") else path


def find_results(root):
    found = {}
    for folder in FOLDERS:
        d = os.path.join(root, folder)
        if not os.path.isdir(d):
            continue
        for e in os.scandir(d):
            if e.name.startswith(".") or not e.is_file(follow_symlinks=False):
                continue
            c = classify(folder, e.name)
            if c:
                found.setdefault(c[2], []).append((c, f"{folder}/{e.name}", e.path))
    return found


# ---------------------------------------------------------------- recording one version

def snapshot(src, dst):
    """Copy src to dst, read-only, and return the copy's hash (what was actually recorded)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):  # left over from an interrupted run: replace it
        os.chmod(dst, stat.S_IRUSR | stat.S_IWUSR)
    shutil.copy2(src, dst)
    os.chmod(dst, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return sha256(dst)


def diff_detail(old_path, new_path):
    if new_path.endswith(".json"):
        a, b = load_json(old_path), load_json(new_path)
        if b is None:
            return "not valid JSON"
        if isinstance(a, dict) and isinstance(b, dict):
            bits = []
            changed = [k for k in b if k in a and a[k] != b[k]]
            added = [k for k in b if k not in a]
            removed = [k for k in a if k not in b]
            if changed:
                bits.append("changed " + some(changed))
            if added:
                bits.append("added " + some(added))
            if removed:
                bits.append("removed " + some(removed))
            return "; ".join(bits) or "formatting only"
    try:
        with open(old_path, encoding="utf-8", errors="replace") as f:
            old = f.read().splitlines()
        with open(new_path, encoding="utf-8", errors="replace") as f:
            new = f.read().splitlines()
    except OSError:
        return ""
    plus = minus = 0
    for line in difflib.unified_diff(old, new, lineterm="", n=0):
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            plus += 1
        elif line.startswith("-"):
            minus += 1
    return f"+{plus} -{minus} lines"


def describe(pdir, art, rel, new_copy, sha):
    versions = art["versions"]
    if not versions:
        return "first version"
    same = [v for v in versions if v["file"] == rel]
    base = same[-1] if same else versions[-1]
    head = "content changed" if same else f"new file (the previous version, v{base['version']}, was {base['file']})"
    parts = [head]
    detail = diff_detail(os.path.join(pdir, base["snapshot"]), new_copy)
    if detail:
        parts.append(detail)
    dup = [v["version"] for v in versions if v["sha256"] == sha]
    if dup:
        parts.append(f"same content as v{dup[-1]}")
    return "; ".join(parts)


def find_version(m, key, file, written_at):
    """The version of `key` (of `file`, if given) that was newest when a downstream file was written."""
    versions = [v for v in dct(m["artifacts"].get(key)).get("versions", []) if file is None or v["file"] == file]
    if not versions:
        return None
    t = parse_ts(written_at)
    earlier = [v for v in versions if t and parse_ts(v["written_at"]) and parse_ts(v["written_at"]) <= t]
    return (earlier or versions)[-1]


def lineage(m, spec, data, written_at, root):
    out, used = [], set()
    meta = dct(dct(data).get("agent_metadata"))
    if isinstance(meta.get("input_file"), str) and meta["input_file"].strip():
        rel = norm_rel(meta["input_file"].strip(), root)
        c = classify_rel(rel)
        key = c[0]["key"] if c else None
        v = find_version(m, key, rel, written_at) if key else None
        out.append({"artifact": key, "version": v["version"] if v else None, "file": rel,
                    "basis": "recorded in the file" if v else "recorded in the file; not in results"})
        used.add(key)
    for up in spec["upstream"]:
        if up in used:
            continue
        v = find_version(m, up, None, written_at)
        if v:
            out.append({"artifact": up, "version": v["version"], "file": v["file"], "basis": INFERRED})
    return out


def status_of(spec, data):
    if spec["ext"] != ".json":
        return None
    if data is None:
        return "not valid JSON"
    d = dct(data)
    if spec["key"] in ("brief", "connection-map"):
        if isinstance(d.get("status"), str) and d["status"].strip():
            return d["status"].strip()
        if dct(d.get("approval")).get("approved") is True:
            return "approved"
    return None


# ---------------------------------------------------------------- one problem

def new_manifest(problem):
    return {"schema_version": SCHEMA, "problem": problem,
            "about": "Every recorded version of every result for this problem, with its lineage. "
                     "Written by the results tracker (plugins/results-tracker); don't edit it by hand.",
            "current": {}, "artifacts": {}, "history": [], "files": {}}


def refresh_current(m):
    m["artifacts"] = dict(sorted(m["artifacts"].items(), key=lambda kv: ORDER.get(kv[0], len(ORDER))))
    cur = {}
    for key, art in m["artifacts"].items():
        if not art["versions"]:
            continue
        v = art["versions"][-1]
        f = m["files"].get(v["file"], {})
        c = {"version": v["version"], "file": v["file"], "snapshot": v["snapshot"], "sha256": v["sha256"],
             "recorded_at": v["recorded_at"],
             "in_working_folder": bool(f.get("present")) and f.get("sha256") == v["sha256"]}
        if v.get("status"):
            c["status"] = v["status"]
        cur[key] = c
    m["current"] = cur


def track_problem(root, res, problem, files, recorded_by, rebuild):
    pdir = os.path.join(res, problem)
    mpath = os.path.join(pdir, "manifest.json")
    if os.path.exists(mpath):
        m = load_json(mpath)
        if not isinstance(m, dict) or not isinstance(m.get("artifacts"), dict):
            raise RuntimeError(f"{mpath} is not a readable manifest; fix or move it so no history is lost")
        for k, v in new_manifest(problem).items():
            m.setdefault(k, v)
    else:
        m = new_manifest(problem)

    stamp, events, dirty, seen = now(), [], False, set()
    files = sorted(files, key=lambda f: (ORDER[f[0][0]["key"]], f[0][1], f[0][3], os.stat(f[2]).st_mtime_ns))
    for (spec, _date, _name, _n), rel, path in files:
        seen.add(rel)
        st = os.stat(path)
        cache = m["files"].get(rel)
        if cache and cache.get("size") == st.st_size and cache.get("mtime_ns") == st.st_mtime_ns:
            if not cache.get("present", True):
                cache["present"], dirty = True, True
                m["history"].append({"at": stamp, "event": "back", "artifact": cache["artifact"],
                                     "file": rel, "detail": "back in the working folder, unchanged"})
                events.append((problem, cache["artifact"], None, rel, "back in the working folder, unchanged"))
            continue
        if cache and cache.get("sha256") == sha256(path):  # touched, not changed
            cache.update(size=st.st_size, mtime_ns=st.st_mtime_ns, present=True)
            dirty = True
            continue

        key = spec["key"]
        art = m["artifacts"].setdefault(key, {"stage": spec["stage"], "label": spec["label"],
                                              "produced_by": spec["produced_by"], "versions": []})
        n = len(art["versions"]) + 1
        snap_rel = f"versions/{key}/v{n}/{os.path.basename(rel)}"
        snap_abs = os.path.join(pdir, snap_rel)
        sha = snapshot(path, snap_abs)
        data = load_json(snap_abs) if spec["ext"] == ".json" else None
        written = iso_of_mtime(st)
        version = {"version": n, "file": rel, "snapshot": snap_rel, "sha256": sha, "bytes": st.st_size,
                   "written_at": written, "recorded_at": stamp, "recorded_by": recorded_by,
                   "change": describe(pdir, art, rel, snap_abs, sha),
                   "built_from": lineage(m, spec, data, written, root)}
        status = status_of(spec, data)
        if status:
            version["status"] = status
        art["versions"].append(version)
        m["files"][rel] = {"artifact": key, "sha256": sha, "size": st.st_size, "mtime_ns": st.st_mtime_ns,
                           "present": True}
        m["history"].append({"at": stamp, "event": "recorded", "artifact": key, "version": n, "file": rel,
                             "detail": version["change"]})
        events.append((problem, key, n, rel, version["change"]))

    for rel, cache in m["files"].items():
        if rel not in seen and cache.get("present", True):
            cache["present"] = False
            detail = "removed from the working folder; its recorded versions are kept"
            m["history"].append({"at": stamp, "event": "removed", "artifact": cache["artifact"], "file": rel,
                                 "detail": detail})
            events.append((problem, cache["artifact"], None, rel, detail))

    if events or dirty or rebuild or not os.path.exists(os.path.join(pdir, "README.md")):
        refresh_current(m)
        os.makedirs(pdir, exist_ok=True)
        write_if_changed(mpath, json.dumps(m, indent=2, ensure_ascii=False) + "\n")
        write_if_changed(os.path.join(pdir, "README.md"), problem_readme(pdir, m))
        write_if_changed(os.path.join(pdir, "CHANGELOG.md"), changelog(m))
    return events


# ---------------------------------------------------------------- generated pages

def label(key):
    return SPEC[key]["label"] if key in SPEC else (key or "unknown")


def built_from_text(v):
    bits = []
    for b in v.get("built_from", []):
        name = f"{label(b.get('artifact'))} v{b['version']}" if b.get("version") else f"`{b.get('file')}` (not recorded)"
        bits.append(name + (" (inferred)" if b.get("basis") == INFERRED else ""))
    return ", ".join(bits)


def problem_readme(pdir, m):
    p = m["problem"]
    L = [f"# {p}", "",
         "Every result saved for this problem, recorded by the results tracker each time a stage saved one. "
         "This page is generated from [manifest.json](manifest.json); don't edit it by hand. "
         "Every update is listed in [CHANGELOG.md](CHANGELOG.md).", "",
         "## Current results", "",
         "| Stage | Result | Version | Recorded copy | Recorded | Status | Built from |",
         "|--:|---|---|---|---|---|---|"]
    for a in ARTIFACTS:
        art = m["artifacts"].get(a["key"])
        if not art or not art["versions"]:
            L.append(f"| {a['stage']} | {a['label']} | not recorded yet | | | | |")
            continue
        v, c = art["versions"][-1], m["current"][a["key"]]
        gone = "" if c["in_working_folder"] else " (not in the working folder any more)"
        L.append(f"| {a['stage']} | {a['label']} | v{v['version']} of {len(art['versions'])} | "
                 f"[`{cell(v['file'])}`]({v['snapshot']}){gone} | {when(v['recorded_at'])} | "
                 f"{cell(v.get('status', ''))} | {cell(built_from_text(v))} |")
    L += ["",
          "Each link opens the recorded copy under `versions/`, which never changes. \"Inferred\" means the "
          "file doesn't name its input, so the tracker took the newest version written before it.", ""]
    L += summary(pdir, m)
    return "\n".join(L).rstrip() + "\n"


def summary(pdir, m):
    cur = m["current"]

    def load(key):
        c = cur.get(key)
        return (load_json(os.path.join(pdir, c["snapshot"])), c) if c else (None, None)

    L = ["## Summary for modelling", "",
         "Copied word for word from the current versions above; nothing here is added or interpreted. "
         "Each heading names the version it comes from. Use the recorded copies for the full detail.", ""]
    n0 = len(L)

    b, c = load("brief")
    if isinstance(b, dict):
        L += [f"### Problem (brief v{c['version']}{', ' + c['status'] if c.get('status') else ''})", ""]
        if txt(b.get("problem_statement")):
            L += [txt(b["problem_statement"]), ""]
        if txt(b.get("business_outcome")):
            L += [f"**Business outcome:** {txt(b['business_outcome'])}", ""]
        if lst(b.get("success_measures")):
            L += ["**Success measures:**", ""] + [f"- {txt(s)}" for s in b["success_measures"]] + [""]

    f, c = load("formulation")
    if isinstance(f, dict):
        mls = [dct(x) for x in lst(f.get("ml_problem_formulations"))]
        if mls:
            L += [f"### ML problems (formulation v{c['version']})", ""]
            for x in mls:
                L.append(f"- **{cell(x.get('ml_problem_id')) or '?'}**: {txt(x.get('problem_type'))}")
                for k, lab in (("prediction_target", "Target"), ("prediction_unit", "Unit"),
                               ("prediction_horizon", "Horizon"), ("positive_label_definition", "Positive label")):
                    if txt(x.get(k)):
                        L.append(f"  - {lab}: {txt(x.get(k))}")
            L.append("")
        bms = [dct(x) for x in lst(f.get("business_success_metrics"))]
        if bms:
            L += [f"### Business metrics (formulation v{c['version']})", ""]
            L += [f"- **{cell(x.get('metric_id'))}** {txt(x.get('metric_name'))}"
                  + (f" ({txt(x.get('metric_type'))})" if txt(x.get("metric_type")) else "") for x in bms] + [""]

    k, c = load("connection-map")
    if isinstance(k, dict):
        srcs = [dct(s) for s in lst(k.get("sources"))]
        L += [f"### Data sources (connection map v{c['version']}{', ' + c['status'] if c.get('status') else ''})", ""]
        if srcs:
            L += ["| Source | Name | Technology | Status | Read-only | Objects |", "|---|---|---|---|---|--:|"]
            L += [f"| {cell(s.get('source_id'))} | {cell(s.get('name'))} | {cell(s.get('technology'))} | "
                  f"{cell(s.get('status'))} | {cell(s.get('read_only'))} | {len(lst(s.get('objects')))} |" for s in srcs]
        L.append("")

    e, c = load("eda-findings")
    if isinstance(e, dict):
        tag = f"EDA findings v{c['version']}"
        dq = dct(e.get("data_quality"))
        if dq:
            L += [f"### Data quality ({tag})", ""]
            for cat, items in dq.items():
                items = [dct(i) for i in lst(items)]
                L += [f"**{human(cat)}** ({len(items)})", ""]
                for i in items:
                    where = f"`{txt(i.get('dataset'))}`" if txt(i.get("dataset")) else ""
                    cols = i.get("columns") or i.get("column")
                    cols = ", ".join(txt(x) for x in cols) if isinstance(cols, list) else txt(cols)
                    head = (where + (f" ({cols})" if cols else "")).strip()
                    body = txt(i.get("observation") or i.get("issue"))
                    share = txt(i.get("share"))
                    if share and share not in body:
                        body += f" ({share})"
                    L.append(f"- {head + ': ' if head else ''}{sentences(body, i.get('interpretation'))}")
                L.append("")
        tr = [dct(i) for i in lst(e.get("data_treatment_recommendations"))]
        if tr:
            L += [f"### Recommended data treatments, not applied ({tag})", ""]
            L += [f"- **{txt(i.get('issue'))}**" + (f" (`{txt(i.get('dataset'))}`)" if txt(i.get("dataset")) else "")
                  + f": {txt(i.get('recommended'))}" for i in tr] + [""]
        kf = [dct(i) for i in lst(e.get("key_findings"))]
        if kf:
            L += [f"### Key findings ({tag})", ""]
            for i in kf:
                meta = ", ".join(f"{lab} {txt(i.get(f))}" for f, lab in (("impact", "impact"), ("confidence", "confidence"))
                                 if txt(i.get(f)))
                L.append(f"- **{txt(i.get('id'))}**" + (f" ({meta})" if meta else "") + f": {txt(i.get('finding'))}")
            L.append("")
        lk = [dct(i) for i in lst(e.get("leakage_investigation"))
              if dct(i).get("risk") in ("leakage", "risky") or dct(i).get("available_at_prediction_time") is False]
        if lk:
            L += [f"### Leakage risks: check before using as features ({tag})", ""]
            L += [f"- `{txt(i.get('variable'))}` ({txt(i.get('risk'))}): {sentences(i.get('reason'), i.get('recommendation'))}"
                  for i in lk] + [""]
        lim = [dct(i) for i in lst(e.get("limitations"))]
        if lim:
            L += [f"### Limitations ({tag})", ""]
            L += [f"- {txt(i.get('limitation'))}" + (f": {txt(i.get('effect'))}" if txt(i.get("effect")) else "")
                  for i in lim] + [""]
        rc = [dct(i) for i in lst(e.get("recommendations"))]
        if rc:
            L += [f"### Recommendations ({tag})", ""]
            for i in rc:
                meta = ", ".join(t for t in (txt(i.get("type")), txt(i.get("priority"))) if t)
                L.append(f"- **{txt(i.get('id'))}**" + (f" ({meta})" if meta else "") + f": {txt(i.get('recommendation'))}")
            L.append("")
        h = dct(e.get("downstream_handoff"))
        if h:
            L += [f"### Hand-off to the {txt(h.get('next_agent')) or 'next stage'} ({tag})", ""]
            for hk, hv in h.items():
                if hk == "next_agent":
                    continue
                if isinstance(hv, list):
                    L += [f"**{human(hk)}**", ""] + [f"- {txt(x)}" for x in hv] + [""]
                elif txt(hv):
                    L += [f"**{human(hk)}:** {txt(hv)}", ""]

    if len(L) == n0:
        L += ["Nothing to summarise yet: no brief, formulation, connection map or EDA findings recorded.", ""]
    return L


def changelog(m):
    L = [f"# {m['problem']}: history", "",
         "Every recorded update, newest first. Generated from [manifest.json](manifest.json); don't edit it by hand.", "",
         "| Recorded | Result | Version | File | What changed |", "|---|---|---|---|---|"]
    for h in reversed(m["history"]):
        ver = f"v{h['version']}" if h.get("version") else ""
        L.append(f"| {when(h['at'])} | {label(h.get('artifact'))} | {ver} | `{cell(h.get('file'))}` | {cell(h.get('detail'))} |")
    return "\n".join(L) + "\n"


def index(res):
    rows = []
    for name in sorted(os.listdir(res)):
        m = load_json(os.path.join(res, name, "manifest.json"))
        if not isinstance(m, dict) or not isinstance(m.get("current"), dict):
            continue
        cols = []
        for key in INDEX_COLUMNS:
            c = m["current"].get(key)
            cols.append(f"v{c['version']}" + (f" {cell(c['status'])}" if c.get("status") else "") if c else "not yet")
        last = max((h["at"] for h in m.get("history", [])), default="")
        rows.append(f"| [{name}]({name}/README.md) | " + " | ".join(cols) + f" | {when(last)} |")
    L = ["# Results", "",
         "The results repository: every result each stage has saved, for every problem, with every version kept. "
         "The results tracker records them each time an agent finishes, or when you run `/results-tracker:track`. "
         "Generated; don't edit it by hand.", "",
         "| Problem | " + " | ".join(label(k) for k in INDEX_COLUMNS) + " | Last update |",
         "|---|" + "---|" * len(INDEX_COLUMNS) + "---|"]
    L += rows or ["| (none yet) |" + " |" * (len(INDEX_COLUMNS) + 1)]
    L += ["", "## Using it for modelling", "",
          "Open a problem's `manifest.json`. Its `current` block names the current version of every result and its "
          "recorded copy under `versions/`. Recorded copies never change, so a model can always be traced back to "
          "the exact brief, formulation, connection map and EDA it was built from. Each version's `built_from` "
          "gives that lineage, and its `change` says what differs from the version before.", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- entry points

def track(root, recorded_by="manual", rebuild=False):
    root = os.path.abspath(root)
    found = find_results(root)
    res = os.path.join(root, RESULTS)
    if not found and not os.path.isdir(res):
        return []
    os.makedirs(res, exist_ok=True)
    with Lock(res):
        problems = set(found) | {d for d in os.listdir(res)
                                 if os.path.isfile(os.path.join(res, d, "manifest.json"))}
        events = []
        for p in sorted(problems):
            events += track_problem(root, res, p, found.get(p, []), recorded_by, rebuild)
        if events or rebuild or not os.path.exists(os.path.join(res, "README.md")):
            write_if_changed(os.path.join(res, "README.md"), index(res))
    return events


def off():
    return os.environ.get("RESULTS_TRACKER", "").strip().lower() in ("off", "0", "false", "no")


def hook_main():
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        data = json.loads(raw) if raw.strip() else {}
        data = data if isinstance(data, dict) else {}
        if not os.environ.get("CLAUDE_PROJECT_DIR") and isinstance(data.get("cwd"), str):
            root = data["cwd"]
        if off():
            return
        event = data.get("hook_event_name") or "hook"
        sid = str(data.get("session_id") or "")[:8]
        track(root, recorded_by=f"{event} hook" + (f", session {sid}" if sid else ""))
    except Exception:  # never disturb the session
        try:
            res = os.path.join(os.path.abspath(root), RESULTS)
            if os.path.isdir(res):
                with open(os.path.join(res, ".tracker.log"), "a", encoding="utf-8") as f:
                    f.write(f"{now()}\n{traceback.format_exc()}\n")
            print(f"results tracker: {sys.exc_info()[1]}", file=sys.stderr)
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", help="project folder (default: $CLAUDE_PROJECT_DIR, else the current folder)")
    ap.add_argument("--hook", action="store_true", help="run from a Claude Code hook: silent, never fails")
    ap.add_argument("--rebuild", action="store_true", help="regenerate every README and CHANGELOG")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    if a.hook:
        hook_main()
        return 0
    if off():
        print("Results tracker is off (RESULTS_TRACKER=off).")
        return 0
    root = os.path.abspath(a.root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    try:
        events = track(root, rebuild=a.rebuild)
    except RuntimeError as err:
        print(f"results tracker: {err}", file=sys.stderr)
        return 1
    if a.quiet:
        return 0
    res = os.path.join(root, RESULTS)
    if not os.path.isdir(res):
        print(f"No results to record: no dated files in {', '.join(f + '/' for f in FOLDERS)} under {root}.")
        return 0
    if events:
        print(f"Recorded {len(events)} update(s) in {RESULTS}/:")
        for problem, key, n, rel, detail in events:
            print(f"  {problem}  {label(key)}{f' v{n}' if n else ''}  {rel}  ({detail})")
    else:
        print("Nothing new: every result is already recorded.")
    print(f"Current results: {os.path.join(res, 'README.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
