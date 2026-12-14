# Report content schema

The report is `report-template.html` with one thing changed: the JSON inside

```html
<!-- REPORT-DATA:START -->
<script type="application/json" id="report-data">
{ ...report content... }
</script>
<!-- REPORT-DATA:END -->
```

The template's script renders everything from that JSON: the chapter sidebar, the reading progress bar, tabs, conversation scenes with the two illustrated scientists, the clickable traceability grid, glossary tooltips and the open-question checklist. Don't edit any HTML, CSS or script outside the data block, except the `<title>`.

## Writing the data block

- Strict JSON: double quotes, no comments, no trailing commas.
- **Never write `</` inside the JSON.** Write `<\/` instead, a legal JSON escape. Otherwise a `</script>` in a string would end the block early. Plain `<` and `>` (as in `T_i < 45`) are fine.
- All text is plain text. The renderer escapes it. Don't write HTML tags. Use the inline markup below.
- Keys not listed here are ignored. Missing optional keys are skipped.

## Inline markup (any text field, except `formula` and `title` fields)

| Write | Renders as |
|---|---|
| `**text**` | bold |
| `` `text` `` | code |
| `[[cs]]` `[[rv]]` `[[pr]]` `[[as]]` `[[hy]]` `[[un]]` `[[rk]]` | provenance chip: Client-stated, Reported unverified, Proposed, Assumption, Hypothesis, Unknown, Guardrail |
| `[[cs:Client-reported]]` | the same chip with a custom label |
| `{{term}}` | a dotted-underlined term with a tooltip, if `term` is in `glossary` (case-insensitive); otherwise plain text |

Use chips wherever a claim's status matters. Use `{{term}}` for jargon, at its first appearance in each chapter. Don't use it more than that.

## Top level

The sketches below are annotated: `//` comments and `true or false` explain the fields and are not part of real JSON.


```json
{
  "meta": {
    "title": "Grocery delivery delays",                  // sidebar title, 2-5 words
    "source": "formulations/<name>.json",                 // the formulation file you read
    "kicker": "Business-to-ML formulation · built from `briefs/<name>.json`",
    "status": "Conceptual formulation · no data examined",
    "footer": ["paragraph", "paragraph"]                 // source path, JSON unchanged and authoritative, agent, date
  },
  "glossary": [{"term": "landmark", "definition": "..."}],
  "hero": {
    "headline": "The recommended formulation as a finding, under 15 words",
    "lede": "Two or three sentences",
    "intro": [{"who": "A", "text": "..."}, {"who": "B", "text": "..."}],  // optional 'Meet your guides' scene, 2-3 turns
    "takeaways": ["3-5 one-sentence takeaways, with **bold** for the key phrase"],
    "route": [{"title": "Short step name", "text": "...", "gate": false, "note": "optional chip text", "note_tag": "as"}],
    "tally": [{"n": "3", "label": "primary business outcomes"}]
  },
  "chapters": [
    {"id": "problem", "nav": "Business problem", "title": "Understanding the business problem",
     "takeaway": "One or two sentences: the point of this chapter", "blocks": [ ... ]}
  ],
  "human_feedback": { ... }                               // the agent's feedback record, both checkpoints completed
}
```

`human_feedback` is the record described in the agent's "Human feedback checkpoints" section. The template shows each `user_input` item under "What you asked for", near the top: the user's words, verbatim, and the `handling` you recorded. Plain text only, like every other field.

Glossary definitions explain a term in plain words. They never add facts, numbers or conclusions that aren't in the formulation.

The `route` is a stepper. `gate: true` marks a precondition with a "!" marker instead of a number.

## Chapters

Use exactly these eight ids, in this order: `problem`, `success`, `ml`, `metrics`, `mapping`, `risks`, `agreement`, `next`.

## Blocks

Every block may have `title` (an h3) and `intro` (a muted lead sentence). The renderer handles both, so don't repeat them inside the block.

