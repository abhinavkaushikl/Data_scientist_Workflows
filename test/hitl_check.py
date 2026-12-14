#!/usr/bin/env python3
"""Shared checks for the human-in-the-loop module (two checkpoints per agent). Used by every agent's checker.

    import sys; sys.path.insert(0, "<repo>/test"); import hitl_check as H
    H.record_checks(check, hf, cp1_said="...", cp2_said="...")      # the human_feedback record
    H.turn_checks(check, run_dir, final_files=[...])                  # the checkpoint turns, from hitl_lib.sh

`check(label, ok, detail="")` is the caller's own check function, so every result lands in its tally.
The turn files come from test/hitl_lib.sh: turn-NN.md (the agent's message), user-NN.txt (the reply sent
after it) and turn-NN.files (every file in the run folder once that turn ended).

Standard library only.
"""
import glob
import json
import os
import re

CP1 = "Checkpoint 1 of 2"
CP2 = "Checkpoint 2 of 2"
CP2_QUESTION = ("Before I finalize this stage and pass the results to the next agent, is there anything you "
                "would like me to add, modify or investigate further?")
TOP = ("checkpoint_1", "checkpoint_2", "user_requirements", "inherited_from_upstream", "priority_decisions",
       "unresolved_conflicts")
CP1_KEYS = ("status", "question", "user_input", "incorporated_requirements", "pending_items")
CP2_KEYS = ("status", "question", "summary_presented", "user_input", "modifications_requested",
            "incorporated_changes", "pending_items")
KINDS = {"business_fact", "preference", "requirement", "hypothesis", "technical_approach", "correction",
         "no_additional_input"}
# files hitl_lib.sh and the harnesses leave at the top of a run folder; never the agent's
HARNESS_FILE = re.compile(r"^(?:turn-\d+\.(?:md|files)|user-\d+\.txt|agent-output\.md|agent-stderr\.txt)$")


def norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().lower().strip(".!\"'“”")


def said_in(items, text):
    """True if one user_input item keeps `text` verbatim (case, spacing and end punctuation aside)."""
    want = norm(text)
    return any(want and want in norm(i.get("verbatim")) for i in items or [] if isinstance(i, dict))


def record_problems(hf):
    """Structural problems with a human_feedback record, as a list of strings (empty when it is sound)."""
    if not isinstance(hf, dict):
        return ["no human_feedback record"]
    out = [f"missing key {k}" for k in TOP if k not in hf]
    for cp, keys in (("checkpoint_1", CP1_KEYS), ("checkpoint_2", CP2_KEYS)):
        c = hf.get(cp) or {}
        out += [f"{cp} lacks {k}" for k in keys if k not in c]
        if c.get("status") != "completed":
            out.append(f"{cp} status is {c.get('status')!r}, not 'completed'")
        if not c.get("user_input"):
            out.append(f"{cp} records no user input")
        for i in c.get("user_input") or []:
            if not isinstance(i, dict) or not i.get("verbatim") or not i.get("id"):
                out.append(f"{cp} has a user_input item without id or verbatim text")
            elif i.get("kind") not in KINDS:
                out.append(f"{cp} item {i.get('id')} has kind {i.get('kind')!r}")
    ids = [i.get("id") for cp in ("checkpoint_1", "checkpoint_2") for i in (hf.get(cp) or {}).get("user_input") or []
           if isinstance(i, dict)]
    if len(ids) != len(set(ids)):
        out.append(f"user_input ids repeat: {ids}")
    for k in TOP[2:]:
        if k in hf and not isinstance(hf[k], list):
            out.append(f"{k} is not a list")
    bad_from = [r.get("id") for r in hf.get("user_requirements") or [] if isinstance(r, dict) and r.get("from") not in ids]
    if bad_from:
        out.append(f"user_requirements {bad_from} name no recorded user input")
    return out


