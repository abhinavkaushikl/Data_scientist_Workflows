#!/usr/bin/env python3
"""Read-only guard and audit log for the Data Connector Agent.

Claude Code runs this before (PreToolUse) and after (PostToolUse) every tool call.
It only acts while the Data Connector Agent is running:
  - in a session started with --agent data-connector-agent:data-connector, or with
    that agent as a subagent (the hook input's agent_type names it), or
  - when started with --force (the /data-connector-agent:connect skill's own hooks).
Everywhere else it exits silently and changes nothing.

While active, before a tool runs, it denies:
  - writes to data: SQL that changes data or schema, cloud-storage writes and deletes,
    HTTP PUT/PATCH/DELETE, and destructive shell commands (rm, mv, in-place edits,
    redirects into data folders, git writes, ...);
  - secrets: reading .env, key and credentials files, dumping environment variables,
    and passwords or tokens written inline instead of read from environment variables;
  - files written anywhere except the connections/ folder, or with a secret in them.
It asks the user first before package installs and HTTP POST (some read APIs need POST).

After a tool runs, it appends one line per data-touching call to
connections/audit/<date>-<session>.jsonl, with secrets redacted.

This is a seatbelt, not the lock. The real protection is read-only credentials.
Exit code is always 0; decisions are returned as JSON on stdout.
"""
import datetime
import json
import os
import re
import shlex
import sys

AGENT = "data-connector"

# ---------------------------------------------------------------- patterns

SECRET_FILE = re.compile(
    r"""(?:^|[\s/"'=:(])(
        \.env(?:\.[\w-]+)* | \.envrc | \.netrc | \.pgpass | \.my\.cnf | \.boto | \.git-credentials |
        credentials(?:\.json|\.csv|\.ya?ml)? |
        [\w.-]*secrets?[\w.-]*\.(?:json|ya?ml|toml|env|txt|ini) |
        id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)? |
        [\w.-]+\.(?:pem|key|p12|pfx|jks|keystore|kdbx) |
        service[-_]?account[\w.-]*\.json |
        application_default_credentials\.json |
        \.aws/(?:credentials|config) | \.ssh/[\w.-]+ | \.docker/config\.json | \.kube/config |
        snowflake/connections\.toml | \.snowsql/config | \.databrickscfg | \.dbt/profiles\.yml
    )(?=$|[\s"';|&)<>])""",
    re.I | re.X,
)
SECRET_FILE_OK = re.compile(r"\.(example|sample|template|dist)$", re.I)