| `type` | Fields | Use for |
|---|---|---|
| `dialogue` | `turns: [{"who": "A" or "B", "text"}]`, `caption` | the two scientists talking: rendered as a scene where they speak one line at a time, with Play and a transcript |
| `facts` | `items: [{"title", "text"}]` (4 works best) | "what business / what's happening / why care / what to improve" |
| `list` | `items: ["text"]` | short lists: symptoms, hypotheses, decisions |
| `flow` | `steps: [{"label", "inferred": true or false}]`, `note` | a process; inferred steps are drawn dashed |
| `compare` | `items: [{"title", "text"}]` (2) | today versus desired |
| `cards` | `columns` (1, 2 or 3), `items: [{"title", "text", "items": [], "ids": [], "tag", "tag_label", "details_label", "details": [{"h", "text" or "items" or "formula"}]}]` | stakeholders, next steps, data requirements |
| `callout` | `tone` ("", "warn", "bad"), `heading`, `text` | one important caveat |
| `metrics` | `groups: [{"label", "tag", "tag_label", "full": true or false, "intro", "metrics": [metric]}]` | business metrics, one tab per group |
| `ml` | `problems: [problem]` | ML problems, one tab per problem |
| `mlmetrics` | `sets: [{"label", "intro", "metrics": [{"name", "formula", "tells", "why", "decision", "cannot"}]}]` | ML metrics: a tab per ML problem, then a list and detail view per metric |
| `ladder` | `rungs: [{"label", "question", "items": []}]`, `details: [{"h", "text" or "items"}]` | offline, online and business-impact evaluation |
| `trace` | `columns: [{"id": "ML1", "label"}]`, `rows: [{"id": "BM1", "name", "group"}]`, `mappings: [mapping]` | the clickable traceability grid and chain |
| `risks` | `featured: [{"label", "risk", "impact", "mitigation"}]`, `others_title`, `others: [{"risk", "impact", "mitigation"}]` | 2-4 key risks as cards, the rest as an accordion |
| `assumptions` | `items: [{"text", "reason", "needs_validation": true or false}]` | assumptions |
| `positions` | `items: [{"question", "a_label", "a", "b_label", "b", "resolution"}]` | unresolved disagreements |
| `checklist` | `key`, `items: ["question"]` | open questions; ticks persist per browser |
| `glossary` | none | the full glossary as a grid |
| `text` | `text` | a plain paragraph, rarely needed |

### metric (inside `metrics`)

```json
{"id": "BM1", "objective": "BO1", "name": "...",
 "what": "...", "why": "...", "how": "...", "improvement": "...",
 "target": "Text with a chip, e.g. 'Not set [[un]]'",
 "formula": "copied from the JSON", "window": "...", "segments": "comma-separated", "direction": "...",
 "limitations": ["every limitation from the JSON"]}
```

Primary outcome groups use `"full": true`, which shows all four questions. Other groups use `"full": false`, which shows `what` and `why`. Everything else goes in the card's expandable section.

### problem (inside `ml`)

```json
{"id": "ML1", "short": "Late-order risk", "tag": "pr", "type": "problem_type from the JSON",
 "name": "The question the problem answers",
 "note": {"heading": "Not predictive ML", "text": "..."},
 "qa": [{"q": "What are we predicting?", "a": "..."}, {"q": "Why do we need it?", "a": "..."},
        {"q": "What exactly is the target?", "a": "..."}, {"q": "What is the prediction unit?", "a": "..."},
        {"q": "What is the prediction horizon?", "a": "..."}, {"q": "How would the business use it?", "a": "..."}],
 "example": "an illustration, rendered under 'Illustration, not data'",
 "dialogue": [{"who": "A", "text": "..."}],
 "details_label": "Labels, constraints and limitations",
 "details": [{"h": "Positive label", "text": "..."}, {"h": "Limitations", "items": ["..."]}]}
```

`note` is only for problems that need a warning, such as one that is not predictive ML.

### mapping (inside `trace`)

```json
{"id": "MAP1", "metric_id": "BM1", "ml_id": "ML1", "rel": "direct" or "indirect",
 "strength": "optional label, e.g. 'Weak, indirect'", "causal": false,
 "title": "What this link does, in a few words",
 "objective": "BO1 · short objective", "metric": "BM1 · metric name", "ml": "ML1 · problem name",
 "ml_metrics": ["metric names"], "impact": "expected business impact",
 "not_guaranteed": "from business_connection", "prove": "from validation_method"}
```

`ml_id: null` puts the link in the "No ML link" column. Include every mapping in the formulation, in its order. `rows` lists every business metric once, grouped (`group`) as Primary outcomes, Diagnostic, Operational and Guardrails.
