#!/usr/bin/env python3
"""Token usage ("tokenomics") of the agents in this marketplace.

Reads Claude Code's session transcripts, works out which agent each session
ran, adds up its tokens once per API message, prices them, keeps the result in
tokenomics/ledger.json and writes usage.md at the repository root.

    python3 tokenomics/token_usage.py                 # refresh ledger.json and usage.md
    python3 tokenomics/token_usage.py --dry-run       # print the report; write nothing
    python3 tokenomics/token_usage.py --run-dir DIR   # also print the cost of sessions run in DIR
    python3 tokenomics/token_usage.py --session ID    # also print the cost of session ID

The ledger keeps every session it has seen, so its rows outlive the
transcripts, which Claude Code deletes after cleanupPeriodDays (30 by default).
Standard library only.
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
LEDGER = os.path.join(HERE, "ledger.json")
REPORT = os.path.join(REPO, "usage.md")
PROJECTS = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "projects")

# USD per million tokens: input, output, cache read, cache write (5 min), cache write (1 h).
# Opus 5.5 and Haiku 5.5 were solved from the costUSD that Claude Code recorded for
# single-run sessions in this repo (2026-12-11); the rates reproduce every recorded
# cost to within $0.000001. Rates marked "assumed" have not appeared in a recorded
# cost yet. Add a row when a new model shows up; until then its sessions are unpriced.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00, 8.00),    # 5-min cache write assumed (1.25 x input)
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125, 0.20),   # 1-h cache write assumed (2 x input)
}
FIELDS = ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h")

# A run is complete when the agent saved its output (a Write call) or, for screener
# versions before 0.3.0, which had no tools, showed the client-approved brief in chat.
APPROVED = re.compile(r'"status"\s*:\s*"approved"')

# Pipeline stage of each plugin's agent, as in CLAUDE.md. Stage 6, the ML Solution Agent, isn't built yet,
# so numbering by marketplace position would be wrong. A plugin missing here shows no stage number.
STAGE = {"problem-screening-agent": 1, "problem-formulation-agent": 2, "formulation-explainer-agent": 3,
         "data-connector-agent": 4, "eda-investigation-agent": 5, "decisive-agent": 7, "experimentation-dag-agent": 8}


# --- reading transcripts --------------------------------------------------------

def marketplace_agents():
    """Agent IDs (<plugin>:<agent>) in marketplace order."""
    market = json.load(open(os.path.join(REPO, ".claude-plugin", "marketplace.json")))
    agents = []
    for plugin in market["plugins"]:
        src = os.path.normpath(os.path.join(REPO, plugin["source"]))
        for path in sorted(glob.glob(os.path.join(src, "agents", "*.md"))):
            head = open(path).read().split("\n---", 1)[0]
            name = re.search(r"^name:\s*(\S+)", head, re.M)
            agents.append(f"{plugin['name']}:{name.group(1) if name else os.path.basename(path)[:-3]}")
    return agents


def add_usage(models, model, u):
    cc = u.get("cache_creation") or {}
    w1h = cc.get("ephemeral_1h_input_tokens") or 0
    w5m = cc.get("ephemeral_5m_input_tokens") or 0
    unsplit = max((u.get("cache_creation_input_tokens") or 0) - w1h - w5m, 0)
    m = models.setdefault(model, {**dict.fromkeys(FIELDS, 0), "api_calls": 0})
    m["input"] += u.get("input_tokens") or 0
    m["output"] += u.get("output_tokens") or 0
    m["cache_read"] += u.get("cache_read_input_tokens") or 0
    m["cache_write_5m"] += w5m + unsplit
    m["cache_write_1h"] += w1h
    m["api_calls"] += 1


def price(models):
    total = 0.0
    for model, m in models.items():
        rates = PRICES.get(model)
        if rates is None:
            return None
        total += sum(m[f] * r for f, r in zip(FIELDS, rates)) / 1e6
    return round(total, 6)


def repo_rel(path):
    """Path relative to the repo, with / separators; "" for the repo itself."""
    rel = os.path.relpath(path, REPO).replace(os.sep, "/")
    return "" if rel == "." else rel


def where(rel):
    if rel is None:
        return "outside this repo"
    run = re.match(r"plugins/([^/]+)/test/runs/([^/]+)", rel)
    if run:
        return f"{run.group(1)} test run {run.group(2)}"
    if re.fullmatch(r"plugins/[^/]+/test", rel):
        return f"{rel.split('/')[1]} test (no run folder)"
    return rel or "repo root"


def parse(path, agents, folder_prefix):
    """One ledger entry for a transcript, or None if it isn't ours or made no API calls."""
    is_sub = os.path.basename(os.path.dirname(path)) == "subagents"
    session_dir = os.path.dirname(os.path.dirname(path)) if is_sub else path[:-6]
    folder = os.path.basename(os.path.dirname(session_dir))
    meta = {}
    if is_sub:
        try:
            meta = json.load(open(path[:-6] + ".meta.json"))
        except (OSError, ValueError):
            pass
    text = open(path, encoding="utf-8", errors="replace").read()
    in_our_folder = folder == folder_prefix or folder.startswith(folder_prefix + "-")
    if not in_our_folder and meta.get("agentType") not in agents and not any(a in text for a in agents):
        return None

    agent, cwd, times, msgs, wrote = meta.get("agentType"), None, [], {}, False
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("timestamp"):
            times.append(r["timestamp"])
        if cwd is None and r.get("cwd"):
            cwd = r["cwd"]
        if r.get("type") == "agent-setting" and not agent:
            agent = r.get("agentSetting")
        if r.get("type") == "assistant":
            m = r.get("message") or {}
            if m.get("id") and m.get("usage") and m.get("model") not in (None, "<synthetic>"):
                msgs[m["id"]] = (m["model"], m["usage"])  # one API message spans several lines
            for b in m.get("content") if isinstance(m.get("content"), list) else []:
                if isinstance(b, dict) and (b.get("type") == "tool_use" and b.get("name") == "Write"
                                            or b.get("type") == "text" and APPROVED.search(b.get("text", ""))):
                    wrote = True
    if not msgs:
        return None

    inside = cwd is not None and (cwd == REPO or cwd.startswith(REPO + os.sep))
    rel = repo_rel(cwd) if inside else None
    if agent in agents:
        kind = "agent"
    elif not inside:
        return None
    elif rel and re.match(r"plugins/[^/]+/test(/|$)", rel):
        kind = "test-harness"
    else:
        kind = "development"

    models = {}
    for model, u in msgs.values():
        add_usage(models, model, u)
    session = os.path.basename(session_dir)
    return {
        "key": f"{session}/{os.path.basename(path)[:-6]}" if is_sub else session,
        "session": session[:8],
        "subagent": meta.get("agentType") or (os.path.basename(path)[:-6] if is_sub else None),
        "kind": kind,
        "agent": agent,
        "completed": wrote,
        "where": where(rel),
        "start": min(times),
        "end": max(times),
        "models": models,
        "cost_usd": price(models),
    }


