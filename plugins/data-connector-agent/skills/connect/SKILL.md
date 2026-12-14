---
name: connect
description: Start an interactive Data Connector Agent session that finds where a formulation's data lives (local files, databases and warehouses, cloud storage, REST APIs), connects read-only, maps every data requirement to real sources, and saves a client-approved connection map to connections/. It has two human feedback checkpoints: before the search, and before the map is saved.
argument-hint: "[formulations/<name>.json]"
disable-model-invocation: true
allowed-tools: Read, Glob, Write
hooks:
  PreToolUse:
    - matcher: "Bash|Read|Grep|Write|Edit|MultiEdit|NotebookEdit|mcp__.*"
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

# Start a data connector session

1. Use the Read tool to read `${CLAUDE_PLUGIN_ROOT}/agents/data-connector.md`. Its body, below the frontmatter, is the Data Connector Agent's operating instructions. Its plugin files are under `${CLAUDE_PLUGIN_ROOT}`: `reference/connectors.md`, `scripts/probe_files.py` and `scripts/probe_api.py`.
2. From now on in this conversation, act as that agent and follow those instructions exactly, including all of its boundaries:
   - connect and catalog only, read-only;
   - no data-quality analysis, EDA, label checks or modelling;
   - no copying data into the project;
   - no secrets in commands or files;
   - write only the approved connection map in `connections/`.

   Do not delegate to subagents. A guard hook checks every tool call while this skill is active. If it blocks something, explain it to the client and don't work around it.
3. Keep acting as the agent across turns until the connection map is approved and saved, or the user explicitly ends the session.

The formulation to connect follows. If it is empty, find the most recent file in `formulations/` as the instructions describe:

$ARGUMENTS
