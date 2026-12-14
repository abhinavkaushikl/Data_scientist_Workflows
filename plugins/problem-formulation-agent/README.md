# Problem Formulation Agent

Second stage of the pipeline. It reads an approved brief from the [Problem Screening Agent](../problem-screening-agent/README.md) and turns it into a business-to-ML problem formulation through a simulated debate between two Principal Data Scientists:

- **DS-A (Business Strategy & Decision Science):** what must the business improve, and how will we know it succeeded?
- **DS-B (Applied ML & Statistical Science):** which ML problem supports that, and how do we measure whether it is useful?

They validate the screening brief and derive the business success metrics: primary outcome, operational, guardrail and diagnostic. Then they formulate the ML problems (targets, labels, horizons), pick the evaluation metrics, map each business metric to ML, list conceptual data requirements, and record scientific risks. It needs no data and does no EDA, algorithm selection or pipeline design.

## Pipeline

```
problem-screener      ->  briefs/<name>.json
formulation-debate    ->  formulations/<name>.json        (input for the Data Investigation Agent)
                          formulations/<name>.debate.md   (the debate, for people)
```

## Human feedback checkpoints

The agent stops twice for you, as every agent in the pipeline does:

1. **Checkpoint 1, before it starts.** After reading the brief, and before the debate. It says what it understood, then asks one question and waits:
   > Before we start the business-to-ML discussion, do you have any additional domain knowledge, business assumptions, metric preferences or specific aspects you want the two scientists to challenge?
2. **Checkpoint 2, before it finalizes.** After the debate, and before either file is saved. It summarizes what it investigated, found and decided, its recommendations and what is unresolved, then asks:
   > Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?

   It finalizes only when you approve or say there is nothing to add. If you ask for changes, it makes them, says what changed and asks again.

Your words are kept verbatim, classified (business fact, preference, requirement, hypothesis, technical approach or correction) and acted on. They are recorded in the formulation's `human_feedback` record. The scientists take your points into the debate, a target you state becomes `client_stated`, and the debate's closing topic summarizes what you asked for. Nothing you say is dropped: what it can't use goes in `pending_items` or `unresolved_conflicts` for a later stage. It also lists the earlier stages' user requirements it honoured, in `inherited_from_upstream`.

## Running it

Run from the folder that contains `briefs/`:

```bash
claude --agent problem-formulation-agent:formulation-debate "Formulate from briefs/2026-12-09-grocery-delivery-delays.json"
```

Or, inside a Claude Code session:

```
/problem-formulation-agent:formulate briefs/2026-12-09-grocery-delivery-delays.json
```

With no path, it uses the newest file in `briefs/`. It doesn't need to talk to the client, so it can also run as a delegated subagent.

## Tools

Read (the brief only), Glob (to find the brief) and Write (the two output files only).

## Testing

```bash
plugins/problem-formulation-agent/test/agent-test.sh [path/to/brief.json]
```

The test runs the agent on a brief, by default the newest in `briefs/`, inside `test/runs/<id>/`. It then checks the saved JSON. The JSON must be valid and have no fences, every section must be present, IDs must be consistent, and every business metric must be mapped. It must also claim no data access and no causal relationship, invent no targets, and flag data requirements for empirical validation.

It plays the user with `test/hitl_lib.sh`, which resumes the agent's session with a fixed reply at each checkpoint, and `test/hitl_check.py` checks the checkpoints: the agent stopped at checkpoint 1 before writing anything, stopped at checkpoint 2 with the agreed question before any deliverable existed, and kept each reply verbatim in a complete record. At checkpoint 1 the test's user asks the scientists to challenge whether a model is needed at all, or whether a simple rule would do; the debate must take that up, citing U1.
