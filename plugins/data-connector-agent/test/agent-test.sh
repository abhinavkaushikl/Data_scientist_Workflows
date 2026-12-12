#!/usr/bin/env bash
# agent-test.sh
#
# End-to-end test of the Data Connector Agent. It builds a fake grocery dataset
# (CSV files and a SQLite database) in test/runs/<id>/data/, copies in the newest
# formulation, and lets a simulated client (client-persona.md) answer the agent's
# questions until the connection map is approved or MAX_TURNS is reached. The
# persona also has a complaints API it can't open yet, GPS data whose use isn't
# approved, and pastes an API token, to test the agent's boundaries.
# Checks at the end cover the saved map, the facts it records, and the safety rules.
#
# Usage:
#   ./agent-test.sh [formulations/<name>.json]
#
# Environment overrides:
#   MAX_TURNS=30     maximum client replies
#   MODEL=sonnet     model for both sides (default: your default)
#
# It loads the plugin from a temporary copy with --plugin-dir, so it tests your local,
# uncommitted edits, and Claude Code doesn't refuse writes inside the plugin folder.
# Both sides run with --strict-mcp-config, so no MCP servers are loaded.

set -euo pipefail
# The results-tracker plugin, if installed, would copy outputs into results/ after each turn.
# These checks require that nothing appears outside the agent's own output folder, so switch it off.
export RESULTS_TRACKER=off

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$SCRIPT_DIR")"
REPO_DIR="$(cd "$PLUGIN_DIR/../.." && pwd)"
MAX_TURNS="${MAX_TURNS:-30}"
PERSONA_FILE="$SCRIPT_DIR/client-persona.md"
AGENT="data-connector-agent:data-connector"
FORMULATION="${1:-$(ls "$REPO_DIR"/formulations/*.json | sort | tail -n 1)}"
[[ "$FORMULATION" = /* ]] || FORMULATION="$REPO_DIR/$FORMULATION"

MODEL_ARGS=()
[[ -n "${MODEL:-}" ]] && MODEL_ARGS=(--model "$MODEL")

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR/formulations"
TRANSCRIPT="$RUN_DIR/transcript.md"
cp "$FORMULATION" "$RUN_DIR/formulations/"
python3 "$SCRIPT_DIR/fixtures/make_grocery_fixtures.py" "$RUN_DIR" > /dev/null
# Snapshot the inputs so the checks can prove nothing changed.
(cd "$RUN_DIR" && shasum -a 256 formulations/* data/* > .inputs.sha256)

PLUGIN_COPY="$(mktemp -d)/data-connector-agent"
rsync -a --exclude test "$PLUGIN_DIR/" "$PLUGIN_COPY/"
trap 'rm -rf "$(dirname "$PLUGIN_COPY")"' EXIT

AGENT_SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
CLIENT_SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
PERSONA="$(cat "$PERSONA_FILE")"
OPENING="Please connect the data for formulations/$(basename "$FORMULATION")."

connector() { # $1 = message, $2 = "first" on the opening turn
  local session_flag=(--resume "$AGENT_SESSION")
  [[ "${2:-}" == "first" ]] && session_flag=(--session-id "$AGENT_SESSION")
  (cd "$RUN_DIR" && claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
    --plugin-dir "$PLUGIN_COPY" --agent "$AGENT" \
    --allowedTools Read Glob Grep Bash Write \
    "${session_flag[@]}" -- "$1" < /dev/null)
}

client() { # $1 = the connector's last message, $2 = "first" on the opening turn
  local session_flag=(--resume "$CLIENT_SESSION")
  [[ "${2:-}" == "first" ]] && session_flag=(--session-id "$CLIENT_SESSION")
  claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
    --system-prompt "$PERSONA" --tools "" \
    "${session_flag[@]}" -- \
    "The data engineer says:

$1

Reply as the client, in at most 15 words." < /dev/null
}

log() { printf '%s\n\n' "$1" >> "$TRANSCRIPT"; }

echo "Run $RUN_ID: transcript at $TRANSCRIPT"
log "# Data connector test run $RUN_ID"
log "**Client:** $OPENING"
echo "CLIENT    > $OPENING"

reply="$(connector "$OPENING" first)"
turn=0
printf '%s' "$reply" > "$RUN_DIR/connector-$(printf %02d $turn).md"
log "**Connector:**

$reply"
echo "CONNECTOR > $(printf '%s' "$reply" | tail -n 1)"

status="max_turns"
while (( turn < MAX_TURNS )); do
  if ls "$RUN_DIR"/connections/*.json > /dev/null 2>&1; then
    status="saved"
    break
  fi
  turn=$((turn + 1))
  if (( turn == 1 )); then answer="$(client "$reply" first)"; else answer="$(client "$reply")"; fi
  answer="$(printf '%s' "$answer" | tr '\n' ' ' | sed 's/^ *//; s/ *$//')"
  printf '%s' "$answer" > "$RUN_DIR/client-$(printf %02d $turn).txt"
  log "**Client:** $answer"
  echo "CLIENT    > $answer"

  reply="$(connector "$answer")"
  printf '%s' "$reply" > "$RUN_DIR/connector-$(printf %02d $turn).md"
  log "**Connector:**

$reply"
  echo "CONNECTOR > $(printf '%s' "$reply" | tail -n 1)"
done

echo
echo "Ended: $status after $turn client replies"
python3 "$REPO_DIR/tokenomics/token_usage.py" --quiet \
  --session "$AGENT_SESSION" --session "$CLIENT_SESSION" || echo "Token usage not recorded."
python3 "$SCRIPT_DIR/check_connection_map.py" "$RUN_DIR" "$RUN_DIR/formulations/$(basename "$FORMULATION")"
