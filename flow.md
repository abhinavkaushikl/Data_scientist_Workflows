# Multi-Agent Data Science Workflow

Seven Claude Code agents take a vague business problem through to an evidence-based data investigation, a model chosen against the success metrics agreed at the start, and an interactive history of every modelling experiment. Stage 6, the ML Solution Agent, is planned; for the worked example, `test/fixtures/grocery/scripts/run_grocery_experiments.py` stands in for it and writes a real experiment registry. **JSON files are the machine-to-machine contracts. HTML reports are for people.** Stages 1 to 5 hand off dated files in a stage folder, `<folder>/<YYYY-MM-DD>-<name>.<ext>`; stages 6 to 8 use the fixed folders of `modelling & experimentation/`: `01_plan` to `05_selection`, with the decision in `05_selection/decision/`, then `06_reports`.

**Every agent works with the user, at two mandatory checkpoints:** one question before it starts, and a summary with one fixed question before it finalizes. What the user says is kept verbatim in a `human_feedback` record that travels with the stage's output to the next agent (section 3.1).

| Legend | |
|---|---|
| 🟦 Agent | 🟪 Orchestrator and results repository |
| 🟩 Data connectors and client data sources | 🟨 Machine-readable artifact (JSON) |
| 🟥 Human-readable artifact (HTML, MD) | ⬜ Dashed outline: planned or TBD |

> **Orchestrator: `ds-pipeline`** (the `pipeline-orchestrator` plugin, 0.2.0). One command, `/pipeline-orchestrator:solve <problem statement>` in Claude Code or `ds-pipeline "<problem statement>"` in a terminal, runs the stages in order, one headless Claude Code session per agent. It shows the user every question and checkpoint, in the chat or the terminal, resumes each session with the answer, checks each saved output, hands it to the next stage, and keeps a resumable state in `.pipeline/`. The `results-tracker` hook keeps versions and lineage. You can still run each stage by hand (`claude --agent …`). Section 3 maps each orchestrator responsibility to what exists; parallel branches and stage 6 are still TBD.

---

## 1. Overall Architecture

```mermaid
flowchart TB
    orch{{"Orchestrator · ds-pipeline<br/>triggers · routes inputs · relays questions · retries"}}
    client(["Client / business user"])

    subgraph SRC["Client data"]
        src[("Files · SQL databases and warehouses<br/>cloud storage · REST APIs")]
        conn["Connectors<br/>db-catalog MCP · probe scripts · cloud CLIs · HTTP GET"]
    end

    subgraph PIPE["Agent pipeline"]
        subgraph FRAME["Business framing"]
            a1["1 · Screening Agent"]
            a2["2 · PDS Debate Agent"]
        end
        a3["3 · Formulation Explainer Agent<br/>human-facing branch"]
        subgraph DATA["Data access and investigation · read-only, guard hooks"]
            a4["4 · Data Connector Agent"]
            a5["5 · EDA Investigation Agent"]
        end
        subgraph MODEL["Modelling"]
            a6["6 · ML Solution Agent<br/>planned · stand-in script today"]
            a7["7 · Decisive Agent<br/>lead + 4 analyst subagents · guard hook"]
            a8["8 · Experimentation DAG Agent<br/>allowlist guard hook"]
        end
    end

    readers(["Stakeholders"])
    tracker[("Results repository<br/>results-tracker → results/")]

    orch -.->|"triggers · routes inputs · checks gates"| PIPE
    client <-->|"problem, answers, approval"| a1
    client <-->|"where data lives, approval"| a4
    a1 -->|"Screening brief JSON"| a2
    a2 -->|"Formulation JSON"| a3
    a2 -->|"Formulation JSON"| a4
    a2 -->|"Formulation JSON"| a5
    a2 -->|"Formulation JSON"| a6
    src ---|"read-only"| conn
    conn -->|"metadata only"| a4
    conn -->|"read-only aggregates"| a5
    a4 -->|"Connection map JSON"| a5
    a5 -->|"EDA findings JSON"| a6
    a4 -.->|"dataset references · TBD"| a6
    a3 -->|"Explainer HTML"| readers
    a5 -->|"EDA report HTML"| readers
    a6 -->|"Experiment registry"| a7
    a1 -.->|"non-functional requirements"| a7
    a2 -->|"agreed success metrics"| a7
    a7 -->|"decision → selection"| a8
    a7 -->|"decision memo MD"| readers
    a8 -->|"DAG HTML · comparison MD"| readers
    PIPE -.->|"every saved artifact, versioned"| tracker

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef orchestr fill:#EDE9FE,stroke:#6D28D9,color:#2E1065,stroke-width:2px
    classDef data fill:#DCFCE7,stroke:#15803D,color:#052E16
    classDef person fill:#F3F4F6,stroke:#374151,color:#111827
    class a1,a2,a3,a4,a5,a7,a8 agent
    class a6 planned
    class orch,tracker orchestr
    class conn,src data
    class client,readers person
    style PIPE fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style FRAME fill:#EFF6FF,stroke:#93C5FD,color:#0F172A
    style DATA fill:#EFF6FF,stroke:#93C5FD,color:#0F172A
    style MODEL fill:#EFF6FF,stroke:#93C5FD,color:#0F172A
    style SRC fill:#F0FDF4,stroke:#86EFAC,color:#052E16
```

