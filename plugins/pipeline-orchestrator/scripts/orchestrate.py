#!/usr/bin/env python3
"""Pipeline orchestrator: one command runs every stage, end to end, and asks you only what the agents ask.

    ds-pipeline "Our delivery times got worse"   start a run in the current folder
    ds-pipeline                                   resume the run in this folder
    ds-pipeline --status                          show where the run is
    ds-pipeline --new "Another problem"           start a new run, keeping the old one's record

Each stage's agent runs as its own headless Claude Code session (`claude -p --agent ...`), so its guard hook and
tools are exactly those of a hand-started run. When the agent ends its turn with a question, a checkpoint or a
draft to approve, the orchestrator shows the message, reads your answer from the terminal and resumes that same
session with it. A stage is done when its output file is saved and the agent is no longer asking; the orchestrator
checks the output, then starts the next stage with it.

The run's state is in .pipeline/<run-id>/state.json, with every message and answer beside it, so a run that
stops (you type /quit, close the terminal, or a stage fails) carries on with `ds-pipeline`.

Stage 6, the ML Solution Agent, isn't built yet. The orchestrator stops there unless an experiment registry
exists in "modelling & experimentation/", or the grocery example's stand-in script is in the folder.

Inside a Claude Code session, the /pipeline-orchestrator:solve skill runs this script with --chat: it never reads
the terminal, pauses (exit 2) at each question, and is resumed with --answer-file holding your answer.

Exit codes: 0 finished (or reached --until), 2 paused for your answer, 3 blocked, 130 interrupted, 1 error.
Standard library only.
"""
import argparse
import datetime
import glob
import json
import os
import subprocess
import sys
import uuid

VERSION = "0.2.0"
STATE_DIR = ".pipeline"
REG = "modelling & experimentation"
REGISTRY = f"{REG}/03_experiments/registry.jsonl"
STAND_IN = "scripts/run_grocery_experiments.py"
# The marker lines every agent puts at the top of a checkpoint message (CLAUDE.md, Conventions).
MARK1 = "Checkpoint 1 of 2 · before I start"
MARK2 = "Checkpoint 2 of 2 · before I finalize"
CONTINUE = "Continue from where you stopped."

# Stage statuses, after flow.md section 3.1. A stage starts PENDING and ends HANDED_OFF (its output went to the
# next stage, or to you at the end), SKIPPED or BLOCKED.
PENDING, RECEIVED, WORKING = "PENDING", "RECEIVED", "ANALYSIS_IN_PROGRESS"
AWAIT_CP1, AWAIT_REPLY, AWAIT_CP2 = "AWAITING_USER_INPUT", "AWAITING_USER_REPLY", "AWAITING_USER_FEEDBACK"
FINALIZED, HANDED_OFF, SKIPPED, BLOCKED = "FINALIZED", "HANDED_OFF", "SKIPPED", "BLOCKED"
DONE = (FINALIZED, HANDED_OFF, SKIPPED)


