#!/usr/bin/env python3
"""Unit tests for the pipeline orchestrator, run against fake_claude.py instead of the real CLI.

    python3 plugins/pipeline-orchestrator/test/orchestrator-test.py

Each case runs scripts/orchestrate.py in a fresh temporary project folder, feeds the user's answers on stdin and
checks the exit code, what it printed, the run's state file and every call the fake agent received.
Standard library only, no network, no cost.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ORCH = os.path.join(os.path.dirname(HERE), "scripts", "orchestrate.py")
FAKE = os.path.join(HERE, "fake_claude.py")
REG = "modelling & experimentation"
ALL_PLUGINS = ("problem-screening-agent,problem-formulation-agent,formulation-explainer-agent,data-connector-agent,"
               "eda-investigation-agent,decisive-agent,experimentation-dag-agent")

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok or not detail else f"  ({str(detail)[:300]})"))


class Project:
    def __init__(self, faults="", plugins=ALL_PLUGINS):
        self.dir = tempfile.mkdtemp(prefix="orch-test-")
        self.fake_dir = os.path.join(self.dir, ".fake")
        os.makedirs(self.fake_dir)
        self.env = dict(os.environ, FAKE_DIR=self.fake_dir, FAKE_FAULTS=faults, FAKE_PLUGINS=plugins,
                        DS_PIPELINE_CLAUDE=FAKE)

    def run(self, answers=(), args=(), preflight=False):
        cmd = [sys.executable, ORCH, *args] + ([] if preflight else ["--no-preflight"])
        p = subprocess.run(cmd, cwd=self.dir, env=self.env, input="".join(a + "\n" for a in answers),
                           capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def state(self):
        run_id = open(os.path.join(self.dir, ".pipeline", "current")).read().strip()
        return json.load(open(os.path.join(self.dir, ".pipeline", run_id, "state.json")))

    def calls(self, stage=None):
        path = os.path.join(self.fake_dir, "calls.jsonl")
        if not os.path.exists(path):
            return []
        cs = [json.loads(l) for l in open(path)]
        return [c for c in cs if stage is None or c["stage"] == stage]

    def write(self, rel, text):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def done(self):
        shutil.rmtree(self.dir, ignore_errors=True)


# Answers for stages 1 to 5: the screener and connector ask one extra question.
ANS = {
    "screening": ["Late deliveries went up in October.", "Ops owns dispatch.", "Approved."],
    "formulation": ["Consider a simple rule too.", "No changes, please finalize."],
    "explainer": ["Readers are dispatch managers.", "No changes."],
    "connection": ["The data is in data/grocery.db.", "Ops IT.", "Approved as written."],
    "eda": ["Check weekdays against weekends.", "No more analysis, finalize."],
    "decision": ["Scoring must take under 5 ms.", "Keep the agreed rules and finalize."],
    "dag": ["Name the fallback run.", "No changes."],
}
FIRST5 = [a for s in ("screening", "formulation", "explainer", "connection", "eda") for a in ANS[s]]


def case_full_to_stage6():
    print("A full run stops at stage 6 when there are no experiments")
    p = Project()
    code, out = p.run(FIRST5, ["Our delivery times got worse"])
    st = p.state()
    check("exit code 3 (blocked) at stage 6", code == 3, out[-500:])
    check("says stage 6 isn't built and how to go on", "ML Solution Agent, isn't built" in out and "registry contract" in out)
    s = st["stages"]
    check("stages 1, 2 and 4 were handed off", all(s[n]["status"] == "HANDED_OFF" for n in ("screening", "formulation", "connection")),
          {n: s[n]["status"] for n in s})
    check("explainer and EDA finalized", s["explainer"]["status"] == "FINALIZED" and s["eda"]["status"] == "FINALIZED")
    check("modelling blocked, with its reason", s["modelling"]["status"] == "BLOCKED" and s["modelling"].get("blocked_reason"))
    check("decision and DAG not started", s["decision"]["status"] == "PENDING" and s["dag"]["status"] == "PENDING")
    check("the screener got the problem statement as its first message",
          p.calls("screening")[0]["msg"] == "Our delivery times got worse")
    brief = s["screening"]["output"]
    form = s["formulation"]["output"]
    conn = s["connection"]["output"]
    check("each stage's output path is recorded", brief.startswith("briefs/") and form.startswith("formulations/")
          and conn.startswith("connections/") and s["eda"]["output"].startswith("eda/"))
    check("formulation started with the brief's path", brief in p.calls("formulation")[0]["msg"])
    check("explainer started with the formulation's path", form in p.calls("explainer")[0]["msg"])
    check("connector started with the formulation's path", form in p.calls("connection")[0]["msg"])
    first_eda = p.calls("eda")[0]["msg"]
    check("EDA started with the formulation and the connection map", form in first_eda and conn in first_eda)
    ok = True
    for n in ("screening", "formulation", "explainer", "connection", "eda"):
        cs = p.calls(n)
        sids = {c["sid"] for c in cs}
        ok &= len(sids) == 1 and not cs[0]["resume"] and all(c["resume"] for c in cs[1:])
    check("one session per stage: --session-id first, then --resume", ok)
    words = [c["msg"] for c in p.calls("screening")[1:]]
    check("the screener received the user's answers verbatim, in order", words == ANS["screening"], words)
    rec = json.load(open(os.path.join(p.dir, brief)))["human_feedback"]
    check("the user's words reached the brief's record", rec["checkpoint_1"]["user_input"][0]["verbatim"] == ANS["screening"][0])
    args0 = p.calls("screening")[0]["args"]
    i = args0.index("--allowedTools")
    check("the screener runs with only Write allowed", args0[i + 1:i + 3] == ["Write", "--session-id"], args0)
    check("every call is headless stream-json with --agent",
          all({"-p", "--output-format", "stream-json", "--verbose", "--agent"} <= set(c["args"]) for c in p.calls()))
    check("the agent's tool calls are shown as progress", "· Write briefs/" in out and "· Read x.json" in out)
    check("checkpoints are labelled", "checkpoint 1 of 2" in out and "checkpoint 2 of 2" in out)
    check("costs are added up per stage", abs(s["formulation"]["cost_usd"] - 0.15) < 1e-6, s["formulation"]["cost_usd"])
    run_dir = os.path.join(p.dir, ".pipeline", st["run_id"])
    check("every message and answer is kept beside the state",
          os.path.exists(os.path.join(run_dir, "screening", "turn-01.md"))
          and open(os.path.join(run_dir, "screening", "user-01.txt")).read() == ANS["screening"][0]
          and os.path.exists(os.path.join(run_dir, "screening", "turn-01.jsonl")))
    check("no warnings for complete records", not any(s[n].get("warnings") for n in s))
    check("no lock left behind", not os.path.exists(os.path.join(run_dir, "lock")))
    p.done()


def case_silence_and_pause():
    print("Silence isn't an answer; EOF and /quit pause the run, and it resumes where it stopped")
    p = Project()
    code, out = p.run(["", "   ", ANS["screening"][0]], ["Our delivery times got worse"])
    check("blank answers are refused, not sent", "Silence isn't taken as approval" in out
          and [c["msg"] for c in p.calls("screening")][1:] == [ANS["screening"][0]])
    check("EOF pauses with exit code 2", code == 2 and "waiting for your answer" in out, out[-300:])
    s = p.state()["stages"]["screening"]
    check("the pending question is kept in the state", s["status"] == "AWAITING_USER_REPLY"
          and "Which team owns this?" in (s.get("pending_question") or ""), s["status"])
    code, out = p.run([ANS["screening"][1], "/quit"])
    check("on resume, the pending question is shown again", "Resuming run" in out and "Which team owns this?" in out)
    check("/quit pauses with exit code 2", code == 2 and "Paused at your request" in out)
    check("the run is waiting at checkpoint 2", p.state()["stages"]["screening"]["status"] == "AWAITING_USER_FEEDBACK")
    code, out = p.run(["/status", ANS["screening"][2]] + FIRST5[3:])
    check("/status prints the stages", "screening" in out and "AWAITING_USER_FEEDBACK" in out)
    check("the resumed run finishes stages 1 to 5", code == 3 and p.state()["stages"]["eda"]["status"] == "FINALIZED", out[-300:])
    check("the screener's session was resumed, never restarted", len({c["sid"] for c in p.calls("screening")}) == 1)
    p.done()


def case_faults():
    print("Failures are retried, budgets continued, bad outputs sent back, missing records flagged")
    faults = ("screening:norecord:4,formulation:maxturns:2,formulation:question:3,explainer:crash:1,"
              "connection:midcrash:2,eda:badjson:3")
    p = Project(faults)
    answers = (ANS["screening"] + [ANS["formulation"][0], "Start in October.", ANS["formulation"][1]]
               + ANS["explainer"] + ANS["connection"] + ANS["eda"])
    code, out = p.run(answers, ["Our delivery times got worse"])
    s = p.state()["stages"]
    check("the run still reaches stage 6", code == 3 and s["eda"]["status"] == "FINALIZED", out[-400:])
    check("a missing human_feedback record is recorded as a warning",
          any("no human_feedback record" in w for w in s["screening"].get("warnings", [])), s["screening"].get("warnings"))
    f = p.calls("formulation")
    check("after the tool-call budget ran out, it sent 'Continue'",
          any(c["msg"] == "Continue from where you stopped." for c in f) and "tool-call budget" in out)
    check("an agent's extra question is shown and answered", "which month should I treat" in out
          and any(c["msg"] == "Start in October." for c in f))
    e = p.calls("explainer")
    check("a session that never started is retried with --session-id",
          not e[0]["resume"] and not e[1]["resume"] and e[0]["sid"] == e[1]["sid"] and "didn't start" in out)
    c = p.calls("connection")
    check("a session that started and then died is continued with --resume",
          "ended without an answer" in out and any(x["resume"] and x["msg"].startswith("Continue") for x in c))
    eda = p.calls("eda")
    check("invalid JSON goes back to the agent to fix", any(x["msg"].startswith("The file you saved") for x in eda)
          and "isn't valid JSON" in out)
    check("after the fix, no warning remains for the EDA", not s["eda"].get("warnings"), s["eda"].get("warnings"))
    p.done()


def case_stand_in_to_end():
    print("With the stage 6 stand-in, the run goes to the end and finalizes the decision")
    p = Project()
    p.write("scripts/run_grocery_experiments.py", f"""import json, os, sys
