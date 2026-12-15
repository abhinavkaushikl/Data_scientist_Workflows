# pipeline-orchestrator

One command runs the whole pipeline, end to end. You give it the problem statement. It starts each stage's agent in order, gives each one the previous stage's output, and shows you every question the agents ask, in the terminal. You only answer.

In Claude Code:

```
/pipeline-orchestrator:solve Our delivery times got worse since October
```

Or in a terminal:

```bash
ds-pipeline "Our delivery times got worse since October"
```

**In Claude Code (`/solve`).** The skill runs the same script in chat mode (`--chat`), in the background. When an agent asks something, the script pauses (exit code 2), and Claude shows the question word for word. Your reply is saved to `.pipeline/answer.txt` and sent back with `--answer-file`, unchanged. Claude never answers for you. Say "pause" to stop; `/pipeline-orchestrator:solve` with no problem carries on, in the chat or in a terminal, because both use the same state.

## Install

The root installer adds the `ds-pipeline` command along with every plugin:

```bash
curl -fsSL https://raw.githubusercontent.com/abhinavkaushikl/Data_scientist_Workflows/main/install.sh | bash
```

The command goes in `~/.local/bin`, or in `$DS_BIN_DIR` if you set it. From a clone, `python3 plugins/pipeline-orchestrator/scripts/orchestrate.py` does the same.

## What you see

```
━━ 1/8 · Problem screening ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    … Problem screening is working

  ┌ Problem screening · checkpoint 1 of 2
**Checkpoint 1 of 2 · before I start**
...  What else should I know about the delivery delays?

you › We changed dispatch vendor in October.
    … Problem screening is working
...
    ✔ Saved briefs/2026-12-15-delivery-delays.json  ($0.31)

━━ 2/8 · Problem formulation (scientists' debate) ━━━━━━━━━━
    Input: briefs/2026-12-15-delivery-delays.json
    · Read briefs/2026-12-15-delivery-delays.json
...
```

**The stages, in order:**

1. Screening
2. Formulation
3. Explainer
4. Data connection
5. EDA
6. Modelling
7. Decision
8. Experimentation DAG

