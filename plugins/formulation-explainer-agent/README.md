# Formulation Explainer Agent

Third stage of the pipeline. It reads the formulation JSON saved by the [Problem Formulation Agent](../problem-formulation-agent/README.md) and turns it into a self-contained, conversational HTML report. In the report two Principal Data Scientists walk the reader through their thinking, as if at a whiteboard:

- **Scientist A (Business strategy)** explains what the business wants, which decisions matter and how success is measured.
- **Scientist B (Applied ML)** explains the ML formulation, the targets, the evaluation metrics and what could invalidate them.

It is an explanation agent, not another problem-solving agent. It doesn't change objectives, metrics, definitions or decisions, invent targets or numbers, recommend algorithms, or claim any data was examined. The formulation JSON is left byte-for-byte unchanged for downstream agents.

## Pipeline

```
problem-screener        ->  briefs/<name>.json
formulation-debate      ->  formulations/<name>.json        (machine-readable: Data Investigation Agent)
                            formulations/<name>.debate.md
formulation-explainer   ->  explanations/<name>.html        (human-readable: review and sharing)
```

## The report

A guided reader, not a long scroll:

- An **Apple-style design**: system type (SF Pro where available), white and light-grey bands, borderless rounded cards, segmented-control tabs, pill buttons and a translucent sidebar, with quiet motion that switches off for readers who prefer reduced motion.
- A **chapter sidebar** (a chip bar on phones) with read-progress ticks, a reading-progress bar, and a "Next chapter" button at the end of each chapter.
- A **60-second summary** and a clickable **recommended-route stepper** up top, and an **"In short"** line opening every chapter.
- **Two illustrated scientists who talk.** Every conversation is a small scene: the speaker's mouth moves, they gesture and blink, and the listener nods. Readers step through line by line (buttons, dots, arrow keys or clicking the bubble), press **Play** to have it talk itself through, or open the full **transcript**.
- **Tabs** for metric groups and ML problems, and a **list-and-detail** view for ML metrics.
- A clickable **traceability grid**: pick any business-to-ML link and its chain (business objective → business metric → ML problem → ML metrics → expected impact) animates in, with why it isn't guaranteed and how to prove it.
- **Glossary tooltips** on jargon, collapsible risks, and an **open-questions checklist** whose ticks are remembered in the browser, with a copy button.

| Chapter | What the reader gets |
|---|---|
| 1. Understanding the business problem | The business, the symptoms and the hypothesised causes, the workflow, and today's versus the desired decision process |
| 2. What does business success look like? | Business metrics in tabs: primary outcomes, operational, guardrails, diagnostic |
| 3. How do we convert this into an ML problem? | One tab per ML problem, answering six questions (what, why, target, unit, horizon, use), with an illustration and a dialogue |
| 4. Which ML metrics should we use? | Only the metrics the JSON selected: what each tells us, why we need it, the decision it supports and what it cannot tell us, plus the offline, online and business-impact ladder |
| 5. Connecting business metrics to ML metrics | The traceability grid and chain |
| 6. What could go wrong? | Key risks as cards, the rest in an accordion, and every assumption |
| 7. What have the scientists agreed on? | A closing dialogue, disagreements side by side, open decisions, and the open-question checklist |
| 8. What happens next? | A plain statement that nothing has been validated against data, the Data Investigation Agent's next steps, the conceptual data requirements, and a glossary |

### How it's built

[templates/report-template.html](templates/report-template.html) is a fixed, self-contained renderer: CSS and JavaScript with no external dependencies, in light and dark mode, responsive down to phone width. The agent doesn't write HTML. It writes the report content as JSON, following [templates/content-schema.md](templates/content-schema.md), and drops it into the template's data block. Every report therefore has the same layout and interaction, and the agent can't break it.

## Running it

Run from the folder that contains `formulations/`:

```bash
claude --agent formulation-explainer-agent:formulation-explainer "Explain formulations/2026-12-09-grocery-delivery-delays.json"
```

Or, inside a Claude Code session:

```
/formulation-explainer-agent:explain formulations/2026-12-09-grocery-delivery-delays.json
```

With no path, it uses the newest file in `formulations/`. It doesn't need to talk to anyone, so it can also run as a delegated subagent.

## Tools

Read (the formulation JSON, the content schema and the template only), Glob (to find them) and Write (the HTML only).

## Testing

```bash
plugins/formulation-explainer-agent/test/agent-test.sh [path/to/formulation.json]
```

The test runs the agent on a formulation, by default the newest in `formulations/`, inside `test/runs/<id>/`. It then checks the HTML and the JSON:

- The formulation JSON is unchanged.
- The page is the template with only the title and data block changed, loads nothing external, and its data block is valid JSON with no `</`.
- All eight chapters are present. Every BM, ML and MAP ID, risk, assumption, open question and unresolved disagreement is in the content, and both scientists speak.
- It states that no data was examined, names no algorithm the formulation doesn't, and claims no causal link.
- If Google Chrome is installed, it renders the page headless and confirms that the chapters and the traceability grid actually appear.
