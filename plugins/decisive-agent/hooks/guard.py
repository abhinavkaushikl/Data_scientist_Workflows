#!/usr/bin/env python3
"""Guard for the Decisive Agent and its four analysts.

It acts only when the hook input's agent_type names one of this plugin's agents (as the session agent or a
subagent), or when started with --force (the /decisive-agent:decide skill's own hooks, where the session acts as
the lead). Everywhere else it exits silently. Each agent gets an allowlist:

  decisive (the lead)
    Read, Glob, Grep: the project and this plugin, except the example data and its answer key; and no result
      (03_experiments/, 04_models/, 05_selection/, 06_reports/) before criteria.json exists.
    Agent: only the four analysts. The performance, robustness and operations analysts only once evidence.json
      exists. The criteria analyst's prompt may carry no run id or result-like number.
    Bash: evidence.py [--root R] [--summary | --check-criteria | --check-decision | --audit <decision folder file>],
      ls and pwd. Write: only decision.json and decision.md in <root>/05_selection/decision/.
  criteria-analyst
    Read, Glob, Grep: only briefs/, formulations/, <root>/01_plan/, its own criteria.json and this plugin.
    Bash: evidence.py [--root R] --check-criteria, ls and pwd. Write: only <root>/05_selection/decision/criteria.json.
  performance-analyst, robustness-analyst, operations-analyst
    Read, Glob, Grep: the project and this plugin, except the example data, the other analysts' assessments and
      the lead's decision. Bash: evidence.py [--root R] [--summary | --audit <its own assessment>], ls and pwd.
    Write: only <root>/05_selection/decision/assessments/<its name>.json.
  Everyone: no Edit, MultiEdit, NotebookEdit, web or MCP tools, no secrets files, nothing outside the project but
  this plugin, and no pipes, redirects, chains or substitutions in Bash. Only the lead may start subagents.

An experimentation root is a folder holding 01_plan/ or 03_experiments/. Paths are compared by name and after
resolving symlinks, so a file reached by two names gets one decision.
"""
import json
import os
import re
import shlex
import sys

PLUGIN = "decisive-agent"
ROLES = {"decisive": "lead", "criteria-analyst": "criteria", "performance-analyst": "performance",
         "robustness-analyst": "robustness", "operations-analyst": "operations"}
ANALYSTS = ("performance", "robustness", "operations")
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
EVIDENCE = os.path.join(PLUGIN_ROOT, "scripts", "evidence.py")
DECISION = ("05_selection", "decision")
RESULT_DIRS = ("03_experiments", "04_models", "05_selection", "06_reports")
HIDDEN = ("data", "eda", "results")
HIDDEN_FILES = ("scripts/build_grocery_db.py",)
SECRET = re.compile(r"(?:^|/)(?:\.env(?:\.[\w-]+)?|\.netrc|\.pgpass|credentials(?:\.json)?|id_rsa\w*|[^/]+\.pem|[^/]+\.key)$")
PUNCT = {";", "&", "&&", "|", "||", ">", ">>", "<", "<<", "(", ")", "&>", ">&", "|&", ";;"}