def scan(agents):
    prefix = re.sub(r"[^A-Za-z0-9]", "-", REPO)
    paths = glob.glob(os.path.join(PROJECTS, "*", "*.jsonl"))
    paths += glob.glob(os.path.join(PROJECTS, "*", "*", "subagents", "*.jsonl"))
    entries = []
    for path in paths:
        try:
            e = parse(path, agents, prefix)
        except OSError:
            continue
        if e:
            entries.append(e)
    return entries


# --- report ---------------------------------------------------------------------

def tok(n):
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.1f}k" if n >= 1e3 else str(n)


def usd(c):
    return "unpriced" if c is None else f"${c:,.2f}"


def totals(e):
    t = dict.fromkeys(FIELDS + ("api_calls",), 0)
    for m in e["models"].values():
        for k in t:
            t[k] += m[k]
    t["sent"] = t["input"] + t["cache_read"] + t["cache_write_5m"] + t["cache_write_1h"]
    t["cache_write"] = t["cache_write_5m"] + t["cache_write_1h"]
    return t


def cost_split(entries):
    """Cost of output, cache writes, cache reads and uncached input, summed over entries."""
    split = dict.fromkeys(("output", "cache_write", "cache_read", "input"), 0.0)
    for e in entries:
        for model, m in e["models"].items():
            r = PRICES.get(model)
            if not r:
                continue
            split["input"] += m["input"] * r[0] / 1e6
            split["output"] += m["output"] * r[1] / 1e6
            split["cache_read"] += m["cache_read"] * r[2] / 1e6
            split["cache_write"] += (m["cache_write_5m"] * r[3] + m["cache_write_1h"] * r[4]) / 1e6
    return split


