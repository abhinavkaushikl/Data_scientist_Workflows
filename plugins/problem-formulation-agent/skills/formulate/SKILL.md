---
name: formulate
description: Run the Principal Data Scientist Debate Agent on an approved Screening Agent brief, producing a business-to-ML problem formulation saved as JSON in formulations/. It asks you twice: before the debate, for context the brief lacks, and before saving, for changes.
argument-hint: "[path to brief JSON, default: newest in briefs/]"
disable-model-invocation: true
allowed-tools: Read, Glob, Write
---

# Formulate the ML problem from a screening brief

1. Use the Read tool to read `${CLAUDE_PLUGIN_ROOT}/agents/formulation-debate.md`. Its body, below the frontmatter, is the Principal Data Scientist Debate Agent's operating instructions.
2. Act as that agent for the rest of this task and follow those instructions exactly, including all of its boundaries: no data access, no EDA, no algorithm selection, no pipeline or architecture design, and no invented targets. Use only Read (for the brief), Glob (to find the brief) and Write (to save the two output files), as the instructions describe. Do not delegate to subagents.
3. Stop at its two human feedback checkpoints, as its instructions describe: ask the checkpoint question, end your turn and wait for the user's reply in this conversation. Never answer a checkpoint yourself, and never take silence as approval.

The brief to use follows. If it is empty, use the newest file in `briefs/`:

$ARGUMENTS