**Critical path:** 1 → 2 → 4 → 5 → 6 → 7 → 8. Agent 3 is a side branch, and nothing waits for it.

---

## 2. Agent Input / Output Map

```mermaid
flowchart LR
    subgraph IN["INPUT"]
        i1[/"Client problem statement<br/>+ live client answers"/]
        i2[/"Screening brief JSON · approved"/]
        i3[/"Formulation JSON"/]
        i4[/"Formulation JSON · data requirements<br/>+ client answers + data sources"/]
        i5[/"Formulation JSON<br/>+ Connection map JSON · approved<br/>+ read-only data"/]
        i6[/"Formulation JSON<br/>+ EDA findings JSON<br/>+ dataset references · TBD"/]
        i7[/"Experiment registry + validation scores<br/>+ brief + Formulation JSON"/]
        i8[/"Experiment registry<br/>plan · every run · selection"/]
    end

    subgraph PROC["AGENT PROCESSING"]
        p1["1 · Screening Agent<br/>clarifies the problem with the client"]
        p2["2 · PDS Debate Agent<br/>two scientists debate the ML framing"]
        p3["3 · Formulation Explainer Agent<br/>explains it as scenes"]
        p4["4 · Data Connector Agent<br/>finds and catalogs the data"]
        p5["5 · EDA Investigation Agent<br/>investigates the data"]
        p6["6 · ML Solution Agent<br/>planned · stand-in script today"]
        p7["7 · Decisive Agent<br/>chooses the model against the agreed metrics"]
        p8["8 · Experimentation DAG Agent<br/>draws the modelling history"]
    end

    subgraph OUT["OUTPUT"]
        o1[/"Screening brief JSON<br/>briefs/*.json"/]
        o2[/"Formulation JSON + debate MD<br/>formulations/*.json"/]
        o3[/"Explainer HTML<br/>explanations/*.html"/]
        o4[/"Connection map JSON + audit log<br/>connections/*.json"/]
        o5[/"EDA findings JSON + EDA report HTML<br/>eda/*.json · eda/*.html"/]
        o6[/"Experiment registry + validation scores<br/>01_plan … 03_experiments"/]
        o7[/"Criteria + evidence + decision JSON<br/>+ decision memo MD · 05_selection/decision/"/]
        o8[/"DAG HTML + DAG JSON + comparison MD<br/>06_reports/"/]
    end

    subgraph NEXT["NEXT CONSUMER"]
        n1(["2 · PDS Debate Agent"])
        n2(["3 · Explainer · 4 · Connector<br/>5 · EDA · 6 · ML Solution"])
        n3(["Stakeholders"])
        n4(["5 · EDA Agent<br/>6 · ML Solution · TBD"])
        n5(["6 · ML Solution Agent · JSON<br/>Stakeholders · HTML"])
        n6(["7 · Decisive Agent<br/>8 · DAG Agent"])
        n7(["--finalize → selection.json<br/>8 · DAG Agent · stakeholders"])
        n8(["Stakeholders · auditors"])
    end

    i1 --> p1 --> o1 --> n1
    i2 --> p2 --> o2 --> n2
    i3 --> p3 --> o3 --> n3
    i4 --> p4 --> o4 --> n4
    i5 --> p5 --> o5 --> n5
    i6 --> p6 --> o6 --> n6
    i7 --> p7 --> o7 --> n7
    i8 --> p8 --> o8 --> n8

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef json fill:#FEF3C7,stroke:#B45309,color:#451A03
    classDef human fill:#FCE7F3,stroke:#BE185D,color:#500724
    classDef person fill:#F3F4F6,stroke:#374151,color:#111827
    class p1,p2,p3,p4,p5,p7,p8 agent
    class p6,i6 planned
    class i2,i3,i4,i5,i7,i8,o1,o2,o4,o5,o6,o7 json
    class i1 person
    class o3,o8 human
    class n1,n2,n3,n4,n5,n6,n7,n8 person
```