class Paused(Exception):
    """The run stops here and can be resumed: code 2 waiting for the user, 3 blocked, 130 interrupted."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def json_record(path):
    """The human_feedback record of a JSON output, or of a file that is itself the record."""
    with open(path) as f:
        d = json.load(f)
    return d.get("human_feedback", d if "checkpoint_1" in d else None)


# name, title, agent, output globs, input key it provides, tools, max tool turns per message, first message,
# where its human_feedback record is (a function of the output path, or None).
STAGES = [
    dict(name="screening", title="Problem screening", agent="problem-screening-agent:problem-screener",
         outputs=["briefs/*.json"], provides="brief", tools=["Write"], max_turns=12,
         prompt="{problem}", record=lambda p: p),
    dict(name="formulation", title="Problem formulation (scientists' debate)",
         agent="problem-formulation-agent:formulation-debate", outputs=["formulations/*.json"],
         provides="formulation", tools=["Read", "Glob", "Write"], max_turns=40,
         prompt="Formulate the ML problem from {brief}.", record=lambda p: p),
    dict(name="explainer", title="Formulation explainer (HTML report)",
         agent="formulation-explainer-agent:formulation-explainer", outputs=["explanations/*.html"],
         provides="explanation", tools=["Read", "Glob", "Write"], max_turns=40,
         prompt="Explain the formulation in {formulation} as an HTML report.", record=None),
    dict(name="connection", title="Data connection", agent="data-connector-agent:data-connector",
         outputs=["connections/*.json"], provides="connection",
         tools=["Read", "Glob", "Grep", "Bash", "Write", "mcp__plugin_data-connector-agent_db-catalog"],
         max_turns=60, prompt="Please connect the data for {formulation}.", record=lambda p: p),
    dict(name="eda", title="EDA investigation", agent="eda-investigation-agent:eda-investigator",
         outputs=["eda/*.json"], provides="eda", tools=["Read", "Glob", "Grep", "Write", "Bash"], max_turns=150,
         prompt="Investigate the data for {formulation} using {connection}.", record=lambda p: p),
    dict(name="modelling", title="Modelling experiments (stage 6)", agent=None, outputs=[REGISTRY],
         provides="registry"),
    dict(name="decision", title="Model decision (lead and four analysts)", agent="decisive-agent:decisive",
         outputs=[f"{REG}/05_selection/decision/decision.json"], provides="decision",
         tools=["Read", "Glob", "Grep", "Write", "Bash", "Agent"], max_turns=60,
         prompt=f'Decide which model to select for the experiments in "{REG}". '
                "The brief is {brief} and the formulation is {formulation}.", record=lambda p: p),
    dict(name="dag", title="Experimentation DAG", agent="experimentation-dag-agent:experimentation-dag",
         # The DAG is built before checkpoint 2; the summary is written last, after your answer.
         outputs=[f"{REG}/06_reports/model_comparison.md"], provides="dag",
         tools=["Read", "Glob", "Write", "Bash"], max_turns=40,
         prompt=f'Build the experimentation DAG for the experiment registry in "{REG}".',
         record=lambda p: os.path.join(os.path.dirname(p), "human_feedback.json")),
]
BY_NAME = {s["name"]: s for s in STAGES}
NAMES = [s["name"] for s in STAGES]
# Which earlier output each input key comes from, so a stage can name its inputs.
SOURCE_OF = {s["provides"]: s for s in STAGES}


# ---------------------------------------------------------------- small helpers

def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def say(text="", end="\n"):
    sys.stdout.write(text + end)
    sys.stdout.flush()


def snapshot(globs):
    out = {}
    for g in globs:
        for p in glob.glob(g):
            if os.path.isfile(p):
                st = os.stat(p)
                out[p] = [st.st_mtime_ns, st.st_size]
    return out


def changed(globs, baseline):
    now_ = snapshot(globs)
    new = [p for p, sig in now_.items() if baseline.get(p) != sig]
    return sorted(new, key=lambda p: now_[p][0])


def newest(globs):
    files = [p for g in globs for p in glob.glob(g) if os.path.isfile(p)]
    return max(files, key=os.path.getmtime) if files else None


def short(value, n=90):
    value = " ".join(str(value).split())
    return value if len(value) <= n else value[: n - 1] + "…"


class Run:
    """One pipeline run: its state file, its stage folders and the claude command line."""

    def __init__(self, args, run_id=None, state=None):
        self.args = args
        self.claude = [args.claude_bin]
        self.extra = list(args.claude_arg or [])
        if args.model:
            self.extra += ["--model", args.model]
        self.run_id = run_id
        self.state = state
        # Chat mode (the /solve skill): answers come only from --answer-file, never from the terminal.
        self.chat = bool(args.chat or args.answer_file)
        self.interactive = sys.stdin.isatty() and not self.chat
        self.answers = []
        if args.answer_file:
            self.answers.append(open(args.answer_file, encoding="utf-8").read().rstrip("\n"))

    # ------------------------------------------------------------ state
    @property
    def dir(self):
        return os.path.join(STATE_DIR, self.run_id)

    def save(self):
        self.state["updated"] = now()
        tmp = os.path.join(self.dir, "state.json.tmp")
        with open(tmp, "w") as f:
            json.dump(self.state, f, indent=2)
        os.replace(tmp, os.path.join(self.dir, "state.json"))

    def stage_rec(self, name):
        return self.state["stages"][name]

    def log(self, name, kind, n, text):
        d = os.path.join(self.dir, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{kind}-{n:02d}.{'md' if kind == 'turn' else 'txt'}"), "w") as f:
            f.write(text)

    # ------------------------------------------------------------ user input
    def ask(self, prompt="you › "):
        """One answer from the user. Empty input is not an answer; EOF or /quit pauses the run."""
        self.state["waiting"] = True
        self.save()
        while True:
            if self.answers:
                line = self.answers.pop(0)
                say(prompt + line.replace("\n", "\n    "))
            elif self.chat:
                raise Paused("Waiting for your answer.", 2)
            elif self.interactive:
                try:
                    lines = [input(prompt)]
                    while lines[-1].endswith("\\"):
                        lines[-1] = lines[-1][:-1]
                        lines.append(input("    … "))
                except EOFError:
                    raise Paused("Paused: no answer given.", 2)
                line = "\n".join(lines)
            else:
                raw = sys.stdin.readline()
                if not raw:
                    raise Paused("Paused: no more input, waiting for your answer.", 2)
                line = raw.rstrip("\n")
                say(prompt + line)
            word = line.strip().lower()
            if word in ("/quit", "/exit", "/pause"):
                raise Paused("Paused at your request.", 2)
            if word == "/status":
                show_status(self)
                continue
            if not line.strip() and self.chat:
                raise Paused("Silence isn't taken as approval. Waiting for your answer.", 2)
            if not line.strip():
                say("    Silence isn't taken as approval. Type your answer, or for example \"no changes, go on\". "
                    "/quit pauses the run.")
                continue
            self.state["waiting"] = False
            return line

    def ask_yes_no(self, question):
        say(question + " [yes/no]")
        while True:
            a = self.ask().strip().lower()
            if a in ("y", "yes"):
                return True
            if a in ("n", "no"):
                return False
            say("    Please answer yes or no.")

    # ------------------------------------------------------------ one agent turn
    def turn(self, stage, msg):
        """Send one message to the stage's session and stream it. Returns the result event, or None."""
        rec = self.stage_rec(stage["name"])
        sid = rec["session_id"]
        session = ["--resume", sid] if rec.get("session_started") else ["--session-id", sid]
        cmd = (self.claude + ["-p", "--output-format", "stream-json", "--verbose", "--agent", stage["agent"],
                              "--max-turns", str(stage["max_turns"]), "--allowedTools", *stage["tools"]]
               + self.extra + session + ["--", msg])
        n = rec["turns"] + 1
        raw_path = os.path.join(self.dir, stage["name"], f"turn-{n:02d}.jsonl")
        os.makedirs(os.path.dirname(raw_path), exist_ok=True)
        result = None
        with open(raw_path, "w") as raw, open(os.path.join(self.dir, stage["name"], "stderr.txt"), "a") as err:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL, text=True)
            try:
                for line in proc.stdout:
                    raw.write(line)
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("type") == "system" and ev.get("subtype") == "init" and not rec.get("session_started"):
                        rec["session_started"] = True
                        self.save()
                    elif ev.get("type") == "assistant":
                        for c in ev.get("message", {}).get("content", []):
                            if c.get("type") == "tool_use":
                                say("    · " + describe_tool(c.get("name", ""), c.get("input") or {}))
                    elif ev.get("type") == "result":
                        result = ev
                proc.wait()
            except KeyboardInterrupt:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise
        rec["turns"] = n
        if result:
            rec["cost_usd"] = round(rec.get("cost_usd", 0) + (result.get("total_cost_usd") or 0), 4)
            self.log(stage["name"], "turn", n, result.get("result") or "")
        return result

    # ------------------------------------------------------------ a whole agent stage
    def run_agent_stage(self, stage):
        name = stage["name"]
        rec = self.stage_rec(name)
        if rec["status"] == PENDING:
            inputs = self.resolve_inputs(stage)
            msg = stage["prompt"].format(problem=self.state.get("problem") or "", **inputs)
            if not msg.strip():
                return self.block(rec, "the screening stage needs the problem statement. Start the run with "
                                       "ds-pipeline --new \"<problem statement>\"")
            rec.update(status=RECEIVED, started=now(), inputs=inputs, session_id=str(uuid.uuid4()),
                       baseline=snapshot(stage["outputs"]))
            say(f"    Input: {', '.join(inputs.values()) if inputs else 'your problem statement'}")
        elif rec.get("in_flight"):
            msg = rec["in_flight"]
            if rec["turns"] > 0 or rec.get("session_started"):
                msg = "(Sent again: the previous turn was interrupted.) " + msg
            say("    Resuming the interrupted turn.")
        elif rec.get("pending_question"):
            say(self.agent_label(stage) + "\n" + rec["pending_question"].rstrip() + "\n")
            msg = self.ask()
            rec["pending_question"] = None
            rec["replies"] += 1
            self.log(name, "user", rec["replies"], msg)
        else:
            msg = CONTINUE

        retries = auto_continues = fixes = 0
        while True:
            rec["in_flight"] = msg
            if rec["status"] not in (RECEIVED,):
                rec["status"] = WORKING
            self.save()
            say(f"    … {stage['title']} is working")
            result = self.turn(stage, msg)
            rec["in_flight"] = None
            if result is None or (result.get("is_error") and result.get("subtype") != "error_max_turns"):
                retries += 1
                why = "no result" if result is None else result.get("subtype") or "error"
                if retries <= 2 and rec.get("session_started"):
                    say(f"    The session ended without an answer ({why}); retrying ({retries} of 2).")
                    msg = CONTINUE
                    continue
                if retries <= 2:
                    say(f"    The session didn't start ({why}); retrying ({retries} of 2).")
                    continue
                rec["status"] = BLOCKED
                rec["blocked_reason"] = f"the agent failed twice ({why}); see {self.dir}/{name}/stderr.txt"
                self.save()
                raise Paused(f"Blocked: {rec['blocked_reason']}. Fix it and run ds-pipeline to retry.", 3)
            if result.get("subtype") == "error_max_turns":
                auto_continues += 1
                if auto_continues <= 5:
                    say("    (The agent used its tool-call budget for this message; continuing.)")
                    msg = CONTINUE
                    continue
            text = result.get("result") or ""
            new = changed(stage["outputs"], rec["baseline"])
            marker = MARK1 if MARK1 in text else MARK2 if MARK2 in text else None
            if new and not marker:
                problems = check_output(stage, new[-1])
                if problems["fatal"] and fixes < 2:
                    fixes += 1
                    say(f"    The saved file has a problem: {problems['fatal']}. Asking the agent to fix it.")
                    msg = f"The file you saved, {new[-1]}, {problems['fatal']}. Please fix it and save it again."
                    continue
                if text.strip():
                    say(self.agent_label(stage) + "\n" + text.rstrip() + "\n")
                rec.update(status=FINALIZED, finished=now(), outputs=new, output=new[-1],
                           warnings=problems["warnings"] + ([problems["fatal"]] if problems["fatal"] else []))
                self.save()
                for w in rec["warnings"]:
                    say(f"    ⚠ {w}")
                say(f"    ✔ Saved {new[-1]}" + (f"  (${rec['cost_usd']:.2f})" if rec.get("cost_usd") else ""))
                return
            rec["status"] = AWAIT_CP1 if marker == MARK1 else AWAIT_CP2 if marker == MARK2 else AWAIT_REPLY
            rec["pending_question"] = text
            self.save()
            say(self.agent_label(stage, marker) + "\n" + text.rstrip() + "\n")
            msg = self.ask()
            rec["pending_question"] = None
            rec["replies"] += 1
            self.log(name, "user", rec["replies"], msg)

    def agent_label(self, stage, marker=None):
        tag = {MARK1: " · checkpoint 1 of 2", MARK2: " · checkpoint 2 of 2"}.get(marker, "")
        return f"\n  ┌ {stage['title']}{tag}"

    def resolve_inputs(self, stage):
        needed = sorted(set(k for k in SOURCE_OF if "{" + k + "}" in stage.get("prompt", "")))
        inputs = {}
        for key in needed:
            src = SOURCE_OF[key]
            out = self.stage_rec(src["name"]).get("output") or newest(src["outputs"])
            if not out:
                rec = self.stage_rec(stage["name"])
                rec["status"] = BLOCKED
                rec["blocked_reason"] = f"no {key} found ({', '.join(src['outputs'])})"
                self.save()
                raise Paused(f"Blocked: {stage['title']} needs a {key}, and none was found "
                             f"in {', '.join(src['outputs'])}.", 3)
            inputs[key] = out
            src_rec = self.stage_rec(src["name"])
            if src_rec["status"] == FINALIZED:
                src_rec["status"] = HANDED_OFF
        return inputs

    # ------------------------------------------------------------ stage 6 and the finalize step
    def run_modelling(self, stage):
        rec = self.stage_rec(stage["name"])
        rec["started"] = rec.get("started") or now()
        if os.path.exists(REGISTRY):
            runs = sum(1 for line in open(REGISTRY) if line.strip())
            plan = os.path.join(REG, "01_plan", "modelling_plan.json")
            about = ""
            if os.path.exists(plan):
                try:
                    p = json.load(open(plan))
                    about = f", planned from {p.get('formulation') or p.get('formulation_file') or 'an earlier formulation'}"
                except ValueError:
                    pass
            ok = self.ask_yes_no(f"    An experiment registry exists in \"{REG}\" ({runs} runs{about}). "
                                 "Choose the model from it?")
            if not ok:
                return self.block(rec, "you chose not to use the existing experiment registry. Replace it with "
                                       "this problem's experiments, then run ds-pipeline")
        elif os.path.exists(STAND_IN):
            ok = self.ask_yes_no("    No experiment registry yet. Stage 6, the ML Solution Agent, isn't built; "
                                 f"this folder has the grocery example's stand-in, {STAND_IN}. Run it now "
                                 "(about 25 seconds)?")
            if not ok:
                return self.block(rec, "stage 6 has no experiments yet")
            if subprocess.call([sys.executable, STAND_IN]) != 0 or not os.path.exists(REGISTRY):
                return self.block(rec, f"{STAND_IN} failed")
        else:
            return self.block(rec, "stage 6, the ML Solution Agent, isn't built yet. Put this problem's experiment "
                                   f"registry in \"{REG}/\" as the registry contract describes "
                                   "(experimentation-dag-agent/reference/registry-contract.md), then run ds-pipeline")
        rec.update(status=FINALIZED, finished=now(), output=REGISTRY, outputs=[REGISTRY])
        self.save()
        say(f"    ✔ Using {REGISTRY}")

    def finalize_selection(self):
        """After the decision: refit and record the selection, when stage 6's script can do it."""
        sel = os.path.join(REG, "05_selection", "selection.json")
        dec = self.stage_rec("decision").get("output")
        if not dec or (os.path.exists(sel) and os.path.getmtime(sel) >= os.path.getmtime(dec)):
            return
        if os.path.exists(STAND_IN):
            say(f"    Finalizing the decision with {STAND_IN} --finalize (refit, one test-set score)")
            if subprocess.call([sys.executable, STAND_IN, "--finalize"]) != 0:
                say("    ⚠ --finalize failed; the DAG will show the selection as not recorded.")
        else:
            say("    ⚠ No stage 6 script to finalize the decision, so selection.json isn't written; "
                "the DAG will show the selection as not recorded.")

    def block(self, rec, reason):
        rec["status"] = BLOCKED
        rec["blocked_reason"] = reason
        self.save()
        raise Paused(f"Blocked: {reason}.", 3)

    # ------------------------------------------------------------ the whole run
    def go(self):
        order = [n for n in NAMES if n not in self.state["skip"]]
        until = self.state.get("until")
        for name in NAMES:
            stage = BY_NAME[name]
            rec = self.stage_rec(name)
            if rec["status"] in DONE:
                continue
            idx = order.index(name) + 1 if name in order else 0
            say(f"\n━━ {idx}/{len(order)} · {stage['title']} " + "━" * max(3, 50 - len(stage["title"])))
            if rec["status"] == BLOCKED:  # retry: restart a stage that never started, else continue its session
                rec["status"] = WORKING if rec.get("session_started") else PENDING
            rec.pop("blocked_reason", None)
            if stage["agent"]:
                self.run_agent_stage(stage)
            else:
                self.run_modelling(stage)
            if name == "decision":
                self.finalize_selection()
            if until and name == until:
                say(f"\nStopped after {stage['title']}, as asked (--until {until}). Run ds-pipeline to go on.")
                self.state["until"] = None
                self.save()
                return 0
        for name in NAMES:
            if self.stage_rec(name)["status"] == FINALIZED:
                self.stage_rec(name)["status"] = HANDED_OFF
        self.state["finished"] = now()
        self.save()
        say("\n━━ Pipeline complete ━━")
        show_status(self)
        return 0


