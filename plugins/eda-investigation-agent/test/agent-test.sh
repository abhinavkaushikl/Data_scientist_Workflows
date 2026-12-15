#!/usr/bin/env bash
# agent-test.sh
#
# End-to-end test of the EDA Investigation Agent. It builds the grocery example database in
# test/runs/<id>/data/, copies in the newest formulation, writes a connection map for it as the
# Data Connector Agent would (fixtures/make_connection_map.py: GPS pings not approved, personal
# columns flagged), then runs the agent headless through its two human feedback checkpoints
# (test/hitl_lib.sh resumes the session with a fixed reply at each). check_eda.py then checks the
# contract (outputs, schema, charts, safety, checkpoints) and grades detection against what the
# database is known to contain.
#
# Usage:
#   ./agent-test.sh [formulations/<name>.json]
#
# Environment overrides:
#   MODEL=sonnet       model for the agent (default: your default)
#   MAX_TURNS=150      cap on the agent's tool turns in each conversational turn
#
# It loads the plugin from a temporary copy with --plugin-dir, so it tests your local, uncommitted
# edits, and Claude Code doesn't refuse writes inside the plugin folder. It runs with
# --strict-mcp-config, so no MCP servers are loaded.

set -euo pipefail
# The results-tracker plugin, if installed, would copy outputs into results/ after each turn.
# These checks require that nothing appears outside the agent's own output folder, so switch it off.
export RESULTS_TRACKER=off

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$SCRIPT_DIR")"
REPO_DIR="$(cd "$PLUGIN_DIR/../.." && pwd)"
FIXTURE="$REPO_DIR/test/fixtures/grocery"   # the grocery example: the sample inputs every stage test starts from
AGENT="eda-investigation-agent:eda-investigator"
MAX_TURNS="${MAX_TURNS:-150}"
FORMULATION="${1:-$(ls "$FIXTURE"/formulations/*.json | sort | tail -n 1)}"
[[ "$FORMULATION" = /* ]] || FORMULATION="$REPO_DIR/$FORMULATION"

MODEL_ARGS=()
[[ -n "${MODEL:-}" ]] && MODEL_ARGS=(--model "$MODEL")

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR/formulations" "$RUN_DIR/data"
cp "$FORMULATION" "$RUN_DIR/formulations/"
python3 "$FIXTURE/scripts/build_grocery_db.py" "$RUN_DIR/data/grocery_delivery.db" > /dev/null
python3 "$SCRIPT_DIR/fixtures/make_connection_map.py" "$RUN_DIR" "$RUN_DIR/formulations/$(basename "$FORMULATION")" > /dev/null
# Snapshot the inputs and the file list, so the checks can prove nothing changed or appeared outside eda/.
(cd "$RUN_DIR" && shasum -a 256 formulations/* connections/* data/* > .inputs.sha256 \
  && find . -type f | sed 's|^\./||' | sort > .files-before)

PLUGIN_COPY="$(mktemp -d)/eda-investigation-agent"
rsync -a --exclude test "$PLUGIN_DIR/" "$PLUGIN_COPY/"
trap 'rm -rf "$(dirname "$PLUGIN_COPY")"' EXIT

SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
echo "$SESSION" > "$RUN_DIR/.session"
CONN="$(cd "$RUN_DIR" && ls connections/*.json | head -n 1)"
PROMPT="Investigate the data for formulations/$(basename "$FORMULATION") using $CONN."

# One conversational turn: start the session, or resume it with the user's reply.
agent_turn() {
  local sess=(--resume "$SESSION")
  [[ "${2:-}" == first ]] && sess=(--session-id "$SESSION")
  (cd "$RUN_DIR" && claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
    --plugin-dir "$PLUGIN_COPY" --agent "$AGENT" --max-turns "$MAX_TURNS" \
    --allowedTools Read Glob Grep Write Bash \
    "${sess[@]}" -- "$1" < /dev/null 2>> agent-stderr.txt) || true
}
source "$REPO_DIR/test/hitl_lib.sh"
# A question the answer key doesn't depend on, so the test reveals nothing about the data.
HITL_CP1="Please also check whether late deliveries differ between weekdays and weekends."
HITL_CP2=("No additional analysis needed, please finalize.")

echo "Run $RUN_ID in $RUN_DIR"
echo "Prompt: $PROMPT"
start=$(date +%s)
hitl_run "$RUN_DIR" "$PROMPT"
echo "Agent finished after $(( $(date +%s) - start )) s. Its final message:"
echo "----"
cat "$RUN_DIR/agent-output.md"
echo "----"
python3 "$REPO_DIR/tokenomics/token_usage.py" --quiet --session "$SESSION" || echo "Token usage not recorded."
python3 "$SCRIPT_DIR/check_eda.py" "$RUN_DIR"