| Agent | Mode | Does | Input → Output |
|---|---|---|---|
| **1 · Screening Agent** | Interactive · 2 checkpoints | Turns a vague problem into a brief the client approves. Makes no solution or ML choices. | Problem statement → `briefs/*.json` |
| **2 · PDS Debate Agent** (Principal Data Scientist) | Autonomous between 2 checkpoints | Debates the business-to-ML formulation: objectives, metrics, ML problems, targets, mappings, data requirements and risks. Uses no data. | Brief → `formulations/*.json` + `*.debate.md` |
| **3 · Formulation Explainer Agent** | Autonomous between 2 checkpoints | Explains the formulation as an illustrated conversation. Leaves the JSON untouched. | Formulation → `explanations/*.html` |
| **4 · Data Connector Agent** | Interactive · 2 checkpoints · read-only | Asks where each data requirement lives, connects read-only and catalogs metadata only (schemas, row counts, time ranges). | Formulation → `connections/*.json` |
| **5 · EDA Investigation Agent** | Autonomous between 2 checkpoints · read-only | Measures data quality, the target, leakage and segments, and recommends treatments without applying them. Every number traces to a computed result. | Formulation + map → `eda/*.json` + `eda/*.html` |
| **6 · ML Solution Agent** | Planned | Baselines, features, experiments and evaluation (planned scope). Must record every run, with its validation scores, in the experiment registry. Today `test/fixtures/grocery/scripts/run_grocery_experiments.py` stands in; its `--finalize` acts on stage 7's decision. | Formulation + EDA findings → `modelling & experimentation/01_plan` … `03_experiments` |
| **7 · Decisive Agent** | Autonomous between 2 checkpoints · lead + 4 subagents · guard | Chooses the model like a Principal Data Scientist. A criteria analyst fixes the selection metric, gates, meaningful difference and tie-break from the agreed success metrics before any result is read. A script computes the evidence (paired bootstrap intervals), three analysts assess performance, robustness and operations in parallel, and the lead decides. The memo opens with the agreed success metrics. | Registry + brief + formulation → `05_selection/decision/` (`criteria.json`, `evidence.json`, `assessments/`, `decision.json`, `decision.md`) |
| **8 · Experimentation DAG Agent** | Autonomous between 2 checkpoints · allowlist guard | Runs a builder that turns the registry into a checked DAG JSON and a fixed interactive HTML page, then writes a short model comparison whose numbers are audited against the DAG. Trains and recommends nothing. | Registry → `06_reports/experimentation_dag.html` + `.json` + `model_comparison.md` |

---

## 3. Orchestration Flow