REG = {REG!r}
os.makedirs(os.path.join(REG, "03_experiments"), exist_ok=True)
os.makedirs(os.path.join(REG, "05_selection"), exist_ok=True)
log = open(".fake/stand-in.log", "a")
if "--finalize" in sys.argv:
    assert os.path.exists(os.path.join(REG, "05_selection/decision/decision.json"))
    json.dump({{"selected": "EXP_002"}}, open(os.path.join(REG, "05_selection/selection.json"), "w"))
    log.write("finalize\\n")
else:
    open(os.path.join(REG, "03_experiments/registry.jsonl"), "w").write('{{"id": "EXP_000"}}\\n{{"id": "EXP_001"}}\\n')
    log.write("run\\n")
""")
    answers = FIRST5 + ["maybe", "yes"] + ANS["decision"] + ANS["dag"]
    code, out = p.run(answers, ["Our delivery times got worse"])
    s = p.state()["stages"]
    check("exit code 0 and 'Pipeline complete'", code == 0 and "Pipeline complete" in out, out[-500:])
    check("asked before running the stand-in, and wanted yes or no", "Run it now" in out and "Please answer yes or no" in out)
    log = open(os.path.join(p.fake_dir, "stand-in.log")).read().split()
    check("the stand-in ran, then --finalize after the decision", log == ["run", "finalize"], log)
    dag_first = min(i for i, c in enumerate(p.calls()) if c["stage"] == "dag")
    check("finalize ran before the DAG started",
          os.path.exists(os.path.join(p.dir, REG, "05_selection", "selection.json")) and dag_first > 0)
    check("every stage ends HANDED_OFF", all(r["status"] == "HANDED_OFF" for r in s.values()), {n: r["status"] for n, r in s.items()})
    check("the decision named the brief and formulation", s["screening"]["output"] in p.calls("decision")[0]["msg"]
          and s["formulation"]["output"] in p.calls("decision")[0]["msg"])
    check("the DAG's done signal is the summary, after checkpoint 2", s["dag"]["output"].endswith("model_comparison.md"))
    check("the final status lists the reports to open", "Reports to open:" in out and "experimentation_dag.html" in out
          and "explanations/" in out and ".html" in out)
    code, out = p.run([])
    check("running again on a complete run says so", code == 0 and "This run is complete" in out)
    p.done()


def case_from_until_new():
    print("--from, --until, --skip, a second run, and the existing-registry question")
    p = Project()
    p.write("briefs/2026-01-01-old.json", json.dumps({"stage": "screening"}))
    p.write("briefs/2026-02-01-newer.json", json.dumps({"stage": "screening"}))
    code, out = p.run(ANS["formulation"], ["--from", "formulation", "--until", "formulation"])
    s = p.state()["stages"]
    check("--until stops after that stage with exit 0", code == 0 and "Stopped after" in out, out[-300:])
    check("--from skips the earlier stages", s["screening"]["status"] == "SKIPPED")
    newest = max(["briefs/2026-01-01-old.json", "briefs/2026-02-01-newer.json"],
                 key=lambda r: os.path.getmtime(os.path.join(p.dir, r)))
    check("the newest brief was used", newest in p.calls("formulation")[0]["msg"], p.calls("formulation")[0]["msg"])
    code, out = p.run([], ["Another problem"])
    check("a new problem while a run is in progress is refused", code == 1 and "--new" in out)
    old = p.state()["run_id"]
    time.sleep(1.1)
    p.write(f"{REG}/03_experiments/registry.jsonl", '{"id": "EXP_000"}\n')
    code, out = p.run(ANS["formulation"] + ["no"],
                      ["--new", "--from", "formulation", "--skip", "explainer", "--skip", "connection", "--skip", "eda"])
    st = p.state()
    check("--new starts another run and keeps the old one", st["run_id"] != old
          and os.path.exists(os.path.join(p.dir, ".pipeline", old, "state.json")))
    check("--skip marks those stages skipped", all(st["stages"][n]["status"] == "SKIPPED" for n in ("explainer", "connection", "eda")))
    check("an existing registry needs your yes, and no blocks", "An experiment registry exists" in out and code == 3
          and st["stages"]["modelling"]["status"] == "BLOCKED", out[-300:])
    code, out = p.run([], ["--status"])
    check("--status shows the run", code == 0 and "modelling" in out and "BLOCKED" in out)
    p.done()


def case_interrupt():
    print("Ctrl-C during a turn stops the agent, and the next run resends that message")
    p = Project("formulation:sleep:2")
    p.write("briefs/2026-02-01-b.json", "{}")
    proc = subprocess.Popen([sys.executable, ORCH, "--no-preflight", "--from", "formulation"], cwd=p.dir, env=p.env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    proc.stdin.write(ANS["formulation"][0] + "\n")
    proc.stdin.flush()
    deadline = time.time() + 30
    while time.time() < deadline and len(p.calls("formulation")) < 2:
        time.sleep(0.2)
    time.sleep(0.5)
    proc.send_signal(signal.SIGINT)
    out, _ = proc.communicate(timeout=30)
    check("exit code 130 and a resume hint", proc.returncode == 130 and "Interrupted" in out, out[-300:])
    s = p.state()["stages"]["formulation"]
    check("the interrupted message is kept as in flight", s.get("in_flight") == ANS["formulation"][0], s.get("in_flight"))
    code, out = p.run([ANS["formulation"][1]], ["--until", "formulation"])
    last = p.calls("formulation")
    check("the next run resends it, marked as sent again", any(c["msg"].startswith("(Sent again") for c in last) and code == 0,
          [c["msg"] for c in last])
    p.done()


def case_preflight_and_lock():
    print("Preflight refuses missing plugins; a second orchestrator on the same run is refused")
    p = Project(plugins="problem-screening-agent")
    code, out = p.run([], ["Our delivery times got worse"], preflight=True)
    check("missing plugins stop the run before any agent starts", code == 1 and "aren't installed" in out
          and "decisive-agent" in out and not p.calls(), out[-300:])
    p.done()
    p = Project()
    code, out = p.run(ANS["screening"][:1], ["Our delivery times got worse"])
    st = p.state()
    with open(os.path.join(p.dir, ".pipeline", st["run_id"], "lock"), "w") as f:
        f.write(str(os.getpid()))
    code, out = p.run([])
    check("a live lock refuses a second orchestrator", code == 1 and "Another ds-pipeline" in out)
    with open(os.path.join(p.dir, ".pipeline", st["run_id"], "lock"), "w") as f:
        f.write("999999")
    code, out = p.run([])
    check("a stale lock is taken over", code == 2 and "Resuming run" in out, out[-200:])
    p.done()


def case_chat_mode():
    """The /solve skill's mode: never reads the terminal, pauses at each question, resumes with --answer-file."""
    print("Chat mode (--chat, --answer-file)")
    p = Project()
    code, out = p.run(answers=["this must not be read"], args=["--chat", "Late deliveries since October",
                                                               "--until", "formulation"])
    st = p.state()
    check("starts, then pauses at the first question with exit 2, ignoring stdin",
          code == 2 and st["stages"]["screening"]["status"] == "AWAITING_USER_INPUT" and st.get("waiting")
          and "this must not be read" not in out, out[-300:])
    check("the question is printed for the chat to show", "Checkpoint 1 of 2" in out and "Waiting for your answer" in out)
    check("no terminal hint in chat mode", "Type your answer" not in out)
    ans = os.path.join(p.dir, "answer.txt")
    open(ans, "w").write("")
    code, out = p.run(args=["--answer-file", ans])
    check("an empty answer is refused and the question still waits", code == 2 and p.state().get("waiting")
          and "Silence isn't taken as approval" in out, out[-200:])
    steps = 0
    answers = ANS["screening"] + ["Line one of my answer.\nLine two."] + ANS["formulation"][1:]
    for a in answers:
        open(ans, "w").write(a + "\n")
        code, out = p.run(args=["--answer-file", ans])
        steps += 1
        if code != 2:
            break
    st = p.state()
    check("each answer resumes the run up to the next question, then --until stops it",
          code == 0 and steps == len(answers) and st["stages"]["formulation"]["status"] == "FINALIZED", (code, steps, out[-300:]))
    words = [c["msg"] for c in p.calls("formulation") if c["resume"]]
    check("a multi-line answer reaches the agent whole", "Line one of my answer.\nLine two." in words, words)
    code, out = p.run(args=["--answer-file", ans])
    check("an answer when no question is waiting is refused", code == 1 and "No question is waiting" in out, out[-200:])
    p.done()


def main():
    for case in (case_full_to_stage6, case_silence_and_pause, case_faults, case_stand_in_to_end,
                 case_from_until_new, case_interrupt, case_preflight_and_lock,
                 case_chat_mode):
        case()
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
