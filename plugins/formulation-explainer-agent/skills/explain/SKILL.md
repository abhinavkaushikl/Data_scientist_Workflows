---
name: explain
description: Run the Business-to-ML Explainer Agent on a formulation JSON from formulations/, producing a conversational, self-contained HTML report saved in explanations/. The JSON is left unchanged. It asks you twice: before writing, about the audience and focus, and before saving, for changes.
argument-hint: "[path to formulation JSON, default: newest in formulations/]"
disable-model-invocation: true
allowed-tools: Read, Glob, Write
---

# Explain a business-to-ML formulation as an HTML report

1. Use the Read tool to read `${CLAUDE_PLUGIN_ROOT}/agents/formulation-explainer.md`. Its body, below the frontmatter, is the Business-to-ML Explainer Agent's operating instructions.
2. Act as that agent for the rest of this task and follow those instructions exactly, including all of its content preservation rules: change no scientific decision, invent no metric, target or number, claim no data access, load nothing external, and never modify the formulation JSON. Use only Read (for the formulation JSON, `${CLAUDE_PLUGIN_ROOT}/templates/content-schema.md` and `${CLAUDE_PLUGIN_ROOT}/templates/report-template.html`), Glob (to find them) and Write (to save the HTML), as the instructions describe. Do not delegate to subagents.
3. Stop at its two human feedback checkpoints, as its instructions describe: ask the checkpoint question, end your turn and wait for the user's reply in this conversation. Never answer a checkpoint yourself, and never take silence as approval.

The formulation to use follows. If it is empty, use the newest file in `formulations/`:

$ARGUMENTS