def describe_tool(name, inp):
    if name in ("Write", "Read", "Edit"):
        return f"{name} {os.path.relpath(inp.get('file_path', ''))}" if inp.get("file_path") else name
    if name == "Bash":
        return "Bash " + short(inp.get("command", ""), 80)
    if name in ("Glob", "Grep"):
        return f"{name} {inp.get('pattern', '')}"
    if name in ("Agent", "Task"):
        return f"Agent {inp.get('subagent_type', '')}: {short(inp.get('description', ''), 60)}"
    return short(name.replace("mcp__", "MCP "), 60)


def check_output(stage, path):
    """The orchestrator's gate on a saved output: fatal problems go back to the agent; warnings are recorded."""
    fatal, warnings = None, []
    if path.endswith(".json"):
        try:
            json.load(open(path))
        except ValueError as e:
            return {"fatal": f"isn't valid JSON ({e})", "warnings": []}
    if stage["name"] == "eda" and not os.path.exists(path[:-5] + ".html"):
        warnings.append(f"the EDA report {path[:-5]}.html is missing")
    if stage.get("record"):
        rec_path = stage["record"](path)
        try:
            hf = json_record(rec_path) if os.path.exists(rec_path) else None
        except ValueError:
            hf = None
        if not hf:
            warnings.append(f"no human_feedback record in {rec_path}")
        else:
            for cp in ("checkpoint_1", "checkpoint_2"):
                st = (hf.get(cp) or {}).get("status")
                if st != "completed":
                    warnings.append(f"{rec_path}: human_feedback.{cp}.status is {st!r}, not 'completed'")
    return {"fatal": fatal, "warnings": warnings}


