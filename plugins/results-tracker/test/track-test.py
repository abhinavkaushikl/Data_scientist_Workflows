#!/usr/bin/env python3
"""Tests for the results tracker (scripts/track.py). Standard library only, about a second.

    python3 plugins/results-tracker/test/track-test.py

Each case builds a throwaway project folder, runs track.py the way a user or the plugin's hooks
would, and checks results/: versions, recorded copies, lineage, history, the generated pages, and
that hook mode stays silent and harmless.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK = os.path.join(HERE, "..", "scripts", "track.py")
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FIXTURE = os.path.join(REPO, "test", "fixtures", "grocery")  # the grocery example
P = "delivery-delays"
passed, failed = 0, []


def check(name, cond, detail=""):
    global passed
    if cond:
        passed += 1
    else:
        failed.append(f"{name} {detail}")
        print(f"FAIL {name} {detail}")


def run(root, *args, hook=None, env=None):
    e = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "RESULTS_TRACKER")}
    e.update(env or {})
    cmd = [sys.executable, TRACK] + (["--hook"] if hook is not None else ["--root", root]) + list(args)
    return subprocess.run(cmd, input=hook if hook is not None else "", capture_output=True, text=True,
                          env=e, cwd=root, timeout=60)


def write(root, rel, content, age=0):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content if isinstance(content, str) else json.dumps(content, indent=2))
    t = time.time() - age
    os.utime(path, (t, t))


def manifest(root, problem=P):
    with open(os.path.join(root, "results", problem, "manifest.json"), encoding="utf-8") as f:
        return json.load(f)


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


BRIEF = {"schema_version": "1.0", "status": "approved", "problem_statement": "Deliveries feel slower.",
         "business_outcome": "Under 45 minutes.", "approval": {"approved": True}}
FORM = {"agent_metadata": {"input_file": f"briefs/2026-12-01-{P}.json"},
        "ml_problem_formulations": [{"ml_problem_id": "ML1", "problem_type": "Binary classification",
                                     "prediction_target": "Y = 1[T >= 45]"}],
        "open_questions": ["Which events are captured?"]}
CONN = {"agent_metadata": {"input_file": f"formulations/2026-12-01-{P}.json"}, "status": "approved",
        "sources": [{"source_id": "S1", "name": "Orders DB", "technology": "SQLite", "status": "connected",
                     "read_only": "confirmed", "objects": [{"object": "orders"}]}]}
EDA = {"agent_name": "EDA", "data_quality": {"missing_values": [{"dataset": "orders", "columns": ["slot_start"],
                                                                 "observation": "Missing for 10 orders"}]},
       "key_findings": [{"id": "F1", "finding": "Delivery time rose in October", "impact": "high"}],
       "leakage_investigation": [{"variable": "orders.status", "risk": "leakage", "reason": "Encodes the outcome"},
                                 {"variable": "orders.zone", "risk": "safe", "reason": "Known at order time"}],
       "downstream_handoff": {"next_agent": "ML Solution Agent", "recommended_investigations": ["Check capacity"]}}


def project():
    root = tempfile.mkdtemp(prefix="track-test-")
    write(root, f"briefs/2026-12-01-{P}.json", BRIEF, age=500)
    write(root, f"formulations/2026-12-01-{P}.json", FORM, age=400)
    write(root, f"formulations/2026-12-01-{P}.debate.md", "# Debate\nA: hello\n", age=400)
    write(root, f"explanations/2026-12-01-{P}.html", "<html><body>v1</body></html>\n", age=300)
    write(root, f"connections/2026-12-01-{P}.json", CONN, age=200)
    write(root, f"eda/2026-12-03-{P}.json", EDA, age=100)
    write(root, f"eda/2026-12-03-{P}.html", "<html>eda</html>\n", age=100)
    return root


roots = []
try:
    # 1. A folder with no stage folders: nothing happens, in either mode.
    empty = tempfile.mkdtemp(prefix="track-test-"); roots.append(empty)
    r = run(empty)
    check("no stage folders: exit 0", r.returncode == 0, r.stderr)
    check("no stage folders: no results/", not os.path.exists(os.path.join(empty, "results")))
    r = run(empty, hook=json.dumps({"hook_event_name": "Stop", "cwd": empty}))
    check("no stage folders, hook: silent", r.returncode == 0 and r.stdout == "" and r.stderr == "", r.stdout + r.stderr)
    check("no stage folders, hook: no results/", not os.path.exists(os.path.join(empty, "results")))

    # 2. Stage folders with only undated or nested files: ignored.
    write(empty, "briefs/notes.json", {"a": 1})
    write(empty, "eda/2026-12-03-x/findings.json", {"a": 1})
    write(empty, "connections/audit/2026-12-03-x.json", {"a": 1})
    write(empty, "formulations/2026-13-45-bad-date.json", {"a": 1})
    run(empty)
    check("undated, nested and invalid-date files ignored", not os.path.exists(os.path.join(empty, "results")))

    # 3. First run records every result once, with lineage.
    root = project(); roots.append(root)
    r = run(root)
    check("first run: exit 0", r.returncode == 0, r.stderr)
    check("first run: 7 updates reported", "Recorded 7 update(s)" in r.stdout, r.stdout)
    m = manifest(root)
    check("all seven results recorded", sorted(m["current"]) == sorted(
        ["brief", "formulation", "formulation-debate", "explanation", "connection-map", "eda-findings", "eda-report"]),
        sorted(m["current"]))
    check("every result is v1", all(c["version"] == 1 for c in m["current"].values()))
    for key, c in m["current"].items():
        snap = os.path.join(root, "results", P, c["snapshot"])
        same = os.path.exists(snap) and read(root, os.path.join("results", P, c["snapshot"])) == read(root, c["file"])
        check(f"recorded copy of {key} matches the file", same)
        check(f"recorded copy of {key} is read-only", os.path.exists(snap) and not os.access(snap, os.W_OK))
    check("brief status recorded", m["current"]["brief"].get("status") == "approved")
    check("connection map status recorded", m["current"]["connection-map"].get("status") == "approved")
    bf = {k: v["versions"][0]["built_from"] for k, v in m["artifacts"].items()}
    check("formulation built from brief v1, recorded in the file",
          bf["formulation"] == [{"artifact": "brief", "version": 1, "file": f"briefs/2026-12-01-{P}.json",
                                 "basis": "recorded in the file"}], bf["formulation"])
    check("connection map built from formulation v1, recorded",
          bf["connection-map"][0]["artifact"] == "formulation" and bf["connection-map"][0]["basis"] == "recorded in the file")
    check("explanation built from formulation v1, inferred",
          bf["explanation"][0]["artifact"] == "formulation" and bf["explanation"][0]["basis"].startswith("inferred"))
    check("EDA built from formulation and connection map",
          [b["artifact"] for b in bf["eda-findings"]] == ["formulation", "connection-map"], bf["eda-findings"])
    check("brief has no inputs", bf["brief"] == [])
    idx = read(root, "results/README.md")
    check("index lists the problem", f"[{P}]({P}/README.md)" in idx, idx)
    page = read(root, f"results/{P}/README.md")
    for want in ("Deliveries feel slower.", "**ML1**", "Y = 1[T >= 45]", "| S1 | Orders DB |", "Missing for 10 orders",
                 "**F1** (impact high)", "`orders.status` (leakage)", "Check capacity", "Hand-off to the ML Solution Agent"):
        check(f"problem page shows {want!r}", want in page)
    check("problem page omits safe variables from leakage", "orders.zone" not in page)
    check("changelog has 7 entries", read(root, f"results/{P}/CHANGELOG.md").count("first version") == 7)

    # 4. A second run with nothing new changes nothing at all.
    before = {d: open(os.path.join(dp, d), "rb").read() for dp, _, fs in os.walk(os.path.join(root, "results"))
              for d in fs if not d.startswith(".")}
    r = run(root)
    after = {d: open(os.path.join(dp, d), "rb").read() for dp, _, fs in os.walk(os.path.join(root, "results"))
             for d in fs if not d.startswith(".")}
    check("unchanged: reports nothing new", "Nothing new" in r.stdout, r.stdout)
    check("unchanged: results/ byte-identical", before == after)

    # 5. Touching a file without changing it is not a new version.
    os.utime(os.path.join(root, f"briefs/2026-12-01-{P}.json"))
    run(root)
    check("touched only: still v1", manifest(root)["current"]["brief"]["version"] == 1)

    # 6. Changing a JSON result makes v2, names the changed keys, and keeps v1 untouched.
    v1_copy = read(root, f"results/{P}/versions/eda-findings/v1/2026-12-03-{P}.json")
    eda2 = dict(EDA, key_findings=EDA["key_findings"] + [{"id": "F2", "finding": "Capacity fell"}])
    write(root, f"eda/2026-12-03-{P}.json", eda2)
    r = run(root)
    m = manifest(root)
    v2 = m["artifacts"]["eda-findings"]["versions"][-1]
    check("changed JSON: v2", m["current"]["eda-findings"]["version"] == 2, m["current"]["eda-findings"])
    check("changed JSON: change names key_findings", "changed key_findings" in v2["change"], v2["change"])
    check("changed JSON: v1 copy untouched",
          read(root, f"results/{P}/versions/eda-findings/v1/2026-12-03-{P}.json") == v1_copy)
    check("changed JSON: page shows new finding", "Capacity fell" in read(root, f"results/{P}/README.md"))
    check("changed JSON: changelog newest first",
          read(root, f"results/{P}/CHANGELOG.md").split("| EDA findings | v2")[0].count("| EDA findings | v1") == 0)

    # 7. Changing a text result reports added and removed lines.
    write(root, f"explanations/2026-12-01-{P}.html", "<html><body>v2</body></html>\n<p>more</p>\n")
    run(root)
    ch = manifest(root)["artifacts"]["explanation"]["versions"][-1]["change"]
    check("changed HTML: line counts", ch == "content changed; +2 -1 lines", ch)

    # 8. A newer dated file and a -2 file become new versions of the same problem's result.
    write(root, f"briefs/2026-12-05-{P}.json", dict(BRIEF, problem_statement="Deliveries are slower in East."))
    write(root, f"connections/2026-12-01-{P}-2.json", dict(CONN, status="awaiting_approval"))
    run(root)
    m = manifest(root)
    check("newer brief: v2 and current", m["current"]["brief"]["version"] == 2
          and m["current"]["brief"]["file"] == f"briefs/2026-12-05-{P}.json", m["current"]["brief"])
    check("newer brief: change says new file", m["artifacts"]["brief"]["versions"][-1]["change"].startswith("new file"))
    check("-2 connection map: same problem, v2", m["current"]["connection-map"]["version"] == 2
          and m["current"]["connection-map"].get("status") == "awaiting_approval", m["current"]["connection-map"])
    check("no stray problem folder for -2", not os.path.exists(os.path.join(root, "results", f"{P}-2")))

    # 9. Restoring old content is a new version that says which one it matches.
    write(root, f"eda/2026-12-03-{P}.json", EDA)
    run(root)
    ch = manifest(root)["artifacts"]["eda-findings"]["versions"][-1]["change"]
    check("restored content: v3 says same as v1", "same content as v1" in ch, ch)

    # 10. Removing a file keeps its versions and says so.
    os.remove(os.path.join(root, f"eda/2026-12-03-{P}.html"))
    run(root)
    m = manifest(root)
    check("removed: current kept", m["current"]["eda-report"]["version"] == 1)
    check("removed: marked not in working folder", m["current"]["eda-report"]["in_working_folder"] is False)
    check("removed: recorded copy kept", os.path.exists(os.path.join(root, "results", P, m["current"]["eda-report"]["snapshot"])))
    check("removed: history entry", any(h["event"] == "removed" for h in m["history"]))
    check("removed: page says so", "not in the working folder any more" in read(root, f"results/{P}/README.md"))

    # 11. A second problem gets its own folder and its own index row.
    write(root, "briefs/2026-12-06-churn-risk.json", dict(BRIEF, problem_statement="Customers leave."))
    run(root)
    idx = read(root, "results/README.md")
    check("second problem: folder", os.path.exists(os.path.join(root, "results", "churn-risk", "manifest.json")))
    check("second problem: index row", "[churn-risk](churn-risk/README.md)" in idx and f"[{P}]" in idx)
    check("second problem: page says what is missing", "not recorded yet" in read(root, "results/churn-risk/README.md"))

    # 12. Invalid JSON is still recorded, and flagged.
    write(root, "briefs/2026-12-07-half-written.json", '{"status": "appro')
    r = run(root)
    check("invalid JSON: exit 0", r.returncode == 0, r.stderr)
    check("invalid JSON: status flagged", manifest(root, "half-written")["current"]["brief"].get("status") == "not valid JSON")

    # 13. Hook mode: silent, records, uses CLAUDE_PROJECT_DIR over the shell's folder, names the session.
    write(root, f"formulations/2026-12-01-{P}.debate.md", "# Debate\nA: hello again\n")
    sub = os.path.join(root, "eda")
    r = subprocess.run([sys.executable, TRACK, "--hook"], input=json.dumps(
        {"hook_event_name": "Stop", "session_id": "abcdef1234567890", "cwd": sub}), capture_output=True, text=True,
        cwd=sub, env=dict(os.environ, CLAUDE_PROJECT_DIR=root), timeout=60)
    v = manifest(root)["artifacts"]["formulation-debate"]["versions"][-1]
    check("hook: silent, exit 0", r.returncode == 0 and r.stdout == "", r.stdout + r.stderr)
    check("hook: recorded from the project folder", v["version"] == 2, v)
    check("hook: names event and session", v["recorded_by"] == "Stop hook, session abcdef12", v["recorded_by"])
    check("hook: nothing created in the shell's folder", not os.path.exists(os.path.join(sub, "results")))

    # 14. Hook mode with bad input still exits 0 silently.
    r = run(root, hook="this is not json")
    check("hook, bad input: exit 0, silent", r.returncode == 0 and r.stdout == "", r.stdout)
    r = run(root, hook="")
    check("hook, empty input: exit 0, silent", r.returncode == 0 and r.stdout == "", r.stdout)

    # 15. A damaged manifest is never overwritten: hook logs it and exits 0, manual run fails loudly.
    bad = project(); roots.append(bad)
    run(bad)
    mp = os.path.join(bad, "results", P, "manifest.json")
    with open(mp, "w") as f:
        f.write("{broken")
    write(bad, f"briefs/2026-12-01-{P}.json", dict(BRIEF, status="changed"))
    r = run(bad, hook=json.dumps({"hook_event_name": "Stop", "cwd": bad}))
    check("damaged manifest, hook: exit 0, nothing on stdout", r.returncode == 0 and r.stdout == "", r.stdout)
    check("damaged manifest: left as is", open(mp).read() == "{broken")
    check("damaged manifest: error logged", os.path.exists(os.path.join(bad, "results", ".tracker.log")))
    r = run(bad)
    check("damaged manifest, manual: fails", r.returncode != 0 and "not a readable manifest" in r.stderr, r.stderr[-300:])

    # 16. RESULTS_TRACKER=off switches it off in both modes.
    offp = project(); roots.append(offp)
    run(offp, env={"RESULTS_TRACKER": "off"})
    run(offp, hook=json.dumps({"hook_event_name": "Stop", "cwd": offp}), env={"RESULTS_TRACKER": "off"})
    check("RESULTS_TRACKER=off: no results/", not os.path.exists(os.path.join(offp, "results")))

    # 17. The real grocery samples: recorded, with the expected summary.
    if os.path.isdir(os.path.join(FIXTURE, "formulations")):
        real = tempfile.mkdtemp(prefix="track-test-"); roots.append(real)
        for d in ("briefs", "formulations", "explanations", "connections", "eda"):
            if os.path.isdir(os.path.join(FIXTURE, d)):
                shutil.copytree(os.path.join(FIXTURE, d), os.path.join(real, d))
        r = run(real)
        check("grocery samples: exit 0", r.returncode == 0, r.stderr)
        page = read(real, "results/grocery-delivery-delays/README.md")
        for want in ("### Problem (brief v1, approved)", "**ML1**", "### Key findings", "### Leakage risks"):
            check(f"grocery samples: page has {want!r}", want in page)
finally:
    for r_ in roots:
        for dp, ds, fs in os.walk(r_):
            for f in fs:
                os.chmod(os.path.join(dp, f), 0o644)
        shutil.rmtree(r_, ignore_errors=True)

print(f"{passed}/{passed + len(failed)} passed")
sys.exit(1 if failed else 0)
