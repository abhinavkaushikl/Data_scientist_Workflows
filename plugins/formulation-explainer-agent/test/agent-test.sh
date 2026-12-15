#!/usr/bin/env bash
# agent-test.sh
#
# Runs the formulation-explainer agent on a formulation JSON, through its two
# human feedback checkpoints (test/hitl_lib.sh resumes the session with a fixed
# reply at each), then checks the HTML it saves: the standard template with only its title and data block
# changed, valid content JSON, every ID and every open question, risk and
# assumption preserved, no algorithms the JSON doesn't name, and the
# formulation JSON itself left byte-for-byte unchanged; and the checkpoints: it
# stopped before working and before saving, kept the user's words in the content's
# human_feedback record, and the page shows them under "What you asked for".
#
# Usage:
#   ./agent-test.sh [path/to/formulation.json]
#   (default: the newest .json in <repo>/formulations/)
#
# Each run works in test/runs/<id>/: the JSON is copied to formulations/ there,
# and the agent saves explanations/<name>.html next to it.

set -euo pipefail
# The results-tracker plugin, if installed, would copy outputs into results/ after each turn.
# These checks require that nothing appears outside the agent's own output folder, so switch it off.
export RESULTS_TRACKER=off

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$SCRIPT_DIR")"
REPO_DIR="$(cd "$PLUGIN_DIR/../.." && pwd)"
FIXTURE="$REPO_DIR/test/fixtures/grocery"   # the grocery example: the sample inputs every stage test starts from
SRC="${1:-$(ls "$FIXTURE"/formulations/*.json 2>/dev/null | sort | tail -1)}"
[[ -f "$SRC" ]] || { echo "No formulation found. Pass a path, or save one in $FIXTURE/formulations/." >&2; exit 2; }
SRC="$(cd "$(dirname "$SRC")" && pwd)/$(basename "$SRC")"
AGENT="formulation-explainer-agent:formulation-explainer"

MODEL_ARGS=()
[[ -n "${MODEL:-}" ]] && MODEL_ARGS=(--model "$MODEL")

RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="$SCRIPT_DIR/runs/$RUN_ID"
mkdir -p "$RUN_DIR/formulations"
cp "$SRC" "$RUN_DIR/formulations/"

# Load a temporary copy of the plugin: Claude Code refuses writes inside a folder
# loaded with --plugin-dir, and test/runs/ lives inside this plugin.
PLUGIN_COPY="$(mktemp -d)/formulation-explainer-agent"
rsync -a --exclude test "$PLUGIN_DIR/" "$PLUGIN_COPY/"
trap 'rm -rf "$(dirname "$PLUGIN_COPY")"' EXIT

SESSION="$(uuidgen | tr '[:upper:]' '[:lower:]')"
echo "$SESSION" > "$RUN_DIR/.session"
# One conversational turn: start the session, or resume it with the user's reply.
agent_turn() {
  local sess=(--resume "$SESSION")
  [[ "${2:-}" == first ]] && sess=(--session-id "$SESSION")
  (cd "$RUN_DIR" && claude -p "${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}" --strict-mcp-config \
    --plugin-dir "$PLUGIN_COPY" --agent "$AGENT" \
    --allowedTools Read Glob Write "${sess[@]}" -- "$1" < /dev/null 2>> agent-stderr.txt) || true
}
source "$REPO_DIR/test/hitl_lib.sh"
HITL_CP1="The readers are dispatch managers, so keep it non-technical and explain every metric in plain words."
HITL_CP2=()

echo "Run $RUN_ID on $(basename "$SRC")"
hitl_run "$RUN_DIR" "Explain the formulation in formulations/$(basename "$SRC") as an HTML report."
cp "$RUN_DIR/agent-output.md" "$RUN_DIR/reply.md"
echo "Reply saved to $RUN_DIR/reply.md"
# Record this run's token usage in the repo's usage.md (tokenomics/token_usage.py).
python3 "$REPO_DIR/tokenomics/token_usage.py" --quiet --run-dir "$RUN_DIR" || echo "Token usage not recorded."
echo

python3 - "$RUN_DIR" "$SRC" "$PLUGIN_DIR/templates/report-template.html" "$REPO_DIR" <<'PY'
import glob, hashlib, json, os, re, shutil, subprocess, sys

