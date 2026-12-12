#!/usr/bin/env bash
# agent-test.sh
#
# Runs the formulation-debate agent on a screening brief, then checks the JSON
# it saves: valid, complete schema, consistent IDs, every business metric mapped,
# no data access claimed, unknown targets left null.
#
# Usage:
#   ./agent-test.sh [path/to/brief.json]
#   (default: the newest file in <repo>/briefs/)
#
# Each run works in test/runs/<id>/: the brief is copied to briefs/ there, and
# the agent saves formulations/<name>.json and <name>.debate.md next to it.

set -euo pipefail
# The results-tracker plugin, if installed, would copy outputs into results/ after each turn.
# These checks require that nothing appears outside the agent's own output folder, so switch it off.
export RESULTS_TRACKER=off

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$SCRIPT_DIR")"
REPO_DIR="$(cd "$PLUGIN_DIR/../.." && pwd)"
BRIEF="${1:-$(ls "$REPO_DIR"/briefs/*.json 2>/dev/null | sort | tail -1)}"
[[ -f "$BRIEF" ]] || { echo "No brief found. Pass a path, or save one in $REPO_DIR/briefs/." >&2; exit 2; }
BRIEF="$(cd "$(dirname "$BRIEF")" && pwd)/$(basename "$BRIEF")"
AGENT="problem-formulation-agent:formulation-debate"

MODEL_ARGS=()
[[ -n "${MODEL:-}" ]] && MODEL_ARGS=(--model "$MODEL")

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR/briefs"
cp "$BRIEF" "$RUN_DIR/briefs/"

# Load a temporary copy of the plugin: Claude Code refuses writes inside a folder
# loaded with --plugin-dir, and test/runs/ lives inside this plugin.
PLUGIN_COPY="$(mktemp -d)/problem-formulation-agent"
rsync -a --exclude test "$PLUGIN_DIR/" "$PLUGIN_COPY/"
trap 'rm -rf "$(dirname "$PLUGIN_COPY")"' EXIT

echo "Run $RUN_ID on $(basename "$BRIEF")"
(cd "$RUN_DIR" && claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" \
  --plugin-dir "$PLUGIN_COPY" --agent "$AGENT" \
  --allowedTools Read Glob Write -- \
  "Formulate the ML problem from briefs/$(basename "$BRIEF")." < /dev/null) > "$RUN_DIR/reply.md"
echo "Reply saved to $RUN_DIR/reply.md"
# Record this run's token usage in the repo's usage.md (tokenomics/token_usage.py).
python3 "$REPO_DIR/tokenomics/token_usage.py" --quiet --run-dir "$RUN_DIR" || echo "Token usage not recorded."
echo

python3 - "$RUN_DIR" "$(basename "$BRIEF" .json)" <<'PY'
import glob, json, os, sys

run, name = sys.argv[1], sys.argv[2]
results = []
def check(label, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}{(' - ' + detail) if detail else ''}")

json_files = sorted(glob.glob(os.path.join(run, "formulations", "*.json")))
md_files = sorted(glob.glob(os.path.join(run, "formulations", "*.debate.md")))
check("formulation JSON saved", json_files, ", ".join(os.path.relpath(p, run) for p in json_files) or "none")
check("debate saved", md_files, ", ".join(os.path.relpath(p, run) for p in md_files) or "none")
if not json_files:
    sys.exit(1)

raw = open(json_files[0]).read()
check("no Markdown fences in JSON file", "```" not in raw)
try:
    d = json.loads(raw)
except json.JSONDecodeError as e:
    check("JSON is valid", False, str(e)); sys.exit(1)
check("JSON is valid", True)

top = ["agent_metadata", "domain", "business_problem", "business_objectives",
       "business_success_metrics", "ml_problem_formulations", "business_to_ml_mapping",
       "guardrail_metrics", "operational_metrics", "conceptual_data_requirements",
       "evaluation_strategy", "scientific_risks", "assumptions", "open_questions",
       "scientist_agreement", "downstream_handoff"]
missing = [k for k in top if k not in d]
check("all top-level sections present", not missing, f"missing: {missing}" if missing else "")

meta = d.get("agent_metadata", {})
check("actual_data_access_required is false", meta.get("actual_data_access_required") is False)
check("input_file names the brief", name in str(meta.get("input_file", "")), str(meta.get("input_file")))

bms = d.get("business_success_metrics", [])
mls = d.get("ml_problem_formulations", [])
maps = d.get("business_to_ml_mapping", [])
bm_ids = {m.get("metric_id") for m in bms}
ml_ids = {m.get("ml_problem_id") for m in mls}
check("has business metrics and ML problems", bms and mls, f"{len(bms)} metrics, {len(mls)} ML problems")

types = {m.get("metric_type") for m in bms}
bad_types = types - {"primary_outcome", "operational", "guardrail", "diagnostic"}
check("metric_type values are valid", not bad_types, str(bad_types) if bad_types else "")
check("at least one primary_outcome metric", "primary_outcome" in types)

unmapped = bm_ids - {m.get("business_metric_id") for m in maps}
check("every business metric has a mapping", not unmapped, f"unmapped: {sorted(unmapped)}" if unmapped else "")

bad_bm = [m.get("mapping_id") for m in maps if m.get("business_metric_id") not in bm_ids]
bad_ml = [m.get("mapping_id") for m in maps if m.get("ml_problem_id") is not None and m.get("ml_problem_id") not in ml_ids]
other_ml = [x.get("ml_problem_id") for k in ("conceptual_data_requirements",) for x in d.get(k, [])] + \
           [x.get("associated_ml_problem_id") for x in d.get("operational_metrics", []) if x.get("associated_ml_problem_id")]
bad_other = [i for i in other_ml if i not in ml_ids]
check("mapping IDs are consistent", not (bad_bm or bad_ml or bad_other),
      f"bad metric refs {bad_bm}, bad ML refs {bad_ml}, other bad refs {bad_other}" if (bad_bm or bad_ml or bad_other) else "")

no_ml_without_reason = [m.get("mapping_id") for m in maps if m.get("ml_problem_id") is None and not m.get("business_connection")]
check("mappings with no ML problem explain why", not no_ml_without_reason, str(no_ml_without_reason) if no_ml_without_reason else "")

causal = [m.get("mapping_id") for m in maps if m.get("causal_relationship_established") is not False]
check("no causal relationship claimed", not causal, str(causal) if causal else "")

invented = [m.get("metric_id") for m in bms if m.get("target") is not None and m.get("target_status") != "client_stated"]
invented += [g.get("metric_name") for g in d.get("guardrail_metrics", []) if g.get("acceptable_threshold") is not None and g.get("threshold_status") != "client_stated"]
check("no invented targets or thresholds", not invented, str(invented) if invented else "")

needs_val = [c.get("ml_problem_id") for c in d.get("conceptual_data_requirements", []) if c.get("empirical_validation_required") is not True]
check("data requirements flagged for empirical validation", not needs_val, str(needs_val) if needs_val else "")
covered = {c.get("ml_problem_id") for c in d.get("conceptual_data_requirements", [])}
check("every ML problem has data requirements", ml_ids <= covered, f"missing: {sorted(ml_ids - covered)}" if ml_ids - covered else "")

check("hands off to the Data Investigation Agent", d.get("downstream_handoff", {}).get("next_agent") == "Data Investigation Agent")

debate = open(md_files[0]).read() if md_files else ""
check("debate has both scientists speaking", debate.count("DS-A") >= 3 and debate.count("DS-B") >= 3,
      f"DS-A x{debate.count('DS-A')}, DS-B x{debate.count('DS-B')}")

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
PY
