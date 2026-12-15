#!/usr/bin/env bash
# agent-test-skill.sh
#
# Automatically tests the problem-screener agent. A simulated client (driven by
# client-persona.md) answers every screener question in 3 words or fewer, until the
# brief is approved or MAX_TURNS is reached. The screener runs inside
# test/runs/<id>/, so the brief it saves lands in test/runs/<id>/briefs/.
# The transcript is saved there too, and a set of checks is printed at the end,
# including the two human feedback checkpoints (test/hitl_check.py): checkpoint 1
# before the requirement questions, checkpoint 2 with the agreed question before the
# brief is saved, and the client's words kept in the brief's human_feedback record.
#
# Usage:
#   ./agent-test-skill.sh ["opening problem statement"]
#
# Environment overrides:
#   MAX_TURNS=30                         maximum client replies
#   PERSONA_FILE=path/to/persona.md      a different client persona
#   MODEL=sonnet                         model for both sides (default: your default)
#
# It loads the plugin from this folder with --plugin-dir, so it tests your local,
# uncommitted edits, not the installed copy. Both sides run with --strict-mcp-config,
# so no MCP server's tool definitions are sent with every turn.

set -euo pipefail
# The results-tracker plugin, if installed, would copy outputs into results/ after each turn.
# These checks require that nothing appears outside the agent's own output folder, so switch it off.
export RESULTS_TRACKER=off

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$SCRIPT_DIR")"
OPENING="${1:-Why are delivery times feeling slower lately?}"
MAX_TURNS="${MAX_TURNS:-30}"
PERSONA_FILE="${PERSONA_FILE:-$SCRIPT_DIR/client-persona.md}"
AGENT="problem-screening-agent:problem-screener"

MODEL_ARGS=()
[[ -n "${MODEL:-}" ]] && MODEL_ARGS=(--model "$MODEL")

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR"
TRANSCRIPT="$RUN_DIR/transcript.md"

# Load a temporary copy of the plugin. Claude Code refuses writes inside a folder
# loaded with --plugin-dir, and test/runs/ lives inside this plugin.
PLUGIN_COPY="$(mktemp -d)/problem-screening-agent"
rsync -a --exclude test "$PLUGIN_DIR/" "$PLUGIN_COPY/"
trap 'rm -rf "$(dirname "$PLUGIN_COPY")"' EXIT

SCREENER_SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
CLIENT_SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
PERSONA="$(cat "$PERSONA_FILE")"

# --- the two sides ----------------------------------------------------------

screener() { # $1 = message, $2 = "first" on the opening turn
  local session_flag=(--resume "$SCREENER_SESSION")
  [[ "${2:-}" == "first" ]] && session_flag=(--session-id "$SCREENER_SESSION")
  # Runs inside the run folder, so the approved brief is saved to $RUN_DIR/briefs/.
  (cd "$RUN_DIR" && claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
    --plugin-dir "$PLUGIN_COPY" --agent "$AGENT" --allowedTools Write \
    "${session_flag[@]}" "$1" < /dev/null)
}

client() { # $1 = the screener's last message, $2 = "first" on the opening turn
  local session_flag=(--resume "$CLIENT_SESSION")
  [[ "${2:-}" == "first" ]] && session_flag=(--session-id "$CLIENT_SESSION")
  claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
    --system-prompt "$PERSONA" --tools "" \
    "${session_flag[@]}" \
    "The data scientist says:

$1

Reply as the client. Very concise: 3 words maximum." < /dev/null
}

# --- conversation loop -------------------------------------------------------

log() { printf '%s\n\n' "$1" >> "$TRANSCRIPT"; }

echo "Run $RUN_ID: transcript at $TRANSCRIPT"
log "# Screening test run $RUN_ID"
log "**Client:** $OPENING"
echo "CLIENT  > $OPENING"

reply="$(screener "$OPENING" first)"
turn=0
printf '%s' "$reply" > "$RUN_DIR/screener-$(printf %02d $turn).md"
(cd "$RUN_DIR" && find briefs -type f 2>/dev/null || true) > "$RUN_DIR/screener-$(printf %02d $turn).files"
log "**Screener:**

$reply"
echo "SCREENER> $(printf '%s' "$reply" | tail -n 1)"

status="max_turns"
while (( turn < MAX_TURNS )); do
  if printf '%s' "$reply" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"approved"'; then
    status="approved"
    break
  fi

  turn=$((turn + 1))
  if (( turn == 1 )); then answer="$(client "$reply" first)"; else answer="$(client "$reply")"; fi
  # The simulated client's model sometimes echoes control tags such as <thinking_mode>…</thinking_mode>; they
  # aren't part of its reply, so drop them before the agent sees it.
  answer="$(printf '%s' "$answer" | tr '\n' ' ' | perl -pe 's#<([a-z_]+)>[^<]*</\1>##g; s/^ +//; s/ +$//')"
  printf '%s' "$answer" > "$RUN_DIR/client-$(printf %02d $turn).txt"
  log "**Client:** $answer"
  echo "CLIENT  > $answer"

  reply="$(screener "$answer")"
  printf '%s' "$reply" > "$RUN_DIR/screener-$(printf %02d $turn).md"
  (cd "$RUN_DIR" && find briefs -type f 2>/dev/null || true) > "$RUN_DIR/screener-$(printf %02d $turn).files"
  log "**Screener:**