def out(decision, reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": "Decisive Agent guard: " + reason}}))


def role_of(agent_type, force):
    a = str(agent_type or "").lower()
    prefix, _, name = a.rpartition(":")
    if name in ROLES and prefix in ("", PLUGIN):
        return ROLES[name]
    return "lead" if force else None


def project_root(cwd):
    cwd = os.path.normpath(cwd)
    top = os.environ.get("CLAUDE_PROJECT_DIR")
    if top:
        top = os.path.normpath(top)
        if cwd == top or cwd.startswith(top.rstrip("/") + "/"):
            return top
    return cwd


def resolve(path, cwd):
    p = str(path).replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN_ROOT).replace("$CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(p)))


def inside(path, root):
    pairs = ((path, root), (os.path.realpath(path), os.path.realpath(root)))
    return any(p == r or p.startswith(r.rstrip("/") + "/") for p, r in pairs)


def rels_to(path, root):
    pairs = ((path, root), (os.path.realpath(path), os.path.realpath(root)))
    return {os.path.relpath(p, r) for p, r in pairs if p == r or p.startswith(r.rstrip("/") + "/")}


def is_exp_root(d):
    return any(os.path.isdir(os.path.join(d, s)) for s in ("01_plan", "03_experiments"))


def exp_root_of(path, proj):
    """The experimentation root that path lies in (or is), or None."""
    cur = path
    while inside(cur, proj):
        if os.path.isdir(cur) and is_exp_root(cur):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def exp_roots(proj):
    try:
        kids = [os.path.join(proj, k) for k in os.listdir(proj)]
    except OSError:
        kids = []
    return [d for d in [proj] + kids if os.path.isdir(d) and is_exp_root(d)]


def checkpoint_done(root, cp):
    """True if <root>/05_selection/decision/human_feedback.json records checkpoint `cp` as answered by the user."""
    try:
        with open(os.path.join(decision_dir(root), "human_feedback.json")) as fh:
            return (json.load(fh).get(cp) or {}).get("status") == "completed"
    except (OSError, ValueError, AttributeError):
        return False


def decision_dir(root):
    return os.path.join(root, *DECISION)


def result_area(path, proj):
    """(root, sub) if path is inside one of a root's result folders, else (None, None)."""
    root = exp_root_of(path, proj)
    if root is None:
        return None, None
    for rel in rels_to(path, root):
        top = rel.split(os.sep)[0]
        if top in RESULT_DIRS:
            return root, rel
    return root, None


def base_check(p, path, proj):
    if SECRET.search(p):
        return "deny", f"'{path}' looks like a secrets file; the decisive agents never read those."
    if inside(p, PLUGIN_ROOT):
        return "plugin"
    if not inside(p, proj):
        return "deny", f"'{path}' is outside the project."
    if any(rel.split(os.sep)[0] in HIDDEN or rel in HIDDEN_FILES for rel in rels_to(p, proj)):
        return "deny", (f"'{path}' is not an input of the decision. It rests on the agreed brief and formulation, the "
                        "modelling plan and the experiment registry only.")
    return None


def read_check(role, path, cwd, proj):
    p = resolve(path, cwd)
    b = base_check(p, path, proj)
    if b == "plugin":
        return None
    if b:
        return b
    root, rel = result_area(p, proj)
    if root is not None and os.path.realpath(p) == os.path.realpath(os.path.join(decision_dir(root), "human_feedback.json")):
        return None                       # the user's own input, given before any result: every agent may read it
    if role == "criteria":
        ok = any(inside(p, os.path.join(proj, d)) for d in ("briefs", "formulations"))
        ok = ok or (root is not None and (any(r.split(os.sep)[0] == "01_plan" for r in rels_to(p, root)) or
                                          os.path.realpath(p) == os.path.realpath(os.path.join(decision_dir(root), "criteria.json"))))
        if not ok:
            return "deny", (f"'{path}': the criteria analyst reads only briefs/, formulations/, the modelling plan "
                            "(<root>/01_plan/), the user's human_feedback.json, its own criteria.json and this plugin. "
                            "The criteria are fixed before any result is read.")
        return None
    if role == "lead" and rel is not None and not os.path.exists(os.path.join(decision_dir(root), "criteria.json")):
        return "deny", (f"'{path}' holds results, and criteria.json doesn't exist yet. Start "
                        "decisive-agent:criteria-analyst first: the criteria are fixed before any result is read.")
    if role in ANALYSTS and rel is not None:
        parts = rel.split(os.sep)
        if parts[:3] == list(DECISION) + ["assessments"] and len(parts) > 3 and parts[3] != f"{role}.json":
            return "deny", "the three assessments are independent: don't read another analyst's."
        if parts[:2] == list(DECISION) and len(parts) == 3 and parts[2] in ("decision.json", "decision.md"):
            return "deny", "the lead's decision comes after your assessment; don't read it."
    return None


def glob_check(role, tin, cwd, proj):
    base = resolve(tin.get("path") or cwd, cwd)
    pat = str(tin.get("pattern") or "")
    if tool_grep(tin):
        target = base
    else:
        fixed = re.split(r"[*?\[{]", pat, maxsplit=1)[0]
        target = resolve(os.path.join(base, os.path.dirname(fixed) if fixed and not fixed.endswith("/") else fixed), cwd)
    r = read_check(role, target, cwd, proj)
    if r:
        return r
    text = pat + " " + str(tin.get("glob") or "")
    if any(re.search(rf"(?:^|[\s/*]){h}/", text) for h in HIDDEN) or "build_grocery_db" in text:
        return "deny", "that pattern reaches the example data or its answer key, which the decision doesn't use."
    if role == "lead" and any(d in text for d in RESULT_DIRS) and not all(
            os.path.exists(os.path.join(decision_dir(r), "criteria.json")) for r in exp_roots(proj)):
        return "deny", "results are read only after criteria.json exists. Start decisive-agent:criteria-analyst first."
    return None


def tool_grep(tin):
    return tin.get("_tool") == "Grep"


def bash_check(role, cmd, cwd, proj):
    modes = {"lead": "[--summary | --check-criteria | --check-decision | --audit <file in 05_selection/decision/>]",
             "criteria": "--check-criteria"}.get(role, f"[--summary | --audit <root>/05_selection/decision/assessments/{role}.json]")
    usage = f"you may run only `python3 \"{EVIDENCE}\" --root \"<root>\" {modes}`, `ls` and `pwd`, one command at a time"
    if "`" in cmd or "$(" in cmd or "\n" in cmd.strip():
        return "deny", f"command substitution and multi-line commands are not allowed: {usage}."
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        toks = list(lex)
    except ValueError:
        return "deny", f"the command could not be parsed: {usage}."
    if any(t in PUNCT or (t and set(t) <= set(";&|<>()")) for t in toks):
        return "deny", f"pipes, redirects and command chains are not allowed: {usage}."
    if not toks:
        return None
    name = os.path.basename(toks[0])
    if name in ("ls", "pwd"):
        for t in toks[1:]:
            if t.startswith("-"):
                continue
            p = resolve(t, cwd)
            if role == "criteria" and (os.path.realpath(p) == os.path.realpath(proj) or
                                       (os.path.isdir(p) and is_exp_root(p))):
                continue                    # listing the project or a root shows only folder names
            r = read_check(role, t, cwd, proj)
            if r:
                return r
        return None
    if name not in ("python3", "python") or len(toks) < 2 or toks[1].startswith("-"):
        return "deny", f"`{name}` is not allowed: {usage}."
    if os.path.realpath(resolve(toks[1], cwd)) != os.path.realpath(EVIDENCE):
        return "deny", f"'{toks[1]}' is not this plugin's evidence script: {usage}."
    args, i, mode = toks[2:], 0, None
    while i < len(args):
        a = args[i]
        if a in ("-h", "--help"):
            i += 1
            continue
        if a in ("--summary", "--check-criteria", "--check-decision"):
            if mode:
                return "deny", f"one mode at a time: {usage}."
            mode = a
            i += 1
            continue
        if a not in ("--root", "--audit") or i + 1 >= len(args):
            return "deny", f"'{a}' is not an allowed option: {usage}."
        val = resolve(args[i + 1], cwd)
        if not inside(val, proj):
            return "deny", f"'{args[i + 1]}' is outside the project."
        if a == "--audit":
            if mode:
                return "deny", f"one mode at a time: {usage}."
            mode = a
            root = exp_root_of(val, proj)
            rel = next(iter(rels_to(val, root)), "") if root else ""
            parts = rel.split(os.sep)
            if role == "lead" and parts[:2] != list(DECISION):
                return "deny", f"--audit takes a file in <root>/05_selection/decision/: {usage}."
            if role in ANALYSTS and parts != list(DECISION) + ["assessments", f"{role}.json"]:
                return "deny", f"audit only your own assessment: {usage}."
        i += 2
    allowed = {"lead": (None, "--summary", "--check-criteria", "--check-decision", "--audit"),
               "criteria": ("--check-criteria",)}.get(role, ("--summary", "--audit"))
    if mode not in allowed:
        return "deny", f"that mode is not yours: {usage}."
    return None


def write_check(role, path, cwd, proj):
    p = resolve(path, cwd)
    if not inside(p, proj):
        return "deny", "writes outside the project are not allowed."
    root = exp_root_of(p, proj)
    rel = next(iter(rels_to(p, root)), "") if root else ""
    parts = rel.split(os.sep)
    own = {"lead": [list(DECISION) + ["decision.json"], list(DECISION) + ["decision.md"], list(DECISION) + ["human_feedback.json"]],
           "criteria": [list(DECISION) + ["criteria.json"]]}.get(role, [list(DECISION) + ["assessments", f"{role}.json"]])
    if parts in own:
        if role == "lead" and parts[-1] in ("decision.json", "decision.md") and not checkpoint_done(root, "checkpoint_2"):
            return "deny", ("the decision is written only after checkpoint 2: show the user your summary, ask the checkpoint 2 "
                            "question, and record their answer in human_feedback.json (checkpoint_2.status \"completed\") first.")
        return None
    names = ", ".join("<root>/" + "/".join(o) for o in own)
    if parts[:2] == list(DECISION) and parts[-1] == "evidence.json":
        return "deny", "evidence.json is written only by evidence.py. Run it."
    return "deny", f"you may write only {names}."


def agent_check(tin, cwd, proj):
    want = str(tin.get("subagent_type") or "").lower()
    prefix, _, name = want.rpartition(":")
    if name not in ROLES or name == "decisive" or prefix not in ("", PLUGIN):
        return "deny", ("the lead starts only decisive-agent:criteria-analyst, decisive-agent:performance-analyst, "
                        "decisive-agent:robustness-analyst and decisive-agent:operations-analyst.")
    if ROLES[name] in ANALYSTS and not any(os.path.exists(os.path.join(decision_dir(r), "evidence.json")) for r in exp_roots(proj)):
        return "deny", "compute the evidence first: run evidence.py after the criteria analyst has written criteria.json."
    if name == "criteria-analyst":
        if not any(checkpoint_done(r, "checkpoint_1") for r in exp_roots(proj)):
            return "deny", ("ask the user the checkpoint 1 question first, and record their answer in "
                            "<root>/05_selection/decision/human_feedback.json (checkpoint_1.status \"completed\"): the criteria "
                            "analyst reads it, so the user's input shapes the criteria before any result is read.")
        prompt = str(tin.get("prompt") or "")
        if re.search(r"\bEXP_\d+", prompt) or re.search(r"\b0\.\d{3,}", prompt):
            return "deny", "the criteria analyst's prompt may not carry run ids or results: it fixes the criteria blind."
    return None


def decide(inp, role):
    tool = inp.get("tool_name") or ""
    tin = dict(inp.get("tool_input") or {})
    cwd = inp.get("cwd") or os.getcwd()
    proj = project_root(cwd)
    if tool in ("Edit", "MultiEdit", "NotebookEdit"):
        return "deny", f"{tool} is not used: each file is written whole, with Write, by its one author."
    if tool.startswith("mcp__") or tool in ("WebFetch", "WebSearch"):
        return "deny", "the decision rests only on local files."
    if tool in ("Agent", "Task"):
        if role != "lead":
            return "deny", "only the lead starts subagents."
        return agent_check(tin, cwd, proj)
    if tool == "Write":
        return write_check(role, tin.get("file_path") or "", cwd, proj)
    if tool == "Read":
        return read_check(role, tin.get("file_path") or "", cwd, proj)
    if tool in ("Glob", "Grep"):
        tin["_tool"] = tool
        return glob_check(role, tin, cwd, proj)
    if tool == "Bash":
        return bash_check(role, str(tin.get("command") or ""), cwd, proj)
    return None


def main():
    force = "--force" in sys.argv
    try:
        inp = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    role = role_of(inp.get("agent_type"), force)
    if role is None or inp.get("hook_event_name") not in (None, "PreToolUse"):
        return 0
    res = decide(inp, role)
    if res:
        out(*res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