def local(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()


def short(agent):
    return agent.split(":", 1)[-1] if agent else ""


def label(e):
    if e["kind"] == "agent":
        return (short(e["agent"]) + (" (as subagent)" if e["subagent"] else "")
                + ("" if e.get("completed", True) else " (incomplete)"))
    if e["kind"] == "test-harness":
        return "simulated client"
    return "development" + (f" (subagent: {e['subagent']})" if e["subagent"] else "")


def render(ledger, agents):
    entries = sorted(ledger["sessions"].values(), key=lambda e: e["start"], reverse=True)
    runs = {a: [e for e in entries if e["kind"] == "agent" and e["agent"] == a] for a in agents}
    tz = local(entries[0]["end"]).strftime("%Z, UTC%z") if entries else ""
    as_of = local(max(e["end"] for e in entries)).strftime("%Y-%m-%d %H:%M") if entries else "no sessions yet"
    out = [
        "# Usage and tokenomics",
        "",
        "<!-- Generated by tokenomics/token_usage.py. Don't edit by hand: run "
        "`python3 tokenomics/token_usage.py` to refresh it. -->",
        "",
        "How many tokens each agent in this marketplace uses per run, and what that costs at API list prices. "
        "It is built from Claude Code's own session transcripts, so every number was measured, not estimated.",
        "",
        f"Data as of {as_of} ({tz}). See [How it's measured](#how-its-measured).",
        "",
        "## Cost per agent run",
        "",
        "Per-run figures are averages over completed runs, the ones in which the agent saved its output. "
        "The total includes incomplete runs too. Input tokens include cache reads and writes: everything sent "
        "to the model.",
        "",
        "| Stage | Agent | Completed runs | Incomplete runs | API calls / run | Input tokens / run "
        "| Output tokens / run | Cost / run | Cost range | Total, all runs |",
        "|---|---|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    pipeline, missing = 0.0, []
    for a in agents:
        i = STAGE.get(a.split(":")[0], "")
        done = [e for e in runs[a] if e.get("completed", True)]
        all_costs = [e["cost_usd"] for e in runs[a]]
        total = "" if not runs[a] else "unpriced" if None in all_costs else usd(sum(all_costs))
        incomplete = len(runs[a]) - len(done)
        if not done:
            out.append(f"| {i} | `{a}` | 0 | {incomplete} | | | | no completed run yet | | {total} |")
            missing.append(short(a))
            continue
        ts = [totals(e) for e in done]
        costs = [e["cost_usd"] for e in done]
        priced = None not in costs
        avg = sum(costs) / len(costs) if priced else None
        if priced:
            pipeline += avg
        else:
            missing.append(short(a))
        n = len(done)
        out.append(
            f"| {i} | `{a}` | {n} | {incomplete} | {sum(t['api_calls'] for t in ts) / n:.0f} "
            f"| {tok(sum(t['sent'] for t in ts) // n)} | {tok(sum(t['output'] for t in ts) // n)} | {usd(avg)} "
            f"| {usd(min(costs)) + ' to ' + usd(max(costs)) if priced and n > 1 else ''} | {total} |")
    out += [
        "",
        f"**One problem through the whole pipeline: about {usd(pipeline)}**, the sum of the average completed "
        "run of each stage" + (f" (no priced completed run yet for {', '.join(missing)})." if missing else "."),
        "",
        "## Where each agent's cost goes",
        "",
        "Share of each agent's cost, summed over its runs.",
        "",
        "| Agent | Output | Cache writes | Cache reads | Uncached input |",
        "|---|--:|--:|--:|--:|",
    ]
    for a in agents:
        if not runs[a]:
            continue
        s = cost_split(runs[a])
        total = sum(s.values()) or 1
        out.append(f"| `{short(a)}` | " + " | ".join(f"{100 * s[k] / total:.0f}%" for k in
                                                     ("output", "cache_write", "cache_read", "input")) + " |")
    out += [
        "",
        "## All sessions by category",
        "",
        "| Category | Sessions | Input tokens | Output tokens | Cost |",
        "|---|--:|--:|--:|--:|",
    ]
    for kind, name in (("agent", "Agent runs"), ("test-harness", "Test harness (simulated client)"),
                       ("development", "Development (building and editing the plugins)")):
        es = [e for e in entries if e["kind"] == kind]
        ts = [totals(e) for e in es]
        costs = [e["cost_usd"] for e in es if e["cost_usd"] is not None]
        unpriced = len(es) - len(costs)
        out.append(f"| {name} | {len(es)} | {tok(sum(t['sent'] for t in ts))} | {tok(sum(t['output'] for t in ts))} "
                   f"| {usd(sum(costs))}{f' + {unpriced} unpriced' if unpriced else ''} |")
    out += [
        "",
        "## Session ledger",
        "",
        "Newest first. Times are local.",
        "",
        "| Started | Session | Agent / category | Where | Model | API calls | Uncached input | Cache write | Cache read | Output | Cost |",
        "|---|---|---|---|---|--:|--:|--:|--:|--:|--:|",
    ]
    for e in entries:
        t = totals(e)
        models = ", ".join(sorted(m.replace("claude-", "") for m in e["models"]))
        out.append(
            f"| {local(e['start']).strftime('%Y-%m-%d %H:%M')} | `{e['session']}` | {label(e)} | {e['where']} "
            f"| {models} | {t['api_calls']} | {tok(t['input'])} | {tok(t['cache_write'])} | {tok(t['cache_read'])} "
            f"| {tok(t['output'])} | {usd(e['cost_usd'])} |")
    out += [
        "",
        "## How it's measured",
        "",
        "- **Source.** Claude Code writes a transcript for every session to `~/.claude/projects/`. "
        "The script reads those for sessions started in this repo, and for runs of this marketplace's agents "
        "started anywhere else.",
        "- **Which agent.** A session started with `claude --agent <plugin>:<agent>` records the agent's name. "
        "A subagent's transcript records its agent type. Sessions under `plugins/*/test/` with no agent are the "
        "test harness, for example the simulated client in the screening test. Everything else started in this "
        "repo is development work.",
        "- **Completed runs.** Every agent here ends by saving its output with the Write tool. A run counts as "
        "complete when it made a Write call or showed a client-approved brief (screener versions before 0.3.0 "
        "had no tools). Anything else is incomplete, for example a screening that stopped before the client "
        "approved, or a run that failed. Incomplete runs are left out of the per-run averages but still counted "
        "in the totals.",
        "- **Counting.** Usage is summed once per API message. Claude Code splits one message over several "
        "transcript lines that repeat the same usage, so summing lines would double-count. On single-run "
        "sessions this matches Claude Code's own recorded totals exactly.",
        "- **Pricing.** API list prices per million tokens, solved from the costs Claude Code recorded:",
        "",
        "  | Model | Input | Output | Cache read | Cache write 5 min | Cache write 1 h |",
        "  |---|--:|--:|--:|--:|--:|",
        *(f"  | {m} | " + " | ".join(f"${r:g}" for r in rates) + " |" for m, rates in PRICES.items()),
        "",
        "  Opus 5-minute and Haiku 1-hour cache writes are assumed (1.25x and 2x input); neither has appeared "
        "in a recorded cost yet. On a Claude subscription you don't pay per token, but these figures still show "
        "relative cost and how much of your usage limit each agent takes.",
        "- **Not counted.** Small background calls Claude Code makes for itself, such as naming the session, "
        "aren't in the transcript; they cost well under a cent per session. Running an agent through its skill "
        "(for example `/problem-screening-agent:screen`) inside another session is counted as part of that "
        "session, not as an agent run.",
        "- **History.** Rows are kept in [tokenomics/ledger.json](tokenomics/ledger.json), so they survive "
        "after Claude Code deletes old transcripts. A session that is still running is updated on the next refresh.",
        "",
    ]
    return "\n".join(out)


# --- main -----------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="print the report; write nothing")
    ap.add_argument("--run-dir", action="append", default=[], help="print the cost of sessions started in DIR")
    ap.add_argument("--session", action="append", default=[], help="print the cost of session ID")
    ap.add_argument("--quiet", action="store_true", help="don't print what was written")
    args = ap.parse_args()

    agents = marketplace_agents()
    try:
        ledger = json.load(open(LEDGER))
    except (OSError, ValueError):
        ledger = {"sessions": {}}
    found = scan(agents)
    for e in found:
        ledger["sessions"][e["key"]] = e
    ledger["sessions"] = dict(sorted(ledger["sessions"].items(), key=lambda kv: kv[1]["start"]))
    report = render(ledger, agents)

    if args.dry_run:
        print(report)
    else:
        with open(LEDGER, "w") as f:
            json.dump(ledger, f, indent=1)
            f.write("\n")
        with open(REPORT, "w") as f:
            f.write(report)
        if not args.quiet:
            print(f"Read {len(found)} transcripts; ledger has {len(ledger['sessions'])} sessions. "
                  f"Wrote {os.path.relpath(REPORT)}.")

    run_wheres = {where(repo_rel(os.path.realpath(d))) for d in args.run_dir}
    wanted = [e for e in found if e["where"] in run_wheres
              or any(e["key"].startswith(s) for s in args.session)]
    if args.run_dir or args.session:
        print("Token usage for this run:" if wanted else "Token usage for this run: no matching transcript found.")
        for e in wanted:
            t = totals(e)
            print(f"  {label(e):<28} {e['session']}  {t['api_calls']:>3} API calls  "
                  f"input {tok(t['sent']):>7}  output {tok(t['output']):>7}  {usd(e['cost_usd'])}")


if __name__ == "__main__":
    sys.exit(main())
