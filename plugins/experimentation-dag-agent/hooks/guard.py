#!/usr/bin/env python3
"""Guard for the Experimentation DAG agent.

It acts only:
  - when the running agent is experimentation-dag-agent:experimentation-dag (the hook input's agent_type
    names it, as the session agent or a subagent), or
  - when started with --force (the /experimentation-dag-agent:dag skill's own hooks).
Everywhere else it exits silently.

The agent reads the experiment registry, runs build_dag.py and writes one summary, so the guard is an allowlist:
  - Bash: `python3 <this plugin>/scripts/build_dag.py [--root R] [--digest [--family F[,F...]] | --audit MD]`, `ls` and
    `pwd`. Nothing else,
    and no pipes, redirects, chains or substitutions.
  - Write: only <experimentation root>/06_reports/model_comparison.md. The DAG JSON and HTML come from the
    builder alone. An experimentation root is a folder holding 01_plan/ or 03_experiments/.
  - Edit, MultiEdit, NotebookEdit: never.
  - Read, Glob, Grep: inside the project and this plugin, except the example data and its answer key
    (data/, eda/, results/, scripts/build_grocery_db.py) and secrets files.
Paths are compared after resolving symlinks, so one file reached by two names (on macOS /var is /private/var)
gets one decision.
"""
import json
import os
import re
import shlex
import sys

AGENT = "experimentation-dag"
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BUILDER = os.path.join(PLUGIN_ROOT, "scripts", "build_dag.py")
SUMMARY = "model_comparison.md"
FEEDBACK = "human_feedback.json"                           # the agent's record of the two human feedback checkpoints
HIDDEN = ("data", "eda", "results")                      # project folders the agent never needs
HIDDEN_FILES = ("scripts/build_grocery_db.py",)           # the example database's answer key
SECRET = re.compile(r"(?:^|/)(?:\.env(?:\.[\w-]+)?|\.netrc|\.pgpass|credentials(?:\.json)?|id_rsa\w*|[^/]+\.pem|[^/]+\.key)$")
PUNCT = {";", "&", "&&", "|", "||", ">", ">>", "<", "<<", "(", ")", "&>", ">&", "|&", ";;"}


def out(decision, reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": "Experimentation DAG guard: " + reason}}))


def project_root(cwd):
    """CLAUDE_PROJECT_DIR when the shell is inside it (the hook's cwd follows `cd`), else cwd."""
    cwd = os.path.normpath(cwd)
    top = os.environ.get("CLAUDE_PROJECT_DIR")
    if top:
        top = os.path.normpath(top)
        if cwd == top or cwd.startswith(top.rstrip("/") + "/"):
            return top
    return cwd


def resolve(path, cwd):
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(str(path))))


def inside(path, root):
    """True if path is root or below it, by name or after resolving symlinks."""
    pairs = ((path, root), (os.path.realpath(path), os.path.realpath(root)))
    return any(p == r or p.startswith(r.rstrip("/") + "/") for p, r in pairs)


def rels_to(path, root):
    """path relative to root, by name and after resolving symlinks, for each way it lies below root."""
    pairs = ((path, root), (os.path.realpath(path), os.path.realpath(root)))
    return {os.path.relpath(p, r) for p, r in pairs if p == r or p.startswith(r.rstrip("/") + "/")}


def exp_root_of_summary(path):
    """The experimentation root if path is <root>/06_reports/model_comparison.md, else None."""
    if os.path.basename(path) != SUMMARY or os.path.basename(os.path.dirname(path)) != "06_reports":
        return None
    root = os.path.dirname(os.path.dirname(path))
    return root if any(os.path.isdir(os.path.join(root, d)) for d in ("01_plan", "03_experiments")) else None


def read_check(path, cwd, proj):
    p = resolve(path, cwd)
    if SECRET.search(p):
        return "deny", f"'{path}' looks like a secrets file; the DAG agent never reads those."
    if inside(p, PLUGIN_ROOT):
        return None
    if not inside(p, proj):
        return "deny", f"'{path}' is outside the project. Read only the experimentation folder and this plugin ({PLUGIN_ROOT})."
    if any(rel.split(os.sep)[0] in HIDDEN or rel in HIDDEN_FILES for rel in rels_to(p, proj)):
        return "deny", (f"'{path}' is not an input of the DAG agent. It draws the DAG only from the experiment "
                        "registry (the modelling plan, registry.jsonl, its run folders and selection.json).")
    return None