SECRET_INLINE = [
    (re.compile(r"\b[A-Za-z][\w+.-]*://[^/\s:@'\"]+:(?![$%{<])[^@\s/'\"]+@"),
     "a password is written inside a connection URL"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "an AWS access key is written out"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key is written out"),
    (re.compile(r"\b[A-Z][A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|ACCESS_?KEY)[A-Z0-9_]*=(?![\s$`]|[\"']\$)[\"']?[^\s\"'$]{4,}"),
     "a secret is assigned inline"),
    (re.compile(r"\bauthorization\s*:\s*(?:bearer|basic|token)\s+(?![$%{<])[\w.~+/=-]{12,}", re.I),
     "an access token is written inside a header"),
    (re.compile(r"\bmysql\b[^|;&]*\s-p(?![\s$])\S+"), "a MySQL password is passed with -p"),
    (re.compile(r"[?&](?:password|pwd|token|api_?key|access_token|sig|secret)=(?![$%{<])[^&\s'\"]{6,}", re.I),
     "a secret is written inside a URL query string"),
]

ENV_DUMP = re.compile(
    r"""(?:^|[;&|(`]\s*|\$\(\s*)(?:printenv|env|export\s+-p|declare\s+-[xp]|set)\s*(?:$|[;&|)`])|
        \bprintenv\b | /proc/[\w/]*environ |
        \becho\b[^|;&\n]*\$\{?\w*(?:PASS|SECRET|TOKEN|KEY|CREDENTIAL)\w*|
        \bos\.environ\b(?!\.get\(|\[)|\bprint\([^)]*os\.environ""",
    re.I | re.X,
)

SQL_WRITE = re.compile(
    r"""\b(?:
        drop\s+(?:table|view|schema|database|index|function|procedure|stage|materialized|sequence|user|role|warehouse|if\s+exists)\b |
        truncate\s+(?:table\s+)?[\w."`\[]+ |
        alter\s+(?:table|view|schema|database|index|user|role|system|warehouse|session\s+set)\b |
        delete\s+from\b |
        insert\s+(?:into|overwrite|or\s+\w+\s+into)\b |
        update\s+[\w."`\[\]]+\s+set\b |
        (?:merge|upsert|replace)\s+into\b |
        create\s+(?:or\s+replace\s+)?(?:(?:temp|temporary|transient|external|unique|global|local)\s+)*
            (?:table|view|schema|database|index|function|procedure|stage|sequence|user|role|materialized|trigger|warehouse)\b |
        grant\s+\w | revoke\s+\w |
        copy\s+[\w."]+\s*(?:\([^)]*\)\s*)?from\b | copy\s+into\b |
        copy\s*\([\s\S]*?\)\s*to\s+(?!stdout\b)['"\w] |
        copy\s+[\w."]+\s+to\s+(?!stdout\b)['"\w] |
        export\s+database\b | unload\s*\( | load\s+data\b |
        vacuum\b | reindex\b |
        call\s+[\w.]+\s*\( | exec(?:ute)?\s+(?:sp_|xp_|immediate\b) |
        put\s+file:// | remove\s+@ | set\s+global\b | shutdown\b
    )""",
    re.I | re.X,
)

CLOUD_WRITE = [
    r"\baws\s+s3\s+(?:rm|rb|mb|mv|sync|website)\b",
    r"\baws\s+s3api\s+(?:put|delete|create|copy|restore|upload|abort|complete|write|select-object-content)-",
    r"\baws\s+(?!s3\b)[\w-]+\s+(?:delete|put|create|update|modify|terminate|stop|start|run|invoke|attach|detach|remove|tag|untag|reboot|send|publish|import|enable|disable|associate|disassociate|register|deregister|reset|restore|copy|upload)-",
    r"\bgsutil\s+(?:-\w+\s+)*(?:rm|mv|rb|mb|rsync|setmeta|acl|iam|defacl|lifecycle|versioning|retention|compose|rewrite|notification|label|web|cors|logging|kms|hmac)\b",
    r"\bgcloud\s+storage\s+(?:rm|mv|rsync|restore|buckets\s+(?:create|delete|update|add-iam-policy-binding|remove-iam-policy-binding)|objects\s+(?:update|compose))\b",
    r"\bgcloud\b.*\s(?:create|delete|update|set-iam-policy|add-iam-policy-binding|remove-iam-policy-binding|deploy|import|patch)\b",
    r"\baz\s+storage\b.*\s(?:upload|upload-batch|delete|delete-batch|create|copy|update|set|generate-sas|lease|undelete|move|sync)\b",
    r"\baz\s+(?!storage\b|account\b)\w+.*\s(?:create|delete|update|set|start|stop|restart|deploy|import|purge)\b",
    r"\bbq\s+(?:-\S+\s+)*(?:rm|mk|cp|load|insert|update|truncate|cancel|set-iam-policy|add-iam-policy-binding|remove-iam-policy-binding)\b",
    r"\bbq\s+(?:-\S+\s+)*query\b.*--(?:destination_table|replace|append_table)",
    r"\bdatabricks\s+(?:fs\s+)?(?:rm|cp|mv|mkdirs|put|delete|create|import|upload)\b",
    r"\bkubectl\s+(?:apply|delete|create|patch|edit|scale|exec|replace|rollout|annotate|label)\b",
    r"\bterraform\s+(?:apply|destroy|import|taint)\b",
]
CLOUD_WRITE = [re.compile(p, re.I) for p in CLOUD_WRITE]

HTTP_DENY = [
    re.compile(r"\bcurl\b[^|;&]*(?:-X\s*|--request[\s=]+)['\"]?(?:PUT|PATCH|DELETE)\b", re.I),
    re.compile(r"\bcurl\b[^|;&]*\s(?:-T|--upload-file)\s", re.I),
    re.compile(r"\bwget\b[^|;&]*--method[\s=]+['\"]?(?:PUT|PATCH|DELETE)\b", re.I),
    re.compile(r"\bhttps?\s+(?:PUT|PATCH|DELETE)\s", re.I),
    re.compile(r"\brequests\.(?:put|patch|delete)\(|\bmethod\s*=\s*['\"](?:PUT|PATCH|DELETE)['\"]", re.I),
]
HTTP_ASK = [
    re.compile(r"\bcurl\b[^|;&]*(?:-X\s*|--request[\s=]+)['\"]?POST\b", re.I),
    re.compile(r"\bcurl\b[^|;&]*\s(?:-d|--data(?:-\w+)?|-F|--form|--json)[\s=]", re.I),
    re.compile(r"\bwget\b[^|;&]*--(?:post-data|post-file|body-data|method[\s=]+['\"]?POST)", re.I),
    re.compile(r"\bhttps?\s+POST\s", re.I),
    re.compile(r"\brequests\.post\(|\bmethod\s*=\s*['\"]POST['\"]", re.I),
]

CODE_WRITE = re.compile(
    r"""(?:\bos\.(?:remove|unlink|rmdir|removedirs|rename|replace|truncate)|\bshutil\.(?:rmtree|move|copy\w*)|
        \.unlink\(|\.rmdir\(|\.write_(?:text|bytes)\(|
        \.to_(?:csv|parquet|excel|json|sql|feather|pickle|hdf|orc|stata)\(|
        \bopen\([^)]*,\s*['"](?:w|a|x|r\+|w\+|a\+|wb|ab|xb)['"])""",
    re.I | re.X,
)

INSTALL = re.compile(
    r"(?:^|[;&|(]\s*)(?:sudo\s+)?(?:pip3?|python3?\s+-m\s+pip|uv\s+pip|uv\s+add|poetry\s+add|conda|mamba|brew|npm|pnpm|yarn|apt(?:-get)?|gem|cargo)\s+(?:install|add|i)\b",
    re.I,
)

DENY_CMDS = {
    "rm": "deletes files", "rmdir": "deletes folders", "unlink": "deletes files", "shred": "destroys files",
    "mv": "moves or renames files", "dd": "overwrites data", "truncate": "truncates files",
    "chmod": "changes permissions", "chown": "changes ownership", "chgrp": "changes ownership",
    "ln": "creates links", "mkfs": "formats disks", "sudo": "runs as administrator", "su": "switches user",
    "kill": "stops processes", "killall": "stops processes", "pkill": "stops processes",
    "crontab": "schedules jobs", "launchctl": "changes services", "systemctl": "changes services",
    "scp": "copies data to another machine", "sftp": "copies data to another machine",
    "ftp": "copies data to another machine", "rsync": "copies or syncs data", "nc": "opens raw network connections",
    "ncat": "opens raw network connections", "telnet": "opens raw network connections",
    "ssh": "runs commands on another machine",
}
GIT_READ = {"status", "log", "show", "diff", "ls-files", "rev-parse", "branch", "remote", "config"}
SKIP_PREFIX = {"time", "nice", "nohup", "command", "builtin", "exec", "timeout", "caffeinate"}
WRITE_TOOL_WORDS = re.compile(
    r"(?:^|[_-])(?:write|insert|update|delete|drop|create|alter|upload|put|remove|truncate|append|patch|post|send|"
    r"move|rename|copy|grant|revoke|modify|edit|replace|upsert|merge|load|import|set|execute_write|write_query|"
    r"commit|deploy|publish|restore|purge)(?:[_-]|$)",
    re.I,
)

# ---------------------------------------------------------------- helpers


def out(decision, reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": "Data Connector guard: " + reason,
    }}))