run, src, tpl_path = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(sys.argv[4], "test"))
import hitl_check as H
name = os.path.basename(src)
results = []
def check(label, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}{(' - ' + detail) if detail else ''}")

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
copy = os.path.join(run, "formulations", name)
check("formulation JSON left unchanged", sha(copy) == sha(src))
others = [p for p in glob.glob(os.path.join(run, "formulations", "*")) if p != copy]
check("no other files written to formulations/", not others, ", ".join(map(os.path.basename, others)))

pages = sorted(glob.glob(os.path.join(run, "explanations", "*.html")))
check("HTML report saved", pages, ", ".join(os.path.relpath(p, run) for p in pages) or "none")
if not pages:
    sys.exit(1)
raw, tpl = open(pages[0]).read(), open(tpl_path).read()
d = json.load(open(src))

check("starts with <!DOCTYPE html>", raw.lstrip().lower().startswith("<!doctype html>"))
START, END = "<!-- REPORT-DATA:START -->", "<!-- REPORT-DATA:END -->"
has = START in raw and END in raw
check("data block markers present", has)
if not has:
    sys.exit(1)
strip = lambda h: re.sub(r"<title>.*?</title>", "<title></title>", h[:h.index(START)], flags=re.S) + h[h.index(END):]
check("everything outside the data block and <title> matches the template", strip(raw) == strip(tpl))
title = (re.search(r"<title>(.*?)</title>", raw, re.S) or [None, ""])[1].strip()
check("<title> set to a short name", title and title != "Formulation Report" and len(title.split()) <= 6, title)

block = raw[raw.index(START):raw.index(END)]
m = re.search(r'<script type="application/json" id="report-data">(.*)</script>', block, re.S)
check("data block holds one JSON script", m and block.count("</script>") == 1)
if not m:
    sys.exit(1)
body = m.group(1)
check("no '</' inside the data", "</" not in body)
try:
    c = json.loads(body)
except json.JSONDecodeError as e:
    check("content is valid JSON", False, str(e)); sys.exit(1)
check("content is valid JSON", True)
text = json.dumps(c, ensure_ascii=False)
low = text.lower()

ext = re.findall(r"https?://", raw)
check("nothing external referenced", not ext, f"{len(ext)} URLs")
check("no HTML tags inside content text", not re.search(r"</?[a-zA-Z][a-zA-Z0-9]*(\s[^<>]*)?>", text))

chs = c.get("chapters", [])
want = ["problem", "success", "ml", "metrics", "mapping", "risks", "agreement", "next"]
check("the eight chapters in order", [x.get("id") for x in chs] == want, str([x.get("id") for x in chs]))
check("every chapter has a takeaway", all(x.get("takeaway") for x in chs))
h = c.get("hero", {})
check("hero has headline, takeaways and route", h.get("headline") and h.get("takeaways") and h.get("route"))

def blocks(t):
    return [b for ch in chs for b in ch.get("blocks", []) if b.get("type") == t]
def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values(): yield from walk(v)
    elif isinstance(o, list):
        for v in o: yield from walk(v)

ids = [x.get("metric_id") for x in d.get("business_success_metrics", [])]
ids += [x.get("ml_problem_id") for x in d.get("ml_problem_formulations", [])]
ids += [x.get("mapping_id") for x in d.get("business_to_ml_mapping", [])]
absent = [i for i in ids if i and not re.search(rf"\b{re.escape(i)}\b", text)]
check("every BM, ML and MAP ID appears", not absent, f"absent: {absent}" if absent else "")

shown = {mm.get("id") for b in blocks("metrics") for g in b.get("groups", []) for mm in g.get("metrics", [])}
want_bm = {x.get("metric_id") for x in d.get("business_success_metrics", [])}
check("a metric card for every business metric", want_bm <= shown, f"missing: {sorted(want_bm - shown)}" if want_bm - shown else "")
mlp = {x.get("id") for b in blocks("ml") for x in b.get("problems", [])}
want_ml = {x.get("ml_problem_id") for x in d.get("ml_problem_formulations", [])}
check("a tab for every ML problem", want_ml <= mlp, f"missing: {sorted(want_ml - mlp)}" if want_ml - mlp else "")
six = all(len(x.get("qa", [])) >= 6 for b in blocks("ml") for x in b.get("problems", []))
check("every ML problem answers the six questions", six)