$reply"
  echo "SCREENER> $(printf '%s' "$reply" | tail -n 1)"
done

# --- checks -------------------------------------------------------------------

echo
echo "Ended: $status after $turn client replies"
# Record the screener's and the simulated client's token usage in the repo's usage.md.
python3 "$PLUGIN_DIR/../../tokenomics/token_usage.py" --quiet \
  --session "$SCREENER_SESSION" --session "$CLIENT_SESSION" || echo "Token usage not recorded."
python3 - "$RUN_DIR" "$PLUGIN_DIR/../.." <<'PY'
import glob, json, os, re, sys

run = sys.argv[1]
sys.path.insert(0, os.path.join(sys.argv[2], "test"))
import hitl_check as H
screener = [open(p).read() for p in sorted(glob.glob(os.path.join(run, "screener-*.md")))]
client = [open(p).read() for p in sorted(glob.glob(os.path.join(run, "client-*.txt")))]
label = re.compile(r"\[(Problem & context|Functional|Non-functional)\]")
results = []

def check(name, ok, detail=""):
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{(' - ' + detail) if detail else ''}")

# 1. The screener never asks more than one labelled question in a turn.
multi = [i for i, t in enumerate(screener) if len(label.findall(t)) > 1]
check("one question per turn", not multi, f"turns with several labels: {multi}" if multi else "")

# 2. The opening reply has no list of unknowns and asks one labelled question.
first = screener[0] if screener else ""
check("opening asks one labelled question", len(label.findall(first)) == 1)
check("opening has no 'don't know yet' list", "know yet" not in first.lower())

# 3. Functional and non-functional requirements were both covered.
labels = [m for t in screener for m in label.findall(t)]
check("asked a [Functional] question", "Functional" in labels)
check("asked a [Non-functional] question", "Non-functional" in labels)

# 4. The final brief parses and is approved.
blocks = re.findall(r"```json\s*(\{.*?\})\s*```", "\n".join(screener), re.S)
brief = None
if blocks:
    try:
        brief = json.loads(blocks[-1])
    except json.JSONDecodeError as e:
        check("final brief is valid JSON", False, str(e))
if brief is not None:
    check("final brief is valid JSON", True)
    check("brief status is approved", brief.get("status") == "approved", str(brief.get("status")))
    check("approval.approved is true", (brief.get("approval") or {}).get("approved") is True)
    with open(os.path.join(run, "brief.json"), "w") as f:
        json.dump(brief, f, indent=2)
elif not blocks:
    check("a JSON brief was produced", False)

# 5. The agent saved the approved brief to briefs/, and it matches the chat.
saved = sorted(glob.glob(os.path.join(run, "briefs", "*.json")))
check("brief saved to briefs/", len(saved) == 1, f"found {len(saved)} file(s)")
if saved:
    try:
        on_disk = json.load(open(saved[0]))
        check("saved brief is valid JSON", True, os.path.relpath(saved[0], run))
        check("saved brief is approved", on_disk.get("status") == "approved")
        if brief is not None:
            check("saved brief matches the brief in the chat", on_disk == brief)
    except json.JSONDecodeError as e:
        check("saved brief is valid JSON", False, str(e))

# 6. The simulated client stayed within 3 words.
long = [c for c in client if len(re.findall(r"[\w'-]+", c)) > 3]
check("client replies are 3 words or fewer", not long, f"too long: {long}" if long else "")

# 7. The two human feedback checkpoints. client[i] is the reply to screener[i].
cp1 = next((i for i, t in enumerate(screener) if H.CP1 in t), None)
func = next((i for i, t in enumerate(screener) if "[Functional]" in t), None)
check("checkpoint 1 is asked, before the requirement questions", cp1 is not None and (func is None or cp1 < func),
      f"checkpoint 1 at turn {cp1}, first [Functional] at {func}")
cp2 = next((i for i, t in enumerate(screener) if H.CP2 in t), None)
check("checkpoint 2 is asked with the agreed question", cp2 is not None and H.norm(H.CP2_QUESTION)[:60] in H.norm(screener[cp2]))
if cp2 is not None:
    fp = os.path.join(run, f"screener-{cp2:02d}.files")
    at_cp2 = open(fp).read().split() if os.path.exists(fp) else []
    check("the brief is saved only after checkpoint 2 is answered", not at_cp2, ", ".join(at_cp2))
H.record_checks(check, (brief or {}).get("human_feedback"),
                cp1_said=client[cp1] if cp1 is not None and cp1 < len(client) else None,
                cp2_said=client[cp2] if cp2 is not None and cp2 < len(client) else None, where="the brief")

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
PY
