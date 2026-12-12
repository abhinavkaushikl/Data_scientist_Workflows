#!/usr/bin/env bash
# agent-test.sh
#
# End-to-end test of the Experimentation DAG Agent. It copies the sample experiment registry
# ("modelling & experimentation/" at the repo root, written by scripts/run_grocery_experiments.py from
# real scikit-learn runs on the grocery database) into test/runs/<id>/, without its 06_reports/, then runs
# the agent headless once. It needs no client: the agent is autonomous. check_dag.py then checks the
# outputs, the summary and what the agent did.
#
# Usage:
#   ./agent-test.sh
#
# Environment overrides:
#   MODEL=sonnet       model for the agent (default: your default)
#   MAX_TURNS=40       cap on the agent's turns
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
AGENT="experimentation-dag-agent:experimentation-dag"
MAX_TURNS="${MAX_TURNS:-40}"
SAMPLE="$REPO_DIR/modelling & experimentation"
[[ -f "$SAMPLE/03_experiments/registry.jsonl" ]] || { echo "No sample registry. Run: python3 scripts/run_grocery_experiments.py"; exit 1; }

MODEL_ARGS=()
[[ -n "${MODEL:-}" ]] && MODEL_ARGS=(--model "$MODEL")

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR"
rsync -a --exclude 06_reports "$SAMPLE/" "$RUN_DIR/modelling & experimentation/"
# Snapshot the inputs and the file list, so the checks can prove nothing changed or appeared outside 06_reports/.
(cd "$RUN_DIR" && find . -type f | sed 's|^\./||' | sort > .files-before \
  && find "modelling & experimentation" -type f -print0 | sort -z | xargs -0 shasum -a 256 > .inputs.sha256)

PLUGIN_COPY="$(mktemp -d)/experimentation-dag-agent"
rsync -a --exclude test "$PLUGIN_DIR/" "$PLUGIN_COPY/"
trap 'rm -rf "$(dirname "$PLUGIN_COPY")"' EXIT

SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
PROMPT="Build the experimentation DAG for the experiment registry in \"modelling & experimentation\"."

echo "Run $RUN_ID in $RUN_DIR"
echo "Prompt: $PROMPT"
start=$(date +%s)
set +e
(cd "$RUN_DIR" && claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
  --plugin-dir "$PLUGIN_COPY" --agent "$AGENT" --max-turns "$MAX_TURNS" \
  --allowedTools Read Glob Write Bash \
  --session-id "$SESSION" -- "$PROMPT" < /dev/null > agent-output.md 2> agent-stderr.txt)
code=$?
set -e
echo "Agent exited with $code after $(( $(date +%s) - start )) s. Its final message:"
echo "----"
cat "$RUN_DIR/agent-output.md"
echo "----"
echo "$SESSION" > "$RUN_DIR/.session"
python3 "$REPO_DIR/tokenomics/token_usage.py" --quiet --session "$SESSION" || echo "Token usage not recorded."
python3 "$SCRIPT_DIR/check_dag.py" "$RUN_DIR"
