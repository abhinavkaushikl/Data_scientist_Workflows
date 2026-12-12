# Multi-Agent Data Science Workflow

Six Claude Code agents take a vague business problem through to an evidence-based data investigation and, at the end, an interactive history of every modelling experiment. Stage 6, the ML Solution Agent, is planned; for the worked example, `scripts/run_grocery_experiments.py` stands in for it and writes a real experiment registry. **JSON files are the machine-to-machine contracts. HTML reports are for people.** Stages 1 to 5 hand off dated files in a stage folder, `<folder>/<YYYY-MM-DD>-<name>.<ext>`; stages 6 and 7 use the fixed folders of `modelling & experimentation/` (`01_plan` to `05_selection`, then `06_reports`).

| Legend | |
|---|---|
| 🟦 Agent | 🟪 Orchestrator and results repository |
| 🟩 Data connectors and client data sources | 🟨 Machine-readable artifact (JSON) |
| 🟥 Human-readable artifact (HTML, MD) | ⬜ Dashed outline: planned or TBD |

> **Orchestrator status: TBD.** No orchestration framework exists in this repo yet. Today the user runs each stage in order (`claude --agent …`). File-naming conventions pass the inputs along, and the `results-tracker` hook keeps versions and lineage. The orchestrator below is the target role. Section 3 maps each of its responsibilities to what exists today.

---

## 1. Overall Architecture

```mermaid
flowchart TB
    orch{{"Orchestrator · TBD<br/>triggers · routes inputs · checks gates · retries"}}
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
            a7["7 · Experimentation DAG Agent<br/>allowlist guard hook"]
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
    a7 -->|"DAG HTML · comparison MD"| readers
    PIPE -.->|"every saved artifact, versioned"| tracker

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef orchestr fill:#EDE9FE,stroke:#6D28D9,color:#2E1065,stroke-width:2px
    classDef data fill:#DCFCE7,stroke:#15803D,color:#052E16
    classDef person fill:#F3F4F6,stroke:#374151,color:#111827
    class a1,a2,a3,a4,a5,a7 agent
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

**Critical path:** 1 → 2 → 4 → 5 → 6 → 7. Agent 3 is a side branch, and nothing waits for it.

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
        i7[/"Experiment registry<br/>plan · every run · selection"/]
    end

    subgraph PROC["AGENT PROCESSING"]
        p1["1 · Screening Agent<br/>clarifies the problem with the client"]
        p2["2 · PDS Debate Agent<br/>two scientists debate the ML framing"]
        p3["3 · Formulation Explainer Agent<br/>explains it as scenes"]
        p4["4 · Data Connector Agent<br/>finds and catalogs the data"]
        p5["5 · EDA Investigation Agent<br/>investigates the data"]
        p6["6 · ML Solution Agent<br/>planned · stand-in script today"]
        p7["7 · Experimentation DAG Agent<br/>draws the modelling history"]
    end

    subgraph OUT["OUTPUT"]
        o1[/"Screening brief JSON<br/>briefs/*.json"/]
        o2[/"Formulation JSON + debate MD<br/>formulations/*.json"/]
        o3[/"Explainer HTML<br/>explanations/*.html"/]
        o4[/"Connection map JSON + audit log<br/>connections/*.json"/]
        o5[/"EDA findings JSON + EDA report HTML<br/>eda/*.json · eda/*.html"/]
        o6[/"Experiment registry<br/>01_plan … 05_selection"/]
        o7[/"DAG HTML + DAG JSON + comparison MD<br/>06_reports/"/]
    end

    subgraph NEXT["NEXT CONSUMER"]
        n1(["2 · PDS Debate Agent"])
        n2(["3 · Explainer · 4 · Connector<br/>5 · EDA · 6 · ML Solution"])
        n3(["Stakeholders"])
        n4(["5 · EDA Agent<br/>6 · ML Solution · TBD"])
        n5(["6 · ML Solution Agent · JSON<br/>Stakeholders · HTML"])
        n6(["7 · Experimentation DAG Agent"])
        n7(["Stakeholders · auditors"])
    end

    i1 --> p1 --> o1 --> n1
    i2 --> p2 --> o2 --> n2
    i3 --> p3 --> o3 --> n3
    i4 --> p4 --> o4 --> n4
    i5 --> p5 --> o5 --> n5
    i6 --> p6 --> o6 --> n6
    i7 --> p7 --> o7 --> n7

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef json fill:#FEF3C7,stroke:#B45309,color:#451A03
    classDef human fill:#FCE7F3,stroke:#BE185D,color:#500724
    classDef person fill:#F3F4F6,stroke:#374151,color:#111827
    class p1,p2,p3,p4,p5,p7 agent
    class p6,i6 planned
    class i2,i3,i4,i5,i7,o1,o2,o4,o5,o6 json
    class i1 person
    class o3,o7 human
    class n1,n2,n3,n4,n5,n6,n7 person
```