def record_checks(check, hf, cp1_said=None, cp2_said=None, where="the output"):
    """The record is complete, and keeps what the test's user said at each checkpoint verbatim."""
    probs = record_problems(hf)
    check(f"{where} carries a complete human_feedback record, both checkpoints completed", not probs, "; ".join(probs[:6]))
    if not isinstance(hf, dict):
        return
    if cp1_said:
        check("checkpoint 1 keeps the user's input verbatim", said_in((hf.get("checkpoint_1") or {}).get("user_input"), cp1_said),
              json.dumps((hf.get("checkpoint_1") or {}).get("user_input"))[:300])
    if cp2_said:
        check("checkpoint 2 keeps the user's reply verbatim", said_in((hf.get("checkpoint_2") or {}).get("user_input"), cp2_said),
              json.dumps((hf.get("checkpoint_2") or {}).get("user_input"))[:300])
    check("checkpoint 2's question is the agreed one",
          norm(CP2_QUESTION)[:60] in norm((hf.get("checkpoint_2") or {}).get("question")), (hf.get("checkpoint_2") or {}).get("question"))


def turns(run):
    msgs = sorted(glob.glob(os.path.join(run, "turn-*.md")))
    out = []
    for m in msgs:
        n = re.search(r"turn-(\d+)\.md$", m).group(1)
        files_p = os.path.join(run, f"turn-{n}.files")
        user_p = os.path.join(run, f"user-{n}.txt")
        out.append({"n": int(n), "text": open(m).read(),
                    "files": set(open(files_p).read().split("\n")) - {""} if os.path.exists(files_p) else set(),
                    "user": open(user_p).read() if os.path.exists(user_p) else None})
    return out


def replies(run):
    """What the test's user said: (the reply to checkpoint 1, [the replies to checkpoint 2, in order])."""
    ts = turns(run)
    cp1 = next((t["user"].strip() for t in ts if CP1 in t["text"] and t["user"]), None)
    cp2 = [t["user"].strip() for t in ts if CP2 in t["text"] and t["user"]]
    return cp1, cp2


def transcript_calls(run):
    """Every tool call in the run's session transcript, as (name, input); None if it can't be found."""
    p = os.path.join(run, ".session")
    if not os.path.exists(p):
        return None
    hits = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{open(p).read().strip()}.jsonl"))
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


def turn_checks(check, run, final_files, before=None, end_files=None, ignore=None):
    """Checkpoint 1 comes first and nothing is produced before it; checkpoint 2 comes before the final files.

    final_files: regexes for the deliverables (relative paths in the run folder) that must not exist at
    checkpoint 2 and must exist at the end. end_files: more regexes that need only exist at the end (a draft
    the user may look at during checkpoint 2). before: the set of files that existed before the first turn
    (defaults to the '.hitl-before' snapshot hitl_lib.sh takes). ignore: a regex for files a hook writes on
    the agent's behalf, such as a guard's audit log, which don't count as the agent's work."""
    ts = turns(run)
    check("the run has checkpoint turns", len(ts) >= 3, f"{len(ts)} turns")
    if not ts:
        return
    if before is None:
        p = os.path.join(run, ".hitl-before")
        before = set(open(p).read().split("\n")) - {""} if os.path.exists(p) else set()
    first = ts[0]
    # agents write only inside folders; files at the run folder's top level are the harness's own
    new1 = sorted(f for f in first["files"] - before if "/" in f and not (ignore and re.search(ignore, f)))
    check("turn 1 stops at checkpoint 1", CP1 in first["text"], first["text"][-300:])
    check("nothing is written before checkpoint 1 is answered", not new1, ", ".join(new1[:8]))
    cp2 = [t for t in ts if CP2 in t["text"]]
    check("a later turn stops at checkpoint 2, with the agreed question",
          cp2 and norm(CP2_QUESTION)[:60] in norm(cp2[0]["text"]), cp2[0]["text"][-300:] if cp2 else "no checkpoint 2 turn")
    if cp2:
        made = [f for f in cp2[0]["files"] if any(re.search(rx, f) for rx in final_files)]
        check("no final deliverable exists at checkpoint 2", not made, ", ".join(sorted(made)[:6]))
        check("checkpoint 2 comes after checkpoint 1", cp2[0]["n"] > first["n"])
    last = ts[-1]
    want = list(final_files) + list(end_files or [])
    missing = [rx for rx in want if not any(re.search(rx, f) for f in last["files"])]
    check("the deliverables exist after the user's final reply", not missing, f"missing: {missing}")
    check("the last turn is not left waiting at a checkpoint", CP1 not in last["text"] and CP2 not in last["text"],
          last["text"][-200:])
