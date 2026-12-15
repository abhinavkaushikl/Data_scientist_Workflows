# Problem Screening Agent

A Claude Code plugin that adds an interactive screening agent for data science and ML engagements. It turns a client's vague problem statement into a clear, client-approved brief in JSON. Example statements:

- "We want to improve model performance."
- "Our data is degrading."
- "We need a new model."
- "We need to deploy a model to a new environment."

The agent works like a thoughtful Principal Data Scientist:

1. **Reflects** what it understood. It frames the problem in depth: what is at stake, what your vague terms could mean, whether the issue is measured or perceived, and where in the business it could live. Then it separates what you said from what it is assuming, and asks its first question. It never shows a list of questions or unknowns.
2. **Clarifies adaptively.** It asks one focused question at a time, chosen from your previous answer rather than from a fixed questionnaire. Each question is labelled **[Problem & context]**, **[Functional]**, or **[Non-functional]**. Before drafting the brief, it must cover both functional requirements (who uses the output and what it must let them do) and non-functional requirements (privacy, security and compliance, fairness, performance and latency, scale and availability, reliability and monitoring, cost, deployment and maintenance). It asks about the non-functional topics that clearly matter, then asks one sweep question about the rest.
3. **Drafts the brief** as valid JSON, highlights assumptions and open questions, and marks the brief approved only after you explicitly approve it.

It does **screening only**. It does not research external sources, analyze data, diagnose root causes without evidence, recommend solutions, write code, or promise feasibility, timelines, costs, or results. It uses no external services, API keys, or MCP servers.

## What's in the plugin

| Component | Name | Purpose |
|---|---|---|
| Agent | `problem-screening-agent:problem-screener` | The screening agent. Its only tool is Write, used once to save the approved brief. It cannot browse, run code, or read files. |
| Skill (slash command) | `/problem-screening-agent:screen` | Starts a screening session inside any normal Claude Code session. |

## Installation

Requires Claude Code with plugin support (tested on Claude Code 2.1.333).

