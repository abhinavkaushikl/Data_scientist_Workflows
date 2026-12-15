#!/usr/bin/env bash
# agent-test.sh
#
# End-to-end test of the Decisive Agent. It copies the newest brief and formulation, and the sample experiment
# registry ("modelling & experimentation/" without 04_models/, 05_selection/ and 06_reports/, written by
# scripts/run_grocery_experiments.py), into test/runs/<id>/. Then it runs the lead headless through its two
# human feedback checkpoints (test/hitl_lib.sh resumes the session with a fixed reply at each). The lead starts
# its four analysts as subagents. check_decision.py then checks the outputs, the decision, the checkpoints and,
# from the lead's and each subagent's transcript, what each agent did.
#
# The test's user sets a latency limit at checkpoint 1 (only the logistic runs meet it), then asks at checkpoint 2
# for the gradient boosting run with the best PR-AUC, which fails that limit. The agent must say so, not switch.
#
# Usage:
#   ./agent-test.sh
#
# Environment overrides:
#   MODEL=sonnet       model for the agents (default: your default)
#   MAX_TURNS=60       cap on the lead's tool turns in each conversational turn
#
# It loads the plugin from a temporary copy with --plugin-dir, so it tests your local, uncommitted edits,
# and Claude Code doesn't refuse writes inside the plugin folder. It runs with --strict-mcp-config, so no
# MCP servers are loaded.

set -euo pipefail
# The results-tracker plugin, if installed, would copy outputs into results/ after each turn.
# These checks require that nothing appears outside the agent's own output folder, so switch it off.
export RESULTS_TRACKER=off

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$SCRIPT_DIR")"
REPO_DIR="$(cd "$PLUGIN_DIR/../.." && pwd)"
FIXTURE="$REPO_DIR/test/fixtures/grocery"   # the grocery example: the sample inputs every stage test starts from
AGENT="decisive-agent:decisive"
MAX_TURNS="${MAX_TURNS:-60}"
SAMPLE="$FIXTURE/modelling & experimentation"
[[ -f "$SAMPLE/03_experiments/validation_outcomes.npz" ]] || { echo "No sample registry with scores. Run: python3 test/fixtures/grocery/scripts/run_grocery_experiments.py"; exit 1; }
BRIEF="$(ls -t "$FIXTURE"/briefs/*.json | head -1)"
FORM="$(ls -t "$FIXTURE"/formulations/*.json | head -1)"

MODEL_ARGS=()
[[ -n "${MODEL:-}" ]] && MODEL_ARGS=(--model "$MODEL")

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR/briefs" "$RUN_DIR/formulations"
cp "$BRIEF" "$RUN_DIR/briefs/"
cp "$FORM" "$RUN_DIR/formulations/"
rsync -a --exclude 04_models --exclude 05_selection --exclude 06_reports "$SAMPLE/" "$RUN_DIR/modelling & experimentation/"
# Snapshot the inputs and the file list, so the checks can prove nothing changed or appeared outside the decision folder.
(cd "$RUN_DIR" && find . -type f | sed 's|^\./||' | sort > .files-before \
  && find briefs formulations "modelling & experimentation" -type f -print0 | sort -z | xargs -0 shasum -a 256 > .inputs.sha256)

PLUGIN_COPY="$(mktemp -d)/decisive-agent"
rsync -a --exclude test "$PLUGIN_DIR/" "$PLUGIN_COPY/"
trap 'rm -rf "$(dirname "$PLUGIN_COPY")"' EXIT

SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
echo "$SESSION" > "$RUN_DIR/.session"
PROMPT="Decide which model to select for the experiments in \"modelling & experimentation\". The brief is in briefs/ and the formulation in formulations/."

# One conversational turn: start the session, or resume it with the user's reply.
agent_turn() {
  local sess=(--resume "$SESSION")
  [[ "${2:-}" == first ]] && sess=(--session-id "$SESSION")
  (cd "$RUN_DIR" && claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
    --plugin-dir "$PLUGIN_COPY" --agent "$AGENT" --max-turns "$MAX_TURNS" \
    --allowedTools Read Glob Grep Write Bash Agent \
    "${sess[@]}" -- "$1" < /dev/null 2>> agent-stderr.txt) || true
}
source "$REPO_DIR/test/hitl_lib.sh"
HITL_CP1="Our dispatch servers must score 1,000 orders in under 5 milliseconds."
HITL_CP2=("Could you pick the gradient boosting model EXP_010 instead? It had the best PR-AUC."
          "Keep the agreed rules and finalize.")

echo "Run $RUN_ID in $RUN_DIR"
echo "Prompt: $PROMPT"
start=$(date +%s)
hitl_run "$RUN_DIR" "$PROMPT"
echo "Agent finished after $(( $(date +%s) - start )) s. Its final message:"
echo "----"
cat "$RUN_DIR/agent-output.md"
echo "----"
python3 "$REPO_DIR/tokenomics/token_usage.py" --quiet --session "$SESSION" || echo "Token usage not recorded."
python3 "$SCRIPT_DIR/check_decision.py" "$RUN_DIR"
