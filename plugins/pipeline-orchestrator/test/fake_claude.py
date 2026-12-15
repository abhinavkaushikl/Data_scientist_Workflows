#!/usr/bin/env python3
"""A stand-in for `claude -p --output-format stream-json` that plays each stage's agent, for orchestrator tests.

Every agent follows the checkpoint protocol: its first turn is checkpoint 1; the screener and the connector then
ask one ordinary question; the next turn is checkpoint 2; the turn after saves the output and says so. Every call
is logged to $FAKE_DIR/calls.jsonl, and sessions are kept in $FAKE_DIR/sessions.json, so a --resume of an unknown
session fails as the real CLI does.

Faults, from $FAKE_FAULTS (comma-separated <stage>:<kind>:<turn>; each fires once):
  crash      exit 1 before the session starts, with no result
  midcrash   start the session, then exit 1 with no result
  maxturns   end the turn with subtype error_max_turns
  badjson    save the output as invalid JSON first
  norecord   save the output without a human_feedback record
  question   end the turn with a question and no marker or output
  sleep      start the session, then sleep 30 seconds (for interrupt tests)
`claude plugin list --json` prints the plugins named in $FAKE_PLUGINS (comma-separated), all enabled.
"""
import datetime
import json
import os
import sys

FAKE_DIR = os.environ["FAKE_DIR"]
DAY = datetime.date.today().isoformat()
REG = "modelling & experimentation"
CP2_Q = ("Before I finalize this stage and pass the results to the next agent, is there anything you would like "
         "me to add, modify or investigate further?")

STAGE_OF = {
    "problem-screening-agent:problem-screener": "screening",
    "problem-formulation-agent:formulation-debate": "formulation",
    "formulation-explainer-agent:formulation-explainer": "explainer",
    "data-connector-agent:data-connector": "connection",
    "eda-investigation-agent:eda-investigator": "eda",
    "decisive-agent:decisive": "decision",
    "experimentation-dag-agent:experimentation-dag": "dag",
}
CONVERSATIONAL = {"screening", "connection"}


def record(user_words):
    items = [{"id": f"U{i + 1}", "verbatim": w, "kind": "business_fact", "affects": "x", "handling": "used"}
             for i, w in enumerate(user_words)]
    return {"checkpoint_1": {"status": "completed", "question": "q?", "user_input": items[:1],
                             "incorporated_requirements": [], "pending_items": []},
            "checkpoint_2": {"status": "completed", "question": CP2_Q, "summary_presented": "s",
                             "user_input": items[1:], "modifications_requested": [], "incorporated_changes": [],
                             "pending_items": []},
            "user_requirements": [], "inherited_from_upstream": [], "priority_decisions": [],
            "unresolved_conflicts": []}


def save_outputs(stage, words, bad=False, norec=False):
    hf = {} if norec else {"human_feedback": record(words)}
    body = "{not json" if bad else json.dumps(dict({"stage": stage}, **hf))
    files = {
        "screening": {f"briefs/{DAY}-fake-problem.json": body},
        "formulation": {f"formulations/{DAY}-fake-problem.json": body,
                        f"formulations/{DAY}-fake-problem.debate.md": "debate"},
        "explainer": {f"explanations/{DAY}-fake-problem.html": "<html>report</html>"},
        "connection": {f"connections/{DAY}-fake-problem.json": body},
        "eda": {f"eda/{DAY}-fake-problem.html": "<html>eda</html>", f"eda/{DAY}-fake-problem.json": body},
        "decision": {f"{REG}/05_selection/decision/decision.json": body},
        "dag": {f"{REG}/06_reports/experimentation_dag.html": "<html>dag</html>",
                f"{REG}/06_reports/human_feedback.json": json.dumps(record(words)) if not norec else "{}",
                f"{REG}/06_reports/model_comparison.md": "summary"},
    }[stage]
    for path, text in files.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    return list(files)


def emit(ev):
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()