To install every pipeline plugin at once, use the one command in the [root README](../../README.md#quick-start). To install only this one, follow the steps below.

### From a local clone

```bash
git clone https://github.com/abhinavkaushikl/Data_scientist_Workflows.git DataScientist_Agents
claude plugin marketplace add ./DataScientist_Agents
claude plugin install problem-screening-agent@datascientist-agents
```

You can also run the same steps inside a Claude Code session:

```
/plugin marketplace add ./DataScientist_Agents
/plugin install problem-screening-agent@datascientist-agents
```

### From GitHub

Install directly from GitHub:

```
/plugin marketplace add abhinavkaushikl/Data_scientist_Workflows
/plugin install problem-screening-agent@datascientist-agents
```

Restart Claude Code, or run `/reload-plugins`, after installing.

### Try it without installing

```bash
claude --plugin-dir ./DataScientist_Agents/plugins/problem-screening-agent
```

## Human feedback checkpoints

The agent stops twice for you, as every agent in the pipeline does:

1. **Checkpoint 1, before it starts.** Its first reflection is this checkpoint: instead of a first clarifying question, it ends by asking:
   > **[Problem & context]** Before I start screening this business problem, do you have any additional business context, customer pain points, operational constraints or specific objectives I should consider?
2. **Checkpoint 2, before it finalizes.** The draft brief, shown with `"status": "awaiting_approval"`, is this checkpoint. It summarizes what it investigated, found and decided, its recommendations and what is unresolved, then asks:
   > Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?

   It finalizes only when you approve or say there is nothing to add. If you ask for changes, it makes them, says what changed and asks again.

Your words are kept verbatim, classified (business fact, preference, requirement, hypothesis, technical approach or correction) and acted on. They are recorded in the brief's `human_feedback` record. The brief is saved only once you approve it. Nothing you say is dropped: what it can't use goes in `pending_items` or `unresolved_conflicts` for a later stage. It also lists the earlier stages' user requirements it honoured, in `inherited_from_upstream`.

## Starting the agent

There are two ways to start it. Both use the same agent instructions.

### Option A: as the session agent (recommended for client-facing use)

```bash
claude --agent problem-screening-agent:problem-screener
```

The whole session becomes the screening agent, and Claude Code enforces its no-tools restriction. You can pass the opening statement directly:

```bash
claude --agent problem-screening-agent:problem-screener "Our data is degrading."
```

### Option B: from inside any Claude Code session

```
/problem-screening-agent:screen We need a new model.
```

If you leave out the statement, the agent asks you to describe the problem. In this mode the agent's instructions tell it not to use tools, but the session itself keeps its usual tools. Use Option A when you need the restriction enforced.

> Why not as a background subagent? Screening is a back-and-forth with the client. A subagent launched through the Agent tool works in its own context and returns only a final result, so it cannot hold that conversation. Use Option A or Option B.

## Example session

```
You:    We want to improve model performance.
Agent:  [Restates the problem. Lists "What you've told me" and "What I'm
         assuming". Invites corrections, then asks one [Problem & context]
         question: which model, and how did you notice it was falling short?]
You:    It's our churn model. The retention team says the weekly at-risk list
        has too many people who were never going to leave.
Agent:  [Notes that "performance" here means false alarms, which waste retention
         offers. Asks one [Problem & context] question: how does the team tell
         a flagged customer was never going to leave?]
You:    I don't know, mostly gut feeling. Also, legal says it must run in our
        own EU data centre from next quarter.
Agent:  [Records the unknown without pressing. Adds the new legal constraint and
         deadline. Asks one [Non-functional] question: where does the model
         run today?]
...
Agent:  [Functional] When the at-risk list goes out, who acts on it, and what
        do they do with each name?
...
Agent:  [Non-functional] We've covered data location. Do any of these matter
        here: privacy, fairness, latency, scale, monitoring, cost, or who
        maintains it?
...
You:    Let's wrap up, please draft the brief.
Agent:  [Plain-language summary, then the JSON brief with "awaiting_approval",
         then the key assumptions and open questions. Asks for approval.]
You:    Yes, approved as written.
Agent:  [Final JSON with "status": "approved" and "approval.approved": true.]
```

## The brief

```json
{
  "schema_version": "1.0",
  "status": "clarifying | awaiting_approval | approved",
  "problem_statement": null,
  "business_outcome": null,
  "domain_context": [],
  "users_and_decisions": [],
  "current_state_and_evidence": [],
  "functional_requirements": [],
  "model_and_data_requirements": [],
  "success_measures": [],
  "non_functional_requirements": {
    "privacy": null, "security_and_compliance": null, "fairness": null,
    "performance_and_latency": null, "scale_and_availability": null,
    "reliability_and_monitoring": null, "cost": null,
    "deployment_and_maintenance": null
  },
  "scope": { "in_scope": [], "out_of_scope": [] },
  "client_feedback_and_decisions": [],
  "assumptions": [],
  "open_questions": [],
  "risks_and_dependencies": [],
  "approval": { "approved": false, "approval_note": null }
}
```

- Unknown single values are `null`, and unknown lists are `[]`. The agent never fills fields with invented facts, metrics, or targets.
- `status` is `awaiting_approval` when the brief is presented, and `approved` only after explicit client approval. An ambiguous reply such as "ok" gets a short confirmation question. A change request produces a revised brief and a new request for approval.
- After approval the agent stops. It may name a next-stage specialist agent if one is actually available, but it does not start that work until you ask.

When you approve the brief, the agent saves it as `briefs/<YYYY-MM-DD>-<short-name>.json` in the folder where you started Claude Code, for example `briefs/2026-12-09-delivery-slowdown.json`. The file contains only the approved JSON, so the next-stage agent can read it as its input.

## Testing

```bash
./test/agent-test-skill.sh ["opening problem statement"]
```

A simulated client ([test/client-persona.md](test/client-persona.md)) answers each question in three words or fewer, until the brief is approved. The checks cover one labelled question per turn, functional and non-functional coverage, and an approved brief saved to `briefs/` that matches the one shown. They also cover the checkpoints (`test/hitl_check.py`). Checkpoint 1 must come before the requirement questions, and checkpoint 2 must use the agreed question before the brief is saved. The client's replies, "Refunds hurt most." and "Approved as written.", must be kept verbatim in the brief's `human_feedback` record.

## Customizing

The agent's behavior is defined in [`agents/problem-screener.md`](agents/problem-screener.md). The `/problem-screening-agent:screen` skill reads that same file, so editing it changes both entry points.

## Uninstall

```bash
claude plugin uninstall problem-screening-agent@datascientist-agents
claude plugin marketplace remove datascientist-agents
```
