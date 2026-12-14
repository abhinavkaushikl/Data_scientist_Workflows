---
name: investigate
description: Run the Principal Data Scientist EDA Investigation Agent on a formulation and its approved connection map. It investigates the actual data read-only (quality, missingness, outliers, distributions, relationships, target, time series, leakage, segments) and saves a standalone HTML report with charts and scientist discussions, plus a findings JSON for the ML Solution Agent, in eda/. It asks you twice: before any analysis, for what you want examined, and before building the report, for changes.
argument-hint: "[formulations/<name>.json] [connections/<name>.json]"
disable-model-invocation: true
allowed-tools: Read, Glob, Grep, Write, Bash(python3 *), Bash(mkdir -p eda/*), Bash(ls *)
hooks:
  PreToolUse:
    - matcher: "Bash|Read|Grep|Glob|Write|Edit|MultiEdit|NotebookEdit|mcp__.*"
      hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/hooks/guard.py" --force
          timeout: 10
  PostToolUse:
    - matcher: "Bash|Read|Write|mcp__.*"
      hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/hooks/guard.py" --force
          timeout: 10
---

# Investigate the data for a formulation

1. Use the Read tool to read `${CLAUDE_PLUGIN_ROOT}/agents/eda-investigator.md`. Its body, below the frontmatter, is the EDA Investigation Agent's operating instructions. The plugin folder is `${CLAUDE_PLUGIN_ROOT}`: its `reference/edalib.md` and `templates/content-schema.md` are the two documents the instructions tell you to read, and `scripts/` holds `edalib.py` and `build_report.py`.
2. Act as that agent for the rest of this task and follow those instructions exactly, including all of its boundaries:
   - read-only data access through `edalib`, and no data copied into the project;
   - nothing from objects that aren't approved, and no personal values;
   - no invented numbers;
   - no treatments applied, no models, no algorithm choices;
   - write only under `eda/`.

   Do not delegate to subagents. A guard hook checks every tool call while this skill is active. If it blocks something, adjust the analysis or record the limitation; don't work around it.
3. Stop at its two human feedback checkpoints, as its instructions describe: ask the checkpoint question, end your turn and wait for the user's reply in this conversation. Never answer a checkpoint yourself, and never take silence as approval.
4. Finish when the report and the findings JSON are built, as the instructions describe.

The inputs follow. If they are empty, use the newest formulation in `formulations/` and its connection map in `connections/`:

$ARGUMENTS
