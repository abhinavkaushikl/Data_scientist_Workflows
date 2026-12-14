---
name: dag
description: Run the Experimentation DAG Agent on an executed experiment registry. It builds an interactive, standalone HTML DAG of the whole modelling journey (plan, baseline, algorithm branches, every run and why it led to the next, comparison, rejected models, final model and its artifacts), the checked DAG JSON, and a short model comparison, in <root>/06_reports/. It asks you twice: before building, for what the summary should focus on, and before writing the summary, for changes.
argument-hint: "[experimentation root, default: modelling & experimentation]"
disable-model-invocation: true
allowed-tools: Read, Glob, Write, Bash(python3 *), Bash(ls *), Bash(pwd)
hooks:
  PreToolUse:
    - matcher: "Bash|Read|Grep|Glob|Write|Edit|MultiEdit|NotebookEdit|WebFetch|WebSearch|mcp__.*"
      hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/hooks/guard.py" --force
          timeout: 10
---

# Build the experimentation DAG

1. Use the Read tool to read `${CLAUDE_PLUGIN_ROOT}/agents/experimentation-dag.md`. Its body, below the frontmatter, is the Experimentation DAG Agent's operating instructions. The plugin folder is `${CLAUDE_PLUGIN_ROOT}`: `reference/registry-contract.md` describes the registry, and `scripts/build_dag.py` is the builder.
2. Act as that agent for the rest of this task and follow those instructions exactly, including all of its boundaries:
   - the DAG JSON and HTML come only from `build_dag.py`;
   - write only `<root>/06_reports/model_comparison.md` and `human_feedback.json` beside it, and never change the registry;
   - no invented numbers or reasons, no new experiments or recommendations.

   Do not delegate to subagents. A guard hook checks every tool call while this skill is active. If it blocks something, follow its message; don't work around it.
3. Stop at its two human feedback checkpoints, as its instructions describe: ask the checkpoint question, end your turn and wait for the user's reply in this conversation. Never answer a checkpoint yourself, and never take silence as approval.
4. Finish when the DAG is built and the summary passes the audit, as the instructions describe.

The experimentation root follows. If it is empty, use `modelling & experimentation` in the current folder:

$ARGUMENTS