```mermaid
flowchart TB
    start(["Business problem"])

    subgraph W1["Wave 1 · human in the loop"]
        a1["1 · Screening Agent"]
    end
    g1{"Brief<br/>approved?"}

    subgraph W2["Wave 2 · autonomous between checkpoints"]
        a2["2 · PDS Debate Agent"]
    end
    g2{"Formulation<br/>saved?"}

    subgraph W3["Wave 3 · parallel branches"]
        a3["3 · Formulation Explainer<br/>2 checkpoints · non-blocking"]
        a4["4 · Data Connector Agent<br/>human in the loop"]
    end
    g4{"Map approved and<br/>a source connected?"}

    subgraph W4["Wave 4 · autonomous between checkpoints"]
        a5["5 · EDA Investigation Agent"]
    end
    g5{"Strict number<br/>audit passed?"}

    subgraph W5["Wave 5 · planned"]
        a6["6 · ML Solution Agent · TBD"]
    end
    g6{"Registry<br/>written?"}

    subgraph W6["Wave 6 · lead + subagents · 2 checkpoints"]
        a7["7 · Decisive Agent<br/>criteria → evidence → 3 analysts ∥ → decision"]
    end
    g7{"Criteria fixed blind,<br/>decision checked?"}
    fin["--finalize<br/>refit, test set once, selection.json"]

    subgraph W7["Wave 7 · autonomous between checkpoints"]
        a8["8 · Experimentation DAG Agent"]
    end
    g8{"DAG data rules pass,<br/>summary audited?"}

    readers(["Stakeholders"])

    start --> a1 --> g1
    g1 -->|"no · keep screening"| a1
    g1 -->|"yes"| a2 --> g2
    g2 -->|"no · retry"| a2
    g2 -->|"yes"| a3
    g2 -->|"yes"| a4
    a3 --> readers
    a4 --> g4
    g4 -->|"no · close access gaps"| a4
    g4 -->|"yes"| a5
    g2 -.->|"Formulation JSON too"| a5
    a5 --> g5
    g5 -->|"no · fix and rebuild"| a5
    g5 -->|"yes"| a6
    a5 --> readers
    a6 --> g6
    g6 -->|"yes"| a7 --> g7
    g7 -->|"no · fix the decision"| a7
    g7 -->|"yes"| fin --> a8 --> g8
    g8 -->|"no · report the broken rules"| a6
    g8 -->|"yes"| readers

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef gate fill:#EDE9FE,stroke:#6D28D9,color:#2E1065
    classDef person fill:#F3F4F6,stroke:#374151,color:#111827
    classDef script fill:#F1F5F9,stroke:#475569,color:#0F172A
    class a1,a2,a3,a4,a5,a7,a8 agent
    class a6 planned
    class g1,g2,g4,g5,g6,g7,g8 gate
    class fin script
    class start,readers person
    style W1 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W2 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W3 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W4 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W5 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W6 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W7 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
```

Each ◇ is a gate the orchestrator checks before it releases the next wave. A failed gate loops back: retry, ask the client, or fix and rebuild. Inside every box, the agent also stops twice for the user (section 3.1); no gate opens while an agent is waiting at a checkpoint.

**Parallelism:** after wave 2, the Explainer and the Data Connector run at the same time. The Explainer can keep running through waves 4 and 5, because nothing waits for it. The EDA agent joins two inputs: the Formulation JSON and the approved Connection map JSON. Inside wave 6, the Decisive Agent runs in a fixed order: the criteria analyst first and alone, then the evidence script, then the performance, robustness and operations analysts in parallel, then the lead's decision. Its guard enforces that order.