tr = blocks("trace")
maps = [mm for b in tr for mm in b.get("mappings", [])]
want_map = {x.get("mapping_id"): x for x in d.get("business_to_ml_mapping", [])}
check("traceability grid holds every mapping", set(want_map) <= {mm.get("id") for mm in maps}, f"{len(maps)} of {len(want_map)}")
bad = [mm.get("id") for mm in maps if mm.get("id") in want_map and (
       (mm.get("ml_id") or None) != (want_map[mm["id"]].get("ml_problem_id") or None)
       or mm.get("metric_id") != want_map[mm["id"]].get("business_metric_id")
       or mm.get("rel") != want_map[mm["id"]].get("relationship_type")
       or bool(mm.get("causal")) != bool(want_map[mm["id"]].get("causal_relationship_established")))]
check("each mapping keeps its metric, ML problem, relationship and causal flag", not bad, str(bad))
rows = {r.get("id") for b in tr for r in b.get("rows", [])}
check("traceability grid has a row for every business metric", want_bm <= rows, f"missing: {sorted(want_bm - rows)}" if want_bm - rows else "")

qs = [q for b in blocks("checklist") for q in b.get("items", [])]
check("every open question in the checklist", len(qs) >= len(d.get("open_questions", [])), f"{len(qs)} of {len(d.get('open_questions', []))}")
pos = [x for b in blocks("positions") for x in b.get("items", [])]
dis = d.get("scientist_agreement", {}).get("unresolved_disagreements", [])
check("each unresolved disagreement shown as two positions", len(pos) >= len(dis), f"{len(pos)} of {len(dis)}")
asm = [x for b in blocks("assumptions") for x in b.get("items", [])]
check("every assumption present", len(asm) >= len(d.get("assumptions", [])), f"{len(asm)} of {len(d.get('assumptions', []))}")
rk = [x for b in blocks("risks") for k in ("featured", "others") for x in b.get(k, [])]
check("every scientific risk present", len(rk) >= len(d.get("scientific_risks", [])), f"{len(rk)} of {len(d.get('scientific_risks', []))}")

turns = [t for o in walk(c) for t in (o.get("turns") or o.get("dialogue") or []) if isinstance(t, dict) and "who" in t]
na = sum(1 for t in turns if str(t.get("who")).upper() == "A"); nb = sum(1 for t in turns if str(t.get("who")).upper() == "B")
check("both scientists speak in dialogue", na >= 8 and nb >= 8, f"A x{na}, B x{nb}")

terms = {g.get("term", "").lower() for g in c.get("glossary", [])}
used = {t.lower() for t in re.findall(r"\{\{([^}]+)\}\}", text)}
check("glossary terms used in the text are defined", used <= terms, f"undefined: {sorted(used - terms)}" if used - terms else "")

check("states that no data was examined",
      re.search(r"no (empirical )?data (validation|has been|was|examined)|no dataset", text, re.I))
check("names the next agent", d.get("downstream_handoff", {}).get("next_agent", "Data Investigation Agent") in text)
algos = ["xgboost", "lightgbm", "catboost", "random forest", "gradient boost", "neural network", "lstm",
         "transformer", "logistic regression", "deep learning", "prophet", "arima", "kubernetes", "airflow"]
src_low = open(src).read().lower()
new_algos = [a for a in algos if a in low and a not in src_low]
check("no algorithms or tooling the formulation doesn't name", not new_algos, str(new_algos))

print("Human feedback checkpoints")
cp1, cp2 = H.replies(run)
H.turn_checks(check, run, final_files=[r"^explanations/.+\.html$"])
H.record_checks(check, c.get("human_feedback"), cp1_said=cp1, cp2_said=cp2[0] if cp2 else None, where="the content")

chrome = next((p for p in ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome") or "", shutil.which("chromium") or ""] if p and os.path.exists(p)), None)
if chrome:
    try:
        dom = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--virtual-time-budget=3000", "--dump-dom", "file://" + os.path.abspath(pages[0])],
                             capture_output=True, text=True, timeout=90).stdout
        rendered = len(re.findall(r'<section class="ch" id="[a-z]', dom))
        check("renders in Chrome: chapters and traceability chain appear", rendered == len(chs) and 'aria-live="polite"><div class="chhead">' in dom, f"{rendered} chapters rendered")
        vis = re.sub(r'<script[^>]*>.*?</script>', '', dom, flags=re.S)
        check("the page shows the user's checkpoint 1 words under 'What you asked for'",
              "What you asked for" in vis and cp1 and H.norm(cp1)[:40] in H.norm(re.sub(r"<[^>]+>", " ", vis)))
    except Exception as e:
        check("renders in Chrome", False, str(e))
else:
    print("  SKIP  render check (Chrome not found)")

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
PY