def show_status(run):
    s = run.state
    say(f"Run {run.run_id} in {os.getcwd()}" + (f" · problem: {short(s['problem'], 70)}" if s.get("problem") else ""))
    total = 0.0
    for name in NAMES:
        r = s["stages"][name]
        total += r.get("cost_usd", 0) or 0
        line = f"  {name:<12} {r['status']:<22}"
        if r.get("output"):
            line += f" {r['output']}"
        elif r.get("blocked_reason"):
            line += f" {short(r['blocked_reason'], 80)}"
        elif r.get("pending_question"):
            line += f" asks: {short(r['pending_question'].strip().splitlines()[-1], 70)}"
        if r.get("cost_usd"):
            line += f"  (${r['cost_usd']:.2f})"
        say(line)
    if total:
        say(f"  Agent cost so far: ${total:.2f} at API list prices")
    eda = s["stages"]["eda"].get("output")
    dag = s["stages"]["dag"].get("output")
    reports = [p for p in (s["stages"]["explainer"].get("output"), eda and eda[:-5] + ".html",
                           dag and os.path.join(os.path.dirname(dag), "experimentation_dag.html"))
               if p and os.path.exists(p)]
    if reports:
        say("  Reports to open: " + ", ".join(reports))


def preflight(args, stages):
    """Every agent this run needs must be an enabled plugin, unless the caller loads plugins itself."""
    if args.no_preflight or any(a == "--plugin-dir" for a in (args.claude_arg or [])):
        return
    try:
        out = subprocess.run([args.claude_bin, "plugin", "list", "--json"], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=120).stdout
        d = json.loads(out)
        items = d if isinstance(d, list) else d.get("installed", [])
        enabled = {i["id"].split("@")[0] for i in items if i.get("enabled")}
    except (OSError, ValueError, subprocess.SubprocessError):
        return
    missing = sorted({BY_NAME[n]["agent"].split(":")[0] for n in stages if BY_NAME[n]["agent"]} - enabled)
    if missing:
        raise Paused("These plugins aren't installed or enabled: " + ", ".join(missing) +
                     ". Run the installer (install.sh) first.", 1)