def bash_check(cmd, cwd, proj):
    usage = (f"the DAG agent may run only `python3 \"{BUILDER}\" --root \"<experimentation root>\"`, the same with "
             f"`--digest` or `--audit \"<root>/06_reports/{SUMMARY}\"`, `ls` and `pwd`, one command at a time")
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
            if not t.startswith("-"):
                r = read_check(t, cwd, proj)
                if r:
                    return r
        return None
    if name in ("python3", "python"):
        if len(toks) < 2 or toks[1].startswith("-"):
            return "deny", f"only the plugin's builder may be run: {usage}."
        script = toks[1].replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN_ROOT).replace("$CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)
        if os.path.realpath(resolve(script, cwd)) != os.path.realpath(BUILDER):
            return "deny", f"'{toks[1]}' is not this plugin's builder: {usage}."
        args = toks[2:]
        i = 0
        while i < len(args):
            a = args[i]
            if a in ("-h", "--help", "--digest"):
                i += 1
                continue
            if a == "--family" and i + 1 < len(args) and re.fullmatch(r"[\w.-]+(?:,[\w.-]+)*", args[i + 1]):
                i += 2
                continue
            if a not in ("--root", "--audit") or i + 1 >= len(args):
                return "deny", f"'{a}' is not an allowed builder option: {usage}."
            val = resolve(args[i + 1], cwd)
            if not inside(val, proj):
                return "deny", f"'{args[i + 1]}' is outside the project."
            if a == "--audit" and not exp_root_of_summary(val):
                return "deny", f"--audit takes <experimentation root>/06_reports/{SUMMARY}."
            if a == "--root":
                r = read_check(args[i + 1], cwd, proj)
                if r:
                    return r
            i += 2
        return None
    return "deny", f"`{name}` is not allowed: {usage}."


def decide(inp):
    tool = inp.get("tool_name") or ""
    tin = inp.get("tool_input") or {}
    cwd = inp.get("cwd") or os.getcwd()
    proj = project_root(cwd)
    if tool in ("Edit", "MultiEdit", "NotebookEdit"):
        return "deny", f"{tool} is not used: the registry is never changed, and the summary is written whole with Write."
    if tool == "Write":
        p = resolve(tin.get("file_path") or "", cwd)
        if not inside(p, proj):
            return "deny", "writes outside the project are not allowed."
        feedback = os.path.join(os.path.dirname(p), SUMMARY)
        if not exp_root_of_summary(p) and not (os.path.basename(p) == FEEDBACK and exp_root_of_summary(feedback)):
            if os.path.basename(p) in ("experimentation_dag.json", "experimentation_dag.html"):
                return "deny", "the DAG JSON and HTML are written only by build_dag.py, never by hand. Run the builder."
            return "deny", f"the DAG agent writes only <experimentation root>/06_reports/{SUMMARY} and {FEEDBACK}."
        return None
    if tool == "Read":
        return read_check(tin.get("file_path") or "", cwd, proj)
    if tool in ("Glob", "Grep"):
        base = tin.get("path") or cwd
        r = read_check(base, cwd, proj)
        if r:
            return r
        pat = str(tin.get("pattern") or "") + " " + str(tin.get("glob") or "")
        if any(re.search(rf"(?:^|[\s/*]){h}/", pat) for h in HIDDEN) or "build_grocery_db" in pat:
            return "deny", "that pattern reaches the example data or its answer key, which the DAG agent does not use."
        return None
    if tool == "Bash":
        return bash_check(str(tin.get("command") or ""), cwd, proj)
    if tool.startswith("mcp__") or tool in ("WebFetch", "WebSearch"):
        return "deny", "the DAG agent works only from local files."
    return None


def main():
    force = "--force" in sys.argv
    try:
        inp = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    agent = str(inp.get("agent_type") or "").lower()
    if not (force or agent == AGENT or agent.endswith(":" + AGENT)):
        return 0
    if inp.get("hook_event_name") not in (None, "PreToolUse"):
        return 0
    res = decide(inp)
    if res:
        out(*res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