def main():
    a = sys.argv[1:]
    if a[:2] == ["plugin", "list"]:
        names = [n for n in os.environ.get("FAKE_PLUGINS", "").split(",") if n]
        print(json.dumps([{"id": f"{n}@datascientist-agents", "enabled": True} for n in names]))
        return 0
    agent = a[a.index("--agent") + 1]
    stage = STAGE_OF[agent]
    msg = a[a.index("--") + 1]
    sessions_path = os.path.join(FAKE_DIR, "sessions.json")
    sessions = json.load(open(sessions_path)) if os.path.exists(sessions_path) else {}
    faults_path = os.path.join(FAKE_DIR, "faults-used.json")
    used = json.load(open(faults_path)) if os.path.exists(faults_path) else []
    faults = [f for f in os.environ.get("FAKE_FAULTS", "").split(",") if f]

    if "--resume" in a:
        sid = a[a.index("--resume") + 1]
        if sid not in sessions:
            sys.stderr.write(f"No conversation found with session ID: {sid}\n")
            return 1
    else:
        sid = a[a.index("--session-id") + 1]
        if sid in sessions:
            sys.stderr.write(f"Session ID {sid} is already in use\n")
            return 1
        sessions[sid] = {"stage": stage, "turns": 0, "words": []}
    s = sessions[sid]
    turn = s["turns"] + 1
    with open(os.path.join(FAKE_DIR, "calls.jsonl"), "a") as f:
        f.write(json.dumps({"stage": stage, "sid": sid, "resume": "--resume" in a, "msg": msg, "turn": turn,
                            "args": a, "cwd": os.getcwd()}) + "\n")

    def fault(kind):
        key = f"{stage}:{kind}:{turn}"
        if key in faults and key not in used:
            used.append(key)
            json.dump(used, open(faults_path, "w"))
            return True
        return False

    if fault("crash"):
        if "--resume" not in a:
            del sessions[sid]
        json.dump(sessions, open(sessions_path, "w"))
        return 1
    emit({"type": "system", "subtype": "init", "session_id": sid})
    json.dump(sessions, open(sessions_path, "w"))
    if fault("midcrash"):
        return 1
    if fault("sleep"):
        import time
        time.sleep(30)
        return 1
    if fault("maxturns"):
        emit({"type": "result", "subtype": "error_max_turns", "is_error": True, "result": "",
              "total_cost_usd": 0.01, "session_id": sid})
        return 0
    if turn > 1 and not msg.startswith("Continue") and not msg.startswith("The file you saved"):
        s["words"].append(msg.replace("(Sent again: the previous turn was interrupted.) ", ""))
    s["turns"] = turn

    steps = ["cp1", "ask", "cp2", "save"] if stage in CONVERSATIONAL else ["cp1", "cp2", "save"]
    # A "Continue" or a fix request doesn't advance the script: it repeats the step it interrupted.
    done_steps = s.setdefault("step", 0)
    step = steps[min(done_steps, len(steps) - 1)]
    text = ""
    if fault("question"):
        text = "I need one more detail: which month should I treat as the start?"
    elif msg.startswith("The file you saved"):
        save_outputs(stage, s["words"])
        text = "Fixed and saved again."
    elif step == "cp1":
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read",
                                                             "input": {"file_path": os.path.abspath("x.json")}}]}})
        text = f"I understood the task.\n\n**Checkpoint 1 of 2 · before I start**\n\nWhat should the {stage} stage know first?"
        s["step"] += 1
    elif step == "ask":
        text = "**[Functional]** Which team owns this?"
        s["step"] += 1
    elif step == "cp2":
        text = f"**Checkpoint 2 of 2 · before I finalize**\n\nSummary of {stage}.\n\n{CP2_Q}"
        s["step"] += 1
    else:
        paths = save_outputs(stage, s["words"], bad=fault("badjson"), norec=fault("norecord"))
        for p in paths:
            emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write",
                                                                 "input": {"file_path": os.path.abspath(p)}}]}})
        text = f"Saved {paths[-1]}."
        s["step"] += 1
    json.dump(sessions, open(sessions_path, "w"))
    emit({"type": "result", "subtype": "success", "is_error": False, "result": text, "total_cost_usd": 0.05,
          "session_id": sid, "num_turns": 1})
    return 0


if __name__ == "__main__":
    sys.exit(main())