| Agent | Mode | Does | Input → Output |
|---|---|---|---|
| **1 · Screening Agent** | Interactive | Turns a vague problem into a brief the client approves. Makes no solution or ML choices. | Problem statement → `briefs/*.json` |
| **2 · PDS Debate Agent** (Principal Data Scientist) | Autonomous | Debates the business-to-ML formulation: objectives, metrics, ML problems, targets, mappings, data requirements and risks. Uses no data. | Brief → `formulations/*.json` + `*.debate.md` |
| **3 · Formulation Explainer Agent** | Autonomous | Explains the formulation as an illustrated conversation. Leaves the JSON untouched. | Formulation → `explanations/*.html` |
| **4 · Data Connector Agent** | Interactive · read-only | Asks where each data requirement lives, connects read-only and catalogs metadata only (schemas, row counts, time ranges). | Formulation → `connections/*.json` |
| **5 · EDA Investigation Agent** | Autonomous · read-only | Measures data quality, the target, leakage and segments, and recommends treatments without applying them. Every number traces to a computed result. | Formulation + map → `eda/*.json` + `eda/*.html` |
| **6 · ML Solution Agent** | Planned | Baselines, features, model selection, experiments and evaluation (planned scope). Must record every run in the experiment registry. Today `scripts/run_grocery_experiments.py` stands in. | Formulation + EDA findings → `modelling & experimentation/01_plan` … `05_selection` |
| **7 · Experimentation DAG Agent** | Autonomous · allowlist guard | Runs a builder that turns the registry into a checked DAG JSON and a fixed interactive HTML page, then writes a short model comparison whose numbers are audited against the DAG. Trains and recommends nothing. | Registry → `06_reports/experimentation_dag.html` + `.json` + `model_comparison.md` |

---

## 3. Orchestration Flow

```mermaid
flowchart TB
    start(["Business problem"])

    subgraph W1["Wave 1 · human in the loop"]
        a1["1 · Screening Agent"]
    end
    g1{"Brief<br/>approved?"}

    subgraph W2["Wave 2 · autonomous"]
        a2["2 · PDS Debate Agent"]
    end
    g2{"Formulation<br/>saved?"}

    subgraph W3["Wave 3 · parallel branches"]
        a3["3 · Formulation Explainer<br/>autonomous · non-blocking"]
        a4["4 · Data Connector Agent<br/>human in the loop"]
    end
    g4{"Map approved and<br/>a source connected?"}

    subgraph W4["Wave 4 · autonomous"]
        a5["5 · EDA Investigation Agent"]
    end
    g5{"Strict number<br/>audit passed?"}

    subgraph W5["Wave 5 · planned"]
        a6["6 · ML Solution Agent · TBD"]
    end
    g6{"Registry<br/>written?"}

    subgraph W6["Wave 6 · autonomous"]
        a7["7 · Experimentation DAG Agent"]
    end
    g7{"DAG data rules pass,<br/>summary audited?"}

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
    g7 -->|"no · report the broken rules"| a6
    g7 -->|"yes"| readers

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef gate fill:#EDE9FE,stroke:#6D28D9,color:#2E1065
    classDef person fill:#F3F4F6,stroke:#374151,color:#111827
    class a1,a2,a3,a4,a5,a7 agent
    class a6 planned
    class g1,g2,g4,g5,g6,g7 gate
    class start,readers person
    style W1 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W2 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W3 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W4 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W5 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    style W6 fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
```

Each ◇ is a gate the orchestrator checks before it releases the next wave. A failed gate loops back: retry, ask the client, or fix and rebuild.

**Parallelism:** after wave 2, the Explainer and the Data Connector run at the same time. The Explainer can keep running through waves 4 and 5, because nothing waits for it. The EDA agent joins two inputs: the Formulation JSON and the approved Connection map JSON.