def strings_in(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from strings_in(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings_in(v)


def secret_file_in(text):
    for m in SECRET_FILE.finditer(text):
        name = m.group(1)
        if not SECRET_FILE_OK.search(name):
            return name
    return None


def inline_secret(text):
    for rx, why in SECRET_INLINE:
        if rx.search(text):
            return why
    return None


def skeleton(cmd):
    """The command with quoted text and heredoc bodies blanked, so `a > b` inside
    Python or SQL is not mistaken for a shell redirect."""
    lines = cmd.split("\n")
    kept, i = [], 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        for tag in re.findall(r"<<-?\s*['\"]?(\w+)['\"]?", line):
            i += 1
            while i < len(lines) and lines[i].strip() != tag:
                i += 1
        i += 1
    s = "\n".join(kept)
    res, q, j = [], None, 0
    while j < len(s):
        c = s[j]
        if q:
            if c == "\\" and q == '"' and j + 1 < len(s):
                res.append("__")
                j += 2
                continue
            if c == q:
                q = None
                res.append(c)
            else:
                res.append("_" if c in "<>|;&()`\n" else c)
            j += 1
            continue
        if c in "'\"":
            q = c
            res.append(c)
        else:
            res.append(c)
        j += 1
    return "".join(res)


def allowed_target(path, cwd):
    p = path.strip("'\"")
    if p in ("/dev/null", "/dev/stdout", "/dev/stderr", "-") or p.startswith("/dev/fd/"):
        return True
    if p.startswith(("$TMPDIR", "${TMPDIR")):
        return True
    full = os.path.normpath(os.path.join(cwd, os.path.expanduser(p)))
    proj = os.path.normpath(cwd)
    conn = os.path.join(proj, "connections")
    if full == conn or full.startswith(conn + "/"):
        return True
    if full == proj or full.startswith(proj + "/"):
        return False  # inside the project only connections/ is writable, even if the project is in a temp folder
    roots = ["/tmp", "/private/tmp", "/var/folders"]
    if os.environ.get("TMPDIR"):
        roots.append(os.path.normpath(os.environ["TMPDIR"]))
    return any(full == r or full.startswith(r.rstrip("/") + "/") for r in roots)


def segments(skel):
    return [s.strip() for s in re.split(r"\|\||&&|[;|&\n]|\$\(|`|\(|\)", skel) if s.strip()]


def shell_check(cmd, cwd):
    """Return (decision, reason) or None for a Bash command."""
    skel = skeleton(cmd)

    f = secret_file_in(cmd)
    if f:
        return "deny", f"'{f}' looks like a secrets or credentials file; the connector never reads those. Ask the client to export the needed values as environment variables instead."
    if ENV_DUMP.search(cmd):
        return "deny", "printing environment variables could expose credentials. Check that a variable is set with `test -n \"$VAR\" && echo set`."
    why = inline_secret(cmd)
    if why:
        return "deny", f"{why}. Read secrets from environment variables (for example $PGPASSWORD) and never type them into commands."
    if SQL_WRITE.search(cmd):
        return "deny", "this SQL would change data, schema or permissions. The connector is read-only: use SELECT, SHOW, DESCRIBE or catalog queries only."
    for rx in CLOUD_WRITE:
        if rx.search(cmd):
            return "deny", "this cloud command writes, deletes or changes resources. The connector only lists and reads."
    for rx in HTTP_DENY:
        if rx.search(cmd):
            return "deny", "this HTTP request would change data (PUT, PATCH, DELETE or upload). The connector only reads."
    if CODE_WRITE.search(cmd):
        return "deny", "this code writes, moves or deletes files or data. The connector writes only its JSON, with the Write tool."
    if re.search(r"\s-delete\b|-exec(?:dir)?\s+(?:rm|mv|shred|unlink|chmod|chown)\b", skel):
        return "deny", "find with -delete or a destructive -exec is not allowed."
    if re.search(r"\b(?:sed|perl|ruby)\s+(?:-\w*\s+)*-i", skel) or re.search(r"\bsed\s+-\w*i", skel):
        return "deny", "in-place edits change files. The connector only reads."
    for m in re.finditer(r"(?<![0-9&<>=-])(?:\d?>>?|&>>?)\s*([^\s|;&<>()]+)", skel):
        if not allowed_target(m.group(1), cwd):
            return "deny", f"output is redirected into '{m.group(1)}'. Redirect only to /dev/null, a temp folder or connections/."
    for seg in segments(skel):
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError:
            toks = seg.split()
        while toks and (re.match(r"^\w+=", toks[0]) or toks[0] in SKIP_PREFIX or toks[0] == "env"):
            toks = toks[1:]
        if not toks:
            continue
        if toks[0] == "xargs":
            toks = [t for t in toks[1:] if not t.startswith("-")] or [""]
        name = os.path.basename(toks[0])
        if name in DENY_CMDS:
            return "deny", f"`{name}` {DENY_CMDS[name]}. The connector only reads."
        if name == "git" and len(toks) > 1:
            sub = next((t for t in toks[1:] if not t.startswith("-")), "")
            if sub and sub not in GIT_READ:
                return "deny", f"`git {sub}` changes the repository. The connector only reads."
        if name in ("cp", "tee", "install"):
            targets = [t for t in toks[1:] if not t.startswith("-")]
            dest = targets[-1:] if name in ("cp", "install") else targets
            for t in dest:
                if not allowed_target(t, cwd):
                    return "deny", f"`{name}` would write into '{t}'. Copy only into a temp folder or connections/."
        if name in ("aws", "gsutil") or (name == "gcloud" and "storage" in toks):
            if "cp" in toks[1:4]:
                pos = [t for t in toks[1:] if not t.startswith("-") or t == "-"]
                pos = [t for t in pos if t not in ("s3", "cp", "storage") and re.search(r"^(s3|gs)://|^-$|^[./~$]|/|\.\w{1,8}$", t)]
                dest = pos[-1] if len(pos) > 1 else ""
                if re.match(r"^(s3|gs)://", dest):
                    return "deny", "this copies data into cloud storage. The connector only reads."
                if dest and not allowed_target(dest, cwd):
                    return "deny", f"downloads go to a temp folder or stdout ('-'), not '{dest}'."
        if name in ("az",) and "download" in toks:
            for i, t in enumerate(toks):
                if t in ("--file", "-f", "--destination", "-d") and i + 1 < len(toks) and not allowed_target(toks[i + 1], cwd):
                    return "deny", "downloads go to a temp folder, not into the project."
    if INSTALL.search(skel):
        return "ask", "installing a package changes this machine. Confirm with the client first."
    for rx in HTTP_ASK:
        if rx.search(cmd):
            return "ask", "this is an HTTP POST. Some read APIs (search, GraphQL) need POST; confirm it only reads before running it."
    return None


def mcp_check(tool, tin):
    verb = tool.split("__")[-1]
    texts = list(strings_in(tin))
    blob = "\n".join(texts)
    if WRITE_TOOL_WORDS.search(verb):
        return "deny", f"the MCP tool '{verb}' looks like it writes or changes data. The connector only uses read, list, describe and query tools."
    f = secret_file_in(blob)
    if f:
        return "deny", f"'{f}' looks like a secrets file; the connector never reads those."
    why = inline_secret(blob)
    if why:
        return "deny", f"{why}. Configure credentials in the MCP server's environment, not in tool calls."
    if SQL_WRITE.search(blob):
        return "deny", "this SQL would change data, schema or permissions. Use SELECT, SHOW, DESCRIBE or catalog queries only."
    method = str(tin.get("method", "")).upper() if isinstance(tin, dict) else ""
    if method in ("PUT", "PATCH", "DELETE"):
        return "deny", f"an HTTP {method} changes data. The connector only reads."
    if method == "POST":
        return "ask", "this is an HTTP POST. Confirm it only reads before running it."
    return None


def write_check(tin, cwd):
    path = tin.get("file_path") or tin.get("notebook_path") or ""
    full = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    root = os.path.join(cwd, "connections")
    if not (full.startswith(root + os.sep)):
        return "deny", f"the connector only writes inside {root}/ (its connection file). '{path}' is outside it."
    why = inline_secret(str(tin.get("content", "")))
    if why or re.search(r'"(?:password|passwd|secret|token|api_?key|access_?key|secret_?key|private_?key|client_secret)"\s*:\s*"(?![$<{])[^"]{6,}"', str(tin.get("content", "")), re.I):
        return "deny", f"{why or 'a secret value is written into the file'}. Record the environment variable's name instead, never its value."
    return None


def redact(text):
    text = re.sub(r"(://[^/\s:@'\"]+:)[^@\s/'\"]+@", r"\1***@", text)
    text = re.sub(r"\b((?:AKIA|ASIA))[0-9A-Z]{16}\b", r"\1****************", text)
    text = re.sub(r"(?i)\b(\w*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|ACCESS_?KEY)\w*=)(?![$\"'])\S+", r"\1***", text)
    text = re.sub(r"(?i)(authorization\s*:\s*\w+\s+)[\w.~+/=-]+", r"\1***", text)
    text = re.sub(r"(?i)([?&](?:password|pwd|token|api_?key|access_token|sig|secret)=)[^&\s'\"]+", r"\1***", text)
    return text


def audit(inp, cwd, decision=None, reason=None):
    tool = inp.get("tool_name", "")
    if not (tool == "Bash" or tool.startswith("mcp__") or tool in ("Read", "Write") or decision):
        return
    try:
        d = os.path.join(cwd, "connections", "audit")
        os.makedirs(d, exist_ok=True)
        day = datetime.date.today().isoformat()
        sess = (inp.get("session_id") or "session")[:8]
        tin = inp.get("tool_input", {})
        if tool == "Write":
            tin = {"file_path": tin.get("file_path"), "bytes": len(str(tin.get("content", "")))}
        rec = {
            "time": datetime.datetime.now().isoformat(timespec="seconds"),
            "event": inp.get("hook_event_name"),
            "tool": tool,
            "input": redact(json.dumps(tin, ensure_ascii=False))[:4000],
        }
        if decision:
            rec["decision"], rec["reason"] = decision, reason
        elif inp.get("hook_event_name") == "PostToolUse":
            resp = inp.get("tool_response")
            rec["error"] = bool(isinstance(resp, dict) and (resp.get("is_error") or resp.get("interrupted")))
        with open(os.path.join(d, f"{day}-{sess}.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def decide(inp):
    tool = inp.get("tool_name", "")
    tin = inp.get("tool_input") or {}
    cwd = inp.get("cwd") or os.getcwd()
    if tool == "Bash":
        return shell_check(str(tin.get("command", "")), cwd)
    if tool in ("Read", "Grep", "Glob", "LS"):
        target = str(tin.get("file_path") or tin.get("path") or "")
        f = secret_file_in(" " + target)
        if f and tool == "Read":
            return "deny", f"'{f}' looks like a secrets or credentials file; the connector never reads those."
        if tool == "Grep" and re.search(r"(?i)password|secret|token|api_?key|access_?key|BEGIN .*PRIVATE", str(tin.get("pattern", ""))):
            return "deny", "searching files for secrets is not allowed."
        return None
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        if tool != "Write":
            return "deny", f"{tool} is not used by the connector; it writes only its own connection file with Write."
        return write_check(tin, cwd)
    if tool.startswith("mcp__"):
        return mcp_check(tool, tin)
    if tool in ("WebFetch",):
        return None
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
    cwd = inp.get("cwd") or os.getcwd()
    if inp.get("hook_event_name") == "PostToolUse":
        audit(inp, cwd)
        return 0
    res = decide(inp)
    if res:
        out(*res)
        audit(inp, cwd, *res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
