#!/usr/bin/env bash
# e2e-test.sh
#
# Runs the real orchestrator with real agents: stages 2 and 3 (the formulation debate and the explainer), from
# the newest sample brief, through all four checkpoints, with the test user's answers on stdin. It checks that the
# orchestrator stopped at each checkpoint and passed the answer on, saw each output saved, handed the new
# formulation to the explainer, and that each record keeps the answers verbatim.
#
# Usage:
#   ./e2e-test.sh [path/to/brief.json]
#   MODEL=sonnet ./e2e-test.sh       optional model override
#
# Each run works in test/runs/<id>/. About $4 to $6 at API list prices.

set -euo pipefail
export RESULTS_TRACKER=off

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$SCRIPT_DIR")"
REPO_DIR="$(cd "$PLUGIN_DIR/../.." && pwd)"
FIXTURE="$REPO_DIR/test/fixtures/grocery"   # the grocery example: the sample inputs every stage test starts from
BRIEF="${1:-$(ls "$FIXTURE"/briefs/*.json 2>/dev/null | sort | tail -1)}"
[[ -f "$BRIEF" ]] || { echo "No brief found." >&2; exit 2; }
BRIEF="$(cd "$(dirname "$BRIEF")" && pwd)/$(basename "$BRIEF")"

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR/briefs"
cp "$BRIEF" "$RUN_DIR/briefs/"

# Temporary plugin copies: Claude Code refuses writes inside a folder loaded with --plugin-dir.
COPIES="$(mktemp -d)"
trap 'rm -rf "$COPIES"' EXIT
for p in problem-formulation-agent formulation-explainer-agent; do
  rsync -a --exclude test "$REPO_DIR/plugins/$p/" "$COPIES/$p/"
done

# The test user's answers, the same as each agent's own harness gives. Extra lines cover a follow-up question.
CP1_FORM="Please have the scientists challenge whether a model is needed at all, or whether a simple rule would do."
CP2_FORM="No changes, please finalize."
CP1_EXPL="The readers are dispatch managers, so keep it non-technical and explain every metric in plain words."
CP2_EXPL="No further changes. Please finalize."
printf '%s\n' "$CP1_FORM" "$CP2_FORM" "$CP1_EXPL" "$CP2_EXPL" > "$RUN_DIR/answers.txt"

echo "Run $RUN_ID on $(basename "$BRIEF")"
ARGS=(--from formulation --until explainer --claude-arg=--strict-mcp-config
      --claude-arg=--plugin-dir "--claude-arg=$COPIES/problem-formulation-agent"
      --claude-arg=--plugin-dir "--claude-arg=$COPIES/formulation-explainer-agent")
[[ -n "${MODEL:-}" ]] && ARGS+=(--model "$MODEL")
set +e
(cd "$RUN_DIR" && python3 "$PLUGIN_DIR/scripts/orchestrate.py" "${ARGS[@]}" < answers.txt > orchestrator-output.txt 2>&1)
CODE=$?
set -e
echo "Orchestrator exit code: $CODE"
tail -5 "$RUN_DIR/orchestrator-output.txt"

set +e
python3 - "$RUN_DIR" "$CODE" "$REPO_DIR" "$CP1_FORM" "$CP2_FORM" "$CP1_EXPL" <<'EOF'
import glob, json, os, re, sys
run, code, repo, cp1_form, cp2_form, cp1_expl = sys.argv[1], int(sys.argv[2]), sys.argv[3], *sys.argv[4:7]
sys.path.insert(0, os.path.join(repo, "test"))
import hitl_check as H
results = []
def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok or not detail else f"  ({str(detail)[:300]})"))

out = open(os.path.join(run, "orchestrator-output.txt")).read()
run_id = open(os.path.join(run, ".pipeline", "current")).read().strip()
sdir = os.path.join(run, ".pipeline", run_id)
st = json.load(open(os.path.join(sdir, "state.json")))
s = st["stages"]
print("Orchestrator")
check("exit code 0, stopped after the explainer as asked", code == 0 and "Stopped after" in out, out[-400:])
check("screening skipped; formulation handed off; explainer finalized",
      s["screening"]["status"] == "SKIPPED" and s["formulation"]["status"] == "HANDED_OFF"
      and s["explainer"]["status"] == "FINALIZED", {n: s[n]["status"] for n in ("screening", "formulation", "explainer")})
form, expl = s["formulation"].get("output"), s["explainer"].get("output")
check("the formulation's output is a new formulations/*.json", form and form.startswith("formulations/")
      and os.path.exists(os.path.join(run, form)), form)
check("the explainer's output is a new explanations/*.html", expl and expl.startswith("explanations/")
      and os.path.exists(os.path.join(run, expl)), expl)
check("the explainer was given the formulation this run produced", s["explainer"]["inputs"].get("formulation") == form,
      s["explainer"]["inputs"])
for n in ("formulation", "explainer"):
    turns = sorted(glob.glob(os.path.join(sdir, n, "turn-*.md")))
    texts = [open(t).read() for t in turns]
    users = [open(u).read() for u in sorted(glob.glob(os.path.join(sdir, n, "user-*.txt")))]
    i1 = next((i for i, t in enumerate(texts) if H.CP1 in t), None)
    i2 = next((i for i, t in enumerate(texts) if H.CP2 in t), None)
    check(f"{n}: stopped at checkpoint 1, then at checkpoint 2", i1 == 0 and i2 is not None and i2 > i1,
          [t[:80] for t in texts])
    check(f"{n}: checkpoint 2 asked the agreed question", i2 is not None and H.norm(H.CP2_QUESTION) in H.norm(texts[i2]))
    check(f"{n}: each answer was sent once, in order", users[:2] == ([cp1_form, cp2_form] if n == "formulation"
          else [cp1_expl, "No further changes. Please finalize."]), users)
    check(f"{n}: one session, resumed for each answer", s[n]["session_started"] and s[n]["turns"] == len(texts))
    check(f"{n}: no warnings from the output check", not s[n].get("warnings"), s[n].get("warnings"))
check("checkpoints were labelled for the user", out.count("checkpoint 1 of 2") >= 2 and out.count("checkpoint 2 of 2") >= 2)
check("progress lines showed the agents' tool calls", "    · Write formulations/" in out and "    · Write explanations/" in out)
print("Records")
f = json.load(open(os.path.join(run, form)))
H.record_checks(check, f.get("human_feedback"), cp1_form, cp2_form, where="the formulation")
html = open(os.path.join(run, expl)).read()
check("the explainer's page shows 'What you asked for' with the user's words",
      "What you asked for" in html and "dispatch managers" in html)
cost = sum(s[n].get("cost_usd", 0) for n in s)
print(f"\nAgent cost: ${cost:.2f}")
print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
EOF
STATUS=$?
python3 "$REPO_DIR/tokenomics/token_usage.py" > /dev/null 2>&1 || true
exit $STATUS