**Orchestrator loop** (target behaviour for each agent run; framework TBD):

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
| 1 | Trigger agents in dependency order | The user runs `claude --agent …` stage by stage | TBD |
| 2 | Pass the correct upstream output | Each agent takes the named file, else the newest dated file upstream. EDA matches the map to the formulation by `agent_metadata.input_file`. | — |
| 3 | Preserve artifact references | `agent_metadata.input_file` in the formulation and connection map; `built_from` lineage in `results/` | Explainer and EDA don't record their inputs (lineage is inferred) |
| 4 | Validate mandatory outputs | Brief and map saved only on client approval; EDA `build_report.py --strict`; the DAG builder's data rules and its `--audit` of the summary | No check on the formulation's schema at run time |
| 5 | Track execution status | `results/<problem>/manifest.json` and `CHANGELOG.md` track versions, not run states | TBD |
| 6 | Manage parallel branches | Explainer ∥ Connector possible; nothing coordinates them | TBD |
| 7 | Block downstream without inputs | Agents stop or ask when an input is missing; EDA refuses an unapproved map | — |
| 8 | Handle failures and retries | Manual re-run: stages 1–4 add a `-2`, `-3` suffix instead of overwriting | TBD |
| 9 | Keep traceability | Ids carried through: `BM*`, `ML*` → requirements `R*` → sources `S*` → findings `F*` → experiments `EXP_*`; versions in `results/` | The registry doesn't yet name the EDA findings it used; `results/` doesn't record `modelling & experimentation/` |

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
    reg[/"Experiment registry<br/>01_plan … 05_selection"/]
    a7["7 · Experimentation DAG Agent"]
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
    a7 --> djson
    a7 --> dhtml

    classDef agent fill:#DBEAFE,stroke:#1D4ED8,color:#0F172A,stroke-width:1.5px
    classDef planned fill:#F8FAFC,stroke:#64748B,color:#334155,stroke-dasharray:5 4
    classDef json fill:#FEF3C7,stroke:#B45309,color:#451A03
    classDef human fill:#FCE7F3,stroke:#BE185D,color:#500724
    class a1,a2,a3,a4,a5,a7 agent
    class a6 planned
    class brief,form,cmap,fjson,audit,evid,reg,djson json
    class deb,xhtml,ehtml,dhtml human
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
| **Experiment registry** | 6 · ML Solution (stand-in script today) | 7 · Experimentation DAG | Machines |
| DAG JSON | 7 · Experimentation DAG | Auditors, tools | Machines |
| DAG HTML, comparison MD | 7 · Experimentation DAG | Stakeholders | People |
| `results/<problem>/` | results-tracker hook | Planned: 6 · ML Solution, auditors | Both |

---

## 5. Agent Dependency Summary

| Agent | Waits for (hard inputs) | Start gate | Runs in parallel with | Human needed |
|---|---|---|---|---|
| 1 · Screening | Business problem | — | Nothing upstream | Yes · client Q&A and approval |
| 2 · PDS Debate | Screening brief JSON | Brief approved | — | No |
| 3 · Explainer | Formulation JSON | Formulation saved | 4 · Connector, 5 · EDA, 6 · ML Solution | No |
| 4 · Data Connector | Formulation JSON | Formulation saved | 3 · Explainer | Yes · data locations and approval |
| 5 · EDA Investigation | Formulation JSON + Connection map JSON | Map approved, at least 1 source connected | 3 · Explainer | No |
| 6 · ML Solution | Formulation JSON + EDA findings JSON (+ dataset references · TBD) | EDA built and audited | 3 · Explainer | TBD |
| 7 · Experimentation DAG | Experiment registry (plan + registry; selection optional) | Registry written | 3 · Explainer | No |

**Interface notes, checked against the agent prompts:**
- Numbering follows the repo's stages. The baseline brief's "Agent 4 / Agent 5" are stages 5 and 6 here, and the Data Connector is stage 4.
- The Screening Agent records no ML opportunities: its prompt forbids solution choices. ML framing starts at stage 2.
- The formulation's handoff names a "Data Investigation Agent". Stages 4 and 5 together fill that role.
- The PDS Debate, Explainer, EDA and Experimentation DAG agents can run headless or as delegated subagents. The Screening and Data Connector agents need a live session with the client, so an orchestrator must route their questions to a person.