**Orchestrator loop** for each agent run (`ds-pipeline`; the statuses it records are section 3.1's):

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Waiting
    Waiting --> Ready: required inputs exist and pass their gates
    Ready --> Running: trigger the agent with resolved input paths
    Running --> Validating: output saved
    Validating --> Done: mandatory output valid
    Validating --> Failed: missing or invalid
    Running --> Failed: error or timeout
    Failed --> Ready: retry
    Failed --> Blocked: retries exhausted or a human is needed
    Done --> [*]: record version and lineage, release downstream
```

| # | Orchestrator responsibility | Today in this repo | Gap |
|--:|---|---|---|
| 1 | Trigger agents in dependency order | `ds-pipeline` runs stages 1 to 8 in order, one `claude -p --agent` session each; `--from`, `--until` and `--skip` pick the range. By hand, `claude --agent …` stage by stage | — |
| 2 | Pass the correct upstream output | `ds-pipeline` names the file the previous stage just saved in each agent's first message. By hand, each agent takes the named file, else the newest dated file upstream. EDA matches the map to the formulation by `agent_metadata.input_file`. | — |
| 3 | Preserve artifact references | `agent_metadata.input_file` in the formulation and connection map; `built_from` lineage in `results/` | Explainer and EDA don't record their inputs (lineage is inferred) |
| 4 | Validate mandatory outputs | `ds-pipeline` sends invalid JSON back to the agent and warns on a missing or incomplete `human_feedback` record; brief and map saved only on client approval; EDA `build_report.py --strict`; the Decisive Agent's `evidence.py --check-criteria` and `--check-decision`; the DAG builder's data rules and its `--audit` of the summary | No check on the formulation's schema at run time |
| 5 | Track execution status | `.pipeline/<run>/state.json`: each stage's status, session, inputs, output, turns, answers, warnings and cost; `ds-pipeline --status` shows it. `results/<problem>/` tracks versions | — |
| 6 | Manage parallel branches | Explainer ∥ Connector possible, but `ds-pipeline` runs them one after the other, because both ask the user questions in one place (the chat or the terminal) | TBD |
| 7 | Block downstream without inputs | Agents stop or ask when an input is missing; EDA refuses an unapproved map | — |
| 8 | Handle failures and retries | `ds-pipeline` retries a dead session twice, continues an agent out of tool-call budget, sends invalid JSON back to be fixed, then marks the stage `BLOCKED` with the reason. Re-running it resumes. A stage re-run by hand adds a `-2`, `-3` suffix instead of overwriting | — |
| 9 | Keep traceability | Ids carried through: `BM*`, `ML*` → requirements `R*` → sources `S*` → findings `F*` → experiments `EXP_*` → the decision, which cites the `BM*` it serves and the registry's and criteria's sha256; versions in `results/`. The user's words carry `U*` and `UR*` ids in every stage's `human_feedback` record, and each stage lists the earlier ones it honoured in `inherited_from_upstream`. | The registry doesn't yet name the EDA findings it used; `results/` doesn't record `modelling & experimentation/` |
| 10 | Run the human feedback checkpoints | Each agent asks its checkpoint question and ends its turn, its message marked `Checkpoint 1 of 2` or `Checkpoint 2 of 2`. The session resumes with the reply (`claude --resume <session> "<reply>"`). The test harnesses do this with `test/hitl_lib.sh`. A subagent returns the checkpoint message to its caller. `ds-pipeline` does this for every stage, relaying each question to the terminal, or to the chat with `/pipeline-orchestrator:solve`. | One user at a time: no web UI or shared queue of open questions |

### 3.1 Human feedback checkpoints

Every agent runs this loop inside its stage. Nothing substantive happens before the user answers checkpoint 1, and nothing is saved or handed off before they answer checkpoint 2. A reply such as "No additional input, proceed." is an answer. Silence is not.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> RECEIVED
    RECEIVED --> INPUT_REVIEW: inputs found
    INPUT_REVIEW --> AWAITING_USER_INPUT: checkpoint 1 asked, turn ends
    AWAITING_USER_INPUT --> AWAITING_USER_INPUT: silence or unclear reply
    AWAITING_USER_INPUT --> ANALYSIS_IN_PROGRESS: user replies, or has nothing to add
    ANALYSIS_IN_PROGRESS --> PRE_FINAL_REVIEW: work done, nothing saved yet
    PRE_FINAL_REVIEW --> AWAITING_USER_FEEDBACK: summary and checkpoint 2 asked
    AWAITING_USER_FEEDBACK --> FEEDBACK_INCORPORATION: changes requested
    FEEDBACK_INCORPORATION --> PRE_FINAL_REVIEW: affected parts redone
    AWAITING_USER_FEEDBACK --> FINALIZED: approved, or nothing to add
    FINALIZED --> HANDED_OFF: output saved with its human_feedback record
    HANDED_OFF --> [*]
```

**How the states show.** `AWAITING_USER_INPUT` and `AWAITING_USER_FEEDBACK` are an ended turn whose message carries the line `**Checkpoint 1 of 2 · before I start**` or `**Checkpoint 2 of 2 · before I finalize**`. Resuming the session with the user's reply moves on. `ds-pipeline` detects the marker, records the status in its state file, shows the question and resumes the session with the answer. It adds `AWAITING_USER_REPLY` for the screener's and connector's other questions, and `PENDING`, `SKIPPED` and `BLOCKED` around the stage. Checkpoint 2's question is the same for every agent: "Before I finalize this stage and pass the results to the next agent, is there anything you would like me to add, modify or investigate further?"

**Using the user's input.** The agent keeps the words verbatim and classifies each point as a business fact, preference, requirement, hypothesis, technical approach or correction. It applies the point where it belongs, and says plainly when it conflicts with an input or with scientific validity. Nothing is dropped: what a stage can't use goes to `pending_items` or `unresolved_conflicts`, for a later stage.

| Stage | Checkpoint 1, before it starts | Checkpoint 2, before it finalizes | Record saved in | Enforced by |
|---|---|---|---|---|
| 1 · Screening | After its first reflection: other context, pain points, constraints or objectives | The draft brief, before approval | the brief's `human_feedback` | the brief is saved only on approval |
| 2 · PDS Debate | After reading the brief: business context the brief lacks | Before saving the formulation and debate | the formulation's `human_feedback` | prompt |
| 3 · Explainer | After reading the formulation: audience, focus, depth | Before writing the HTML | the report content's `human_feedback` (shown as "What you asked for") | prompt |
| 4 · Data Connector | After reading the formulation: other sources, tables, entities or periods | The draft map, before approval | the map's `human_feedback` | the map is saved only on approval |
| 5 · EDA | Before any analysis script: variables, relationships, tests, segments or periods to examine | After every analysis, before the report | `eda/<run>/human_feedback.json` and the findings' `human_feedback` | `build_report.py` refuses findings without both checkpoints completed |
| 7 · Decisive | Before the criteria: what should decide (metric, alert budget, limits, models to rule out) | After the assessments, before the decision | `05_selection/decision/human_feedback.json`, copied into `decision.json` and `selection.json` | guard: no criteria analyst before checkpoint 1, no decision before checkpoint 2; `--check-criteria` makes the criteria use or decline each point |
| 8 · Experimentation DAG | Before the build: what the summary should focus on | After the build, before the summary | `06_reports/human_feedback.json` | prompt; its numbers count as traced in `--audit` |

**Timing matters for the decision.** What the user says at the decisive agent's checkpoint 1 comes before any result is read, so the criteria analyst may use it like the brief: a latency limit becomes a gate, quoted and traced to its `U` id. A request at checkpoint 2, after the results, is post hoc. It can't change `criteria.json`: the lead records it as a deviation with the user's reason, or as an open conflict. A run that fails a gate still can't be approved.

---

## 4. Artifact Handoff Map

```mermaid
flowchart TB
    a1["1 · Screening Agent"]
    brief[/"Screening brief JSON<br/>briefs/*.json"/]
    a2["2 · PDS Debate Agent"]
    form[/"Formulation JSON<br/>formulations/*.json"/]
    deb[/"Debate transcript MD<br/>formulations/*.debate.md"/]
    a3["3 · Formulation Explainer Agent"]
    xhtml[/"Explainer HTML<br/>explanations/*.html"/]
    a4["4 · Data Connector Agent"]
    cmap[/"Connection map JSON<br/>connections/*.json"/]
    audit[/"Access audit log<br/>connections/audit/"/]
    a5["5 · EDA Investigation Agent"]
    fjson[/"EDA findings JSON<br/>eda/*.json"/]
    ehtml[/"EDA report HTML<br/>eda/*.html"/]
    evid[/"EDA evidence<br/>eda/run/ scripts + results"/]
    a6["6 · ML Solution Agent · TBD<br/>stand-in script today"]
    reg[/"Experiment registry + validation scores<br/>01_plan … 03_experiments"/]
    a7["7 · Decisive Agent"]
    crit[/"Criteria · evidence · assessments JSON<br/>05_selection/decision/"/]
    dec[/"Decision JSON + memo MD<br/>05_selection/decision/"/]
    sel[/"selection.json + saved model<br/>05_selection/ · 04_models/"/]
    a8["8 · Experimentation DAG Agent"]
    djson[/"DAG JSON<br/>06_reports/experimentation_dag.json"/]
    dhtml[/"DAG HTML + comparison MD<br/>06_reports/"/]

    a1 --> brief --> a2
    a2 --> form
    a2 --> deb
    form --> a3 --> xhtml
    form --> a4 --> cmap
    a4 --> audit
    form --> a5
    cmap --> a5
    a5 --> fjson
    a5 --> ehtml
    a5 --> evid
    form --> a6
    fjson --> a6
    cmap -.->|"dataset references · TBD"| a6
    a6 --> reg --> a7
    form --> a7
    brief -.->|"non-functional requirements"| a7
    a7 --> crit
    a7 --> dec
    dec -->|"--finalize"| sel
    reg --> a8
    sel --> a8
    a8 --> djson
    a8 --> dhtml

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef json fill:#FEF3C7,stroke:#B45309,color:#451A03
    classDef human fill:#FCE7F3,stroke:#BE185D,color:#500724
    class a1,a2,a3,a4,a5,a7,a8 agent
    class a6 planned
    class brief,form,cmap,fjson,audit,evid,reg,crit,sel,djson json
    class deb,xhtml,ehtml,dec,dhtml human
```

Every artifact in a dated stage folder (stages 1 to 5, except the audit log and the EDA evidence) is also copied, version by version, to `results/<problem>/` by the results-tracker hook, with its lineage. That is where the ML Solution Agent should read its inputs from. The tracker doesn't record `modelling & experimentation/` yet, because its files have fixed names rather than dates.

| Artifact | Producer | Consumers | For |
|---|---|---|---|
| Screening brief JSON | 1 · Screening | 2 · PDS Debate | Machines |
| **Formulation JSON** | 2 · PDS Debate | 3 · Explainer, 4 · Connector, 5 · EDA, 6 · ML Solution | Machines (the core contract) |
| Debate transcript MD | 2 · PDS Debate | Stakeholders | People |
| Explainer HTML | 3 · Explainer | Stakeholders | People |
| **Connection map JSON** | 4 · Connector | 5 · EDA, 6 · ML Solution (dataset references · TBD) | Machines |
| Access audit log | 4 · Connector (guard hook) | Auditors | Audit |
| **EDA findings JSON** | 5 · EDA | 6 · ML Solution | Machines |
| EDA report HTML | 5 · EDA | Stakeholders | People |
| **Experiment registry** + validation scores | 6 · ML Solution (stand-in script today) | 7 · Decisive, 8 · Experimentation DAG | Machines |
| Selection criteria JSON | 7 · Decisive (criteria analyst, before any result) | `evidence.py`, the analysts, the lead, `selection.json` | Machines |
| Evidence JSON, assessments JSON | 7 · Decisive (`evidence.py`; the three analysts) | The lead | Machines |
| **Decision JSON** + decision memo MD | 7 · Decisive (lead) | `--finalize` (JSON); stakeholders (MD) | Both |
| `selection.json` + saved model | `--finalize` (stand-in script today) | 8 · Experimentation DAG | Machines |
| DAG JSON | 8 · Experimentation DAG | Auditors, tools | Machines |
| DAG HTML, comparison MD | 8 · Experimentation DAG | Stakeholders | People |
| `results/<problem>/` | results-tracker hook | Planned: 6 · ML Solution, auditors | Both |

---

## 5. Agent Dependency Summary

| Agent | Waits for (hard inputs) | Start gate | Runs in parallel with | Human needed |
|---|---|---|---|---|
| 1 · Screening | Business problem | — | Nothing upstream | Yes · client Q&A, 2 checkpoints and approval |
| 2 · PDS Debate | Screening brief JSON | Brief approved | — | Yes · 2 checkpoints |
| 3 · Explainer | Formulation JSON | Formulation saved | 4 · Connector, 5 · EDA, 6 · ML Solution | Yes · 2 checkpoints |
| 4 · Data Connector | Formulation JSON | Formulation saved | 3 · Explainer | Yes · data locations, 2 checkpoints and approval |
| 5 · EDA Investigation | Formulation JSON + Connection map JSON | Map approved, at least 1 source connected | 3 · Explainer | Yes · 2 checkpoints |
| 6 · ML Solution | Formulation JSON + EDA findings JSON (+ dataset references · TBD) | EDA built and audited | 3 · Explainer | TBD |
| 7 · Decisive | Experiment registry with validation scores + brief + Formulation JSON | Registry written | 3 · Explainer | Yes · 2 checkpoints (the analysts never ask) |
| 8 · Experimentation DAG | Experiment registry (plan + registry; selection optional) | Decision made and `--finalize` run, or registry written | 3 · Explainer | Yes · 2 checkpoints |

**Interface notes, checked against the agent prompts:**
- Numbering follows the repo's stages. The baseline brief's "Agent 4 / Agent 5" are stages 5 and 6 here, and the Data Connector is stage 4.
- The Screening Agent records no ML opportunities: its prompt forbids solution choices. ML framing starts at stage 2.
- The formulation's handoff names a "Data Investigation Agent". Stages 4 and 5 together fill that role.
- The PDS Debate, Explainer, EDA, Decisive and Experimentation DAG agents work on their own between their two checkpoints. Headless, each checkpoint ends the run, and resuming the session with the user's reply continues it. The Decisive Agent is the only one that starts subagents: its lead starts its four analysts, the guard lets it start only those, in order, and only the lead talks to the user. The Screening and Data Connector agents need a live session with the client throughout, so `ds-pipeline` routes every one of their questions to the person at the terminal.
- Each stage's `human_feedback` record travels with its output. The next agent reads it, honours the user's requirements, and lists them in its own `inherited_from_upstream`.