**Talking to the agents.**
- Every agent stops twice, at its two human feedback checkpoints. The screener and the data connector also ask their usual questions.
- An empty answer is never taken as approval.
- End a line with `\` to write more than one line.
- `/status` shows progress, and `/quit` pauses.

**Pausing and resuming.** Pause with `/quit`, Ctrl-C, or by closing the terminal. Then run `ds-pipeline` again in the same folder, with no problem statement, to carry on where you stopped. Any question still waiting is shown again. A message interrupted mid-turn is sent again, marked as sent again.

## How it works

**Each stage is its own session.** Every agent stage runs as its own headless Claude Code session, `claude -p --agent <agent> --output-format stream-json`. It has the same tools as that stage's test harness, and its guard hook is active. This matters for the decisive agent, which still starts its four analysts.

**Checkpoints.**
- The orchestrator recognizes a checkpoint by its marker line, `**Checkpoint 1 of 2 · before I start**` or `**Checkpoint 2 of 2 · before I finalize**`.
- It resumes the same session (`--resume <id>`) with your answer, word for word.
- A turn that ends with no marker and no saved output is a question too: it shows it and waits for your answer.

**When a stage is done.** A stage is done when its output file is new or changed and the agent isn't asking anything. The output files are:

| Stage | Output |
|---|---|
| Screening | `briefs/*.json` |
| Formulation | `formulations/*.json` |
| Explainer | `explanations/*.html` |
| Data connection | `connections/*.json` |
| EDA | `eda/*.json` |
| Decision | `05_selection/decision/decision.json` |
| Experimentation DAG | `06_reports/model_comparison.md`, which the DAG agent writes after checkpoint 2 |

**Checking each output.**
- Invalid JSON goes back to the agent to fix, at most twice.
- These are recorded as warnings, shown to you, and saved in the state:
  - a missing `human_feedback` record;
  - a checkpoint in the record that isn't `completed`;
  - an EDA report without its HTML.

**Handoff.** The next stage starts with the path of the output just saved. With `--from`, it uses the newest earlier output instead.

**Failures.**
- A session that dies is retried twice: with `--session-id` if it never started, or with "Continue from where you stopped." if it did. After that, the stage is `BLOCKED` with the reason.
- An agent that uses up its tool-call budget for one message is told to continue, up to five times.

**Stage 6.** The ML Solution Agent isn't built yet.
- If `modelling & experimentation/03_experiments/registry.jsonl` exists, it asks whether to choose the model from it.
- Otherwise, if the folder has the grocery example's stand-in, `scripts/run_grocery_experiments.py`, it offers to run it.
- Otherwise it stops as `BLOCKED` and says what to provide.
- After the decision, it runs the stand-in's `--finalize` when there is one.

**State.**
- Each run's state is in `.pipeline/<run-id>/state.json`, with `.pipeline/current` naming the active run.
- Each stage records its status, session id, inputs, output, turns, your answers and the agents' cost at API list prices.
- Every agent message (`turn-NN.md`), its raw stream (`turn-NN.jsonl`) and your answer (`user-NN.txt`) are kept beside the state.
- A lock stops two orchestrators running the same run at once.

**Stage statuses.** The names follow [flow.md](../../flow.md#31-human-feedback-checkpoints):
- `PENDING`
- `RECEIVED`
- `AWAITING_USER_INPUT` (checkpoint 1)
- `ANALYSIS_IN_PROGRESS`
- `AWAITING_USER_REPLY` (any other question)
- `AWAITING_USER_FEEDBACK` (checkpoint 2)
- `FINALIZED`
- `HANDED_OFF`
- `SKIPPED`
- `BLOCKED`

## Options

| Option | What it does |
|---|---|
| `ds-pipeline "<problem>"` | Start a run in this folder |
| `ds-pipeline` | Resume this folder's run |
| `--status` | Show each stage's status, output, pending question and cost |
| `--new "<problem>"` | Start a new run while one is in progress; the old run's record is kept |
| `--from <stage>` | Start at a stage, using the newest earlier outputs (for example `--from formulation` with a brief in `briefs/`) |
| `--until <stage>` | Stop after a stage. Running again goes on |
| `--skip <stage>` | Skip a stage (repeatable), for example `--skip explainer` |
| `--model <model>` | Model for every agent |
| `--claude-arg=<arg>` | Pass an argument to every `claude` call (repeatable). Use the `=` form, as in `--claude-arg=--plugin-dir --claude-arg=/path` |
| `--chat` | Never read the terminal: pause (exit 2) at each question. Used by `/solve` |
| `--answer-file <file>` | Answer the waiting question with the file's text, then go on to the next question. Refused if no question is waiting |
| `--no-preflight` | Don't check that the stage plugins are installed and enabled |

**Exit codes:**

| Code | Meaning |
|---|---|
| 0 | Finished, or reached `--until` |
| 1 | Error |
| 2 | Paused for your answer |
| 3 | Blocked |
| 130 | Interrupted |

## Limits

- **Sequential, not parallel.** The explainer and the data connector could run side by side, but both ask you questions, so they run one after the other.
- **The connector's permissions.** In headless mode it may use only its read-only tools and its `db-catalog` MCP server. The guard's ask-first actions (installs, POST requests) are refused rather than asked. To use another MCP server, allow its tools with `--claude-arg=--allowedTools --claude-arg=mcp__<server>`.
- **Stage 6 isn't built.** See above.

## Testing

- **Unit tests.** `python3 plugins/pipeline-orchestrator/test/orchestrator-test.py` runs the orchestrator against `test/fake_claude.py`, a stand-in for the CLI that plays each agent's checkpoint turns and can fail on cue. There is no cost or network. It covers:
  - a full run to stage 6;
  - silence, `/quit`, end of input and resume;
  - retries, budget continues, invalid JSON and missing records;
  - the stage 6 stand-in and finalize;
  - `--from`, `--until`, `--skip` and `--new`;
  - Ctrl-C mid-turn and its resend;
  - the preflight and the lock;
  - chat mode: stdin ignored, `--answer-file` resumes, an empty or unexpected answer is refused, multi-line answers arrive whole.
- **End to end.** `plugins/pipeline-orchestrator/test/e2e-test.sh` runs the real formulation and explainer agents through the orchestrator, from the newest sample brief, with the test user's answers on stdin. It checks:
  - every checkpoint was stopped at and answered;
  - the new formulation was handed to the explainer;
  - each record keeps the answers verbatim.
