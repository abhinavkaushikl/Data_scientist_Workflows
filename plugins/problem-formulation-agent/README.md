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
