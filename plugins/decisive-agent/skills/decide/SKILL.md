---
name: decide
description: Run the Decisive Agent on an executed experiment registry. It chooses the model the way a Principal Data Scientist would. A criteria analyst fixes the selection criteria from the agreed success metrics before any result is read. evidence.py computes the evidence with paired bootstrap intervals. Performance, robustness and operations analysts assess it. You then decide, and write decision.json and a memo, decision.md, in <root>/05_selection/decision/. The memo opens with the agreed success metrics. It asks you twice: before the criteria are fixed, for what should decide, and before the decision is written, for changes.
argument-hint: "[experimentation root, default: modelling & experimentation]"
disable-model-invocation: true
allowed-tools: Read, Glob, Write, Agent, Bash(python3 *), Bash(ls *), Bash(pwd)
hooks:
  PreToolUse:
    - matcher: "Bash|Read|Grep|Glob|Write|Edit|MultiEdit|NotebookEdit|WebFetch|WebSearch|Agent|Task|mcp__.*"
      hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/hooks/guard.py" --force
          timeout: 10
---

# Decide which model to select

1. Use the Read tool to read `${CLAUDE_PLUGIN_ROOT}/agents/decisive.md`. Its body, below the frontmatter, is the Decisive Agent's operating instructions. The plugin folder is `${CLAUDE_PLUGIN_ROOT}`: `reference/decision-contract.md` has the schemas, and `scripts/evidence.py` computes the evidence.
2. Act as that agent, the lead, for the rest of this task, and follow its instructions exactly, including its boundaries:
   - start the criteria analyst before reading any result;
   - start the three analysts only after the evidence exists;
   - write only `human_feedback.json`, `decision.json` and `decision.md`;
   - invent no numbers;
   - never touch the test set.

   Stop at its two human feedback checkpoints, as its instructions describe: ask the checkpoint question, end your turn and wait for the user's reply in this conversation. Never answer a checkpoint yourself, and never take silence as approval.

   Start the analysts with the Agent tool as `decisive-agent:criteria-analyst`, `decisive-agent:performance-analyst`, `decisive-agent:robustness-analyst` and `decisive-agent:operations-analyst`. A guard hook checks every tool call. If it blocks something, follow its message; don't work around it.
3. Finish when `evidence.py --check-decision` passes, as the instructions describe.

The experimentation root follows. If it is empty, use `modelling & experimentation` in the current folder:

$ARGUMENTS