def new_state(args, run_id):
    stages = {n: {"status": PENDING, "session_id": None, "turns": 0, "replies": 0, "cost_usd": 0} for n in NAMES}
    skip = set(args.skip or [])
    if args.start_from:
        skip |= set(NAMES[: NAMES.index(args.start_from)])
    for n in skip:
        stages[n]["status"] = SKIPPED
    return {"version": VERSION, "run_id": run_id, "problem": args.problem, "folder": os.getcwd(),
            "started": now(), "updated": now(), "until": args.until, "skip": sorted(skip), "stages": stages}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ds-pipeline", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("problem", nargs="?", help="the problem statement, in your own words (starts a run)")
    ap.add_argument("--new", action="store_true", help="start a new run even if one is in progress here")
    ap.add_argument("--status", action="store_true", help="show the run's state and exit")
    ap.add_argument("--from", dest="start_from", choices=NAMES, help="start at this stage, using the newest earlier outputs")
    ap.add_argument("--until", choices=NAMES, help="stop after this stage")
    ap.add_argument("--skip", action="append", choices=NAMES, help="skip a stage (repeatable), e.g. --skip explainer")
    ap.add_argument("--model", help="model for every agent, e.g. opus or sonnet")
    ap.add_argument("--claude-bin", default=os.environ.get("DS_PIPELINE_CLAUDE", "claude"), help=argparse.SUPPRESS)
    ap.add_argument("--claude-arg", action="append", help="extra argument for every claude call (repeatable)")
    ap.add_argument("--chat", action="store_true",
                    help="never read the terminal: pause (exit 2) at each question (used by the /solve skill)")
    ap.add_argument("--answer-file", help="a file holding your answer to the waiting question; implies --chat")
    ap.add_argument("--no-preflight", action="store_true", help="don't check that the plugins are installed")
    ap.add_argument("--version", action="version", version=f"ds-pipeline {VERSION}")
    args = ap.parse_args(argv)

    current = os.path.join(STATE_DIR, "current")
    run_id = open(current).read().strip() if os.path.exists(current) else None
    state = None
    if run_id and os.path.exists(os.path.join(STATE_DIR, run_id, "state.json")):
        state = json.load(open(os.path.join(STATE_DIR, run_id, "state.json")))

    if args.status:
        if not state:
            say("No pipeline run in this folder. Start one: ds-pipeline \"<problem statement>\"")
            return 0
        show_status(Run(args, run_id, state))
        return 0

    fresh = args.new or not state or (state.get("finished") and (args.problem or args.start_from))
    if state and not fresh and (args.problem or args.start_from) and not state.get("finished"):
        say(f"A run is in progress here ({run_id}). Run ds-pipeline with no problem to resume it, "
            "or add --new to start another (the old run's record is kept).")
        return 1
    if fresh:
        if not args.problem and not args.start_from:
            ap.print_usage()
            say("Give the problem statement to start: ds-pipeline \"Our delivery times got worse\"")
            return 1
        run_id = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        os.makedirs(os.path.join(STATE_DIR, run_id), exist_ok=True)
        state = new_state(args, run_id)
        with open(current, "w") as f:
            f.write(run_id)
    elif state.get("finished"):
        run = Run(args, run_id, state)
        show_status(run)
        say("This run is complete. Start another with: ds-pipeline --new \"<problem statement>\"")
        return 0
    elif args.until:
        state["until"] = args.until

    if args.answer_file and (fresh or not state.get("waiting")):
        say("No question is waiting for an answer in this run, so the answer wasn't used.")
        return 1
    run = Run(args, run_id, state)
    lock = os.path.join(run.dir, "lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError:
        pid = open(lock).read().strip()
        try:
            os.kill(int(pid), 0)
            say(f"Another ds-pipeline (pid {pid}) is running this run. Wait for it, or stop it first.")
            return 1
        except (ValueError, ProcessLookupError, PermissionError):
            with open(lock, "w") as f:
                f.write(str(os.getpid()))
    try:
        todo = [n for n in NAMES if state["stages"][n]["status"] not in DONE]
        preflight(args, todo)
        run.save()
        if fresh:
            say(f"Pipeline run {run_id} in {os.getcwd()}")
            if not run.chat:
                say("The agents will ask you questions here. Type your answer and press Enter (end a line with \\ "
                    "to continue it). /status shows progress; /quit pauses, and ds-pipeline resumes.")
        else:
            say(f"Resuming run {run_id}.")
        return run.go()
    except Paused as p:
        say(f"\n{p}")
        if p.code in (2, 3) and not run.chat:
            say("Your answers so far are saved. Run ds-pipeline in this folder to carry on.")
        return p.code
    except KeyboardInterrupt:
        run.save()
        say("\nInterrupted. Everything so far is saved; run ds-pipeline in this folder to carry on.")
        return 130
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
