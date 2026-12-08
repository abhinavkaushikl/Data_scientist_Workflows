# DataScientist_Agents

A Claude Code plugin marketplace (`datascientist-agents`) for data science engagement work.

| Plugin | What it does |
|---|---|
| [problem-screening-agent](plugins/problem-screening-agent/README.md) | Interactive screening agent. It turns a client's vague problem statement into a clear, client-approved JSON brief. |
| [problem-formulation-agent](plugins/problem-formulation-agent/README.md) | Principal Data Scientist debate. It turns an approved brief into a business-to-ML problem formulation JSON. |

## Quick start

```bash
claude plugin marketplace add ./DataScientist_Agents   # or abhinavkaushikl/Data_scientist_Workflows
claude plugin install problem-screening-agent@datascientist-agents
claude --agent problem-screening-agent:problem-screener
```

Inside an existing session you can also run `/problem-screening-agent:screen <problem statement>`. See the [plugin README](plugins/problem-screening-agent/README.md) for details.
