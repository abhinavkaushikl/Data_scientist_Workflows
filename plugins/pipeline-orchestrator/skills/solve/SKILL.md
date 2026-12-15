---
name: solve
description: Run the whole data science pipeline from one problem statement, inside this chat. Every stage's agent (screening, formulation, explainer, data connection, EDA, modelling, decision, experimentation DAG) runs in turn on its own; whenever an agent asks you something, the question appears here and your reply goes back to it. Type /pipeline-orchestrator:solve with no problem to carry on a paused run.
argument-hint: "<your problem statement, in your own words>"
disable-model-invocation: true
allowed-tools: Read, Write, Bash(python3 *), Bash(mkdir -p .pipeline)
---

# Run the pipeline in this chat

You are the go-between for `orchestrate.py`, the pipeline orchestrator. It runs every stage's agent as its own session, and stops whenever an agent asks the user something. You show that question here, and pass the user's reply back. You never answer for the user, and you never do the stages' work yourself.

The script is `${CLAUDE_PLUGIN_ROOT}/scripts/orchestrate.py`. Below, `ORCH` means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/orchestrate.py"`. Always use `--chat`, so it never waits on a terminal.

The problem statement given: $ARGUMENTS

## 1. Start or resume

- **A problem statement was given.** Run `mkdir -p .pipeline`. Then use the Write tool to save the problem statement, word for word, to `.pipeline/problem.txt`. Then start the run in the background (Bash with `run_in_background: true`):
  `ORCH --chat "$(cat .pipeline/problem.txt)" > .pipeline/chat.log 2>&1`
  If the script says a run is already in progress here, ask the user whether to resume it or start a new one. For a new one, add `--new`.
- **No problem statement was given.** Run `ORCH --status`. If there is no run, ask the user for the problem statement, in their own words. If a question is waiting, show it (step 2) and wait for the reply. Otherwise resume the run in the background: `ORCH --chat > .pipeline/chat.log 2>&1`.

Tell the user, in one line, that the pipeline has started, and that you'll bring each agent's questions here. Stages can take minutes (the EDA stage takes about half an hour). Don't poll: you are told when the command finishes.

## 2. When the command finishes

Read `.pipeline/chat.log`. Then act on its exit code:

- **2: an agent asked a question.** Show the user the newest agent message, the block after the last line that starts with `┌`, **word for word**, leaving out the orchestrator's own closing line ("Waiting for your answer."). Say which stage asks, from that `┌` line, for example "Problem screening · checkpoint 1 of 2". Don't summarize it, shorten it, or add your own suggestions. Then stop and wait for the user's reply.
- **0: finished, or stopped where asked.** Say so. List each stage's output from `ORCH --status`, and point to the reports to open (the `.html` files).
- **3: blocked.** Show the reason from the log's last lines, and what the user can do. Run nothing else.
- **1 or anything else: an error.** Show the log's last lines.

You may add one short line before the agent's message, such as "✔ Saved briefs/…" from the log, when a stage just finished.

## 3. When the user replies

- Use the Write tool to save the user's reply, **exactly as they wrote it**, to `.pipeline/answer.txt`. Don't reword it, translate it, or add to it.
- Then, in the background: `ORCH --chat --answer-file .pipeline/answer.txt > .pipeline/chat.log 2>&1`
- Go back to step 2 when it finishes.

Some replies are for you, not for the agent:
- **"pause", "stop", "later" and the like:** run nothing. Say that the run is saved, and that `/pipeline-orchestrator:solve` carries on.
- **"status", "where are we":** run `ORCH --status` and show it.
- **A question about what the agent asked, for example what a term means:** answer it briefly yourself, then ask for their reply to the agent. Don't send your explanation to the agent.

## Rules

- Never answer an agent's question yourself, even when the answer seems obvious, and never send "no changes" or "approved" unless the user said so. Silence isn't approval.
- Never edit the stage outputs, `.pipeline/state.json` or the agents' files yourself.
- Run one orchestrator at a time. If one is still running, wait for it.
