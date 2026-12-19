# Agentic AML Investigator

[![CI](https://github.com/kaartikeya15/agentic-aml-investigator/actions/workflows/ci.yml/badge.svg)](https://github.com/kaartikeya15/agentic-aml-investigator/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-agents-1C3C3C)
![Next.js 16](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

**AI agents investigate anti-money-laundering alerts, recommend closing or escalating, and
draft the report. Every sentence links to the evidence behind it, code controls what may
close, and a person makes the final call.**

On 500 held-out alerts it **catches 97% of the laundering while closing half of all alerts
without a person**, and 92% of the sentences the model writes are supported by the
evidence they cite.

![A case: the report in the middle, with a sentence and its evidence highlighted](docs/images/case.png)

## The problem

Banks run rules over every transaction, and the rules raise thousands of alerts a day.
Roughly 90–95% are false alarms, yet an analyst spends 30–90 minutes on each: collecting
payments, checking the customer, screening names, and writing it all down.

This system does that first pass in about a minute, and leaves a person something they can
check in about two.

## Results

Measured once on 500 alerts that nothing was tuned on, 170 of them real laundering. The
closing cutoff was fixed beforehand on other alerts. Full tables, intervals and what
didn't work: **[docs/results.md](docs/results.md)**.

| | Real cases caught | Alerts closed without a person |
|---|---|---|
| **The system** | **97.1%** (165 of 170) | **51.2%** |
| The model's own recommendation | 78.8% | 80.0% |
| The risk score alone | 96.5% | 56.2% |
| Gradient-boosted model, no LLM | 97.1% | 28.9% |
| Always escalate | 100% | 0% |

| Reports | |
|---|---|
| Escalation reports passing the citation check | 183 of 183 |
| AI-written sentences supported by their evidence (checked by a second model) | 91.6% |
| … in escalation reports only | 86.3% |

**What I learned from it:**

- **The model alone is not safe to close cases.** It would have closed 36 real ones. So
  code decides what may close, and the system misses 5.
- **The model barely changes *which* alerts close**: the risk score alone does as well. Its
  value is what a person reads: the findings, the cited report, and answers to questions.
- **Better evidence beat better prompting.** A network tool and a stronger risk score took
  safely closable alerts from 33% to 56%.
- **Escalation reports are the weak spot.** About one sentence in seven misreads its
  evidence, such as calling a fan-in a fan-out. The judge measures it; it is the next thing
  to fix.

## How it works

```mermaid
flowchart LR
  A[Alert] --> B[Intake]
  B --> C[Transaction analyst]
  B --> D[Network analyst]
  B --> E[Sanctions and news<br>screening]
  C --> F[Risk score]
  D --> F
  E --> F
  F --> G{Decision}
  G -->|close| H[Close memo]
  G -->|escalate| I[Report writer]
  I --> J[Citation check]
  J -->|faulty sentence| I
  J --> K[Human review]
  H -->|very low risk| L[Closed]
  H -->|anything else| K
  K --> M[Closed or escalated]
  classDef ai fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b
  classDef code fill:#d1fae5,stroke:#059669,color:#064e3b
  classDef person fill:#fef3c7,stroke:#d97706,color:#78350f
  class C,D,E,G,I ai
  class B,F,H,J code
  class K person
```

Blue steps use a language model, green ones are plain code, and yellow is a person. The
three analysts run in parallel in a LangGraph graph; the review step pauses the graph until
a person acts. Afterwards an investigator can keep asking questions, and the model can look
up other accounts to answer.

### Code owns the facts; the model reads, explains and writes

```mermaid
flowchart LR
  subgraph Code["Code: facts and safety"]
    T[Tools compute every<br>amount, count and date]
    R[Risk score]
    P[Policy: a confirmed<br>sanctions or news match<br>always escalates]
  end
  subgraph Model["Model: reading and writing"]
    W["Writes sentences with<br>placeholders, e.g.<br>#123;#123;T1.inbound_usd#125;#125;"]
  end
  subgraph Check["Code: checks"]
    C[Fills in the values and<br>rejects uncited sentences<br>or stray numbers]
    G[Closes a case only if the<br>score is very low and<br>the model agrees]
  end
  T --> W --> C --> H[Person reviews]
  R --> G
  W --> G
  P --> H
  G --> H
```

- **The model never writes a number.** It writes a placeholder, and code fills in the value.
  The model server can't even produce a digit outside a placeholder.
- **Every sentence cites its evidence**, and a check rejects the ones that don't hold up.
- **A confirmed sanctions or news match always goes to a person**, whatever the model says.
- **The model can keep a case open, but can't close a risky one.**
- **Everything is logged:** every model call, its prompt version, and every human action.

## Why this matters to a bank

- **Time:** analysts start from a finished file instead of a blank page.
- **Audit:** a regulator can ask why a case was closed, and get the evidence, the score's
  reasons, the model and prompt versions, and who approved it.
- **Control:** the parts that must never be wrong are rules and statistics, not a prompt.
- **Privacy:** the models have open weights behind a standard interface, so a bank could
  run them on its own servers.

## Design decisions

| | |
|---|---|
| [A small system on purpose](docs/decisions/001-simplify-scope.md) | Three analysts and a code-only citation check, not five agents and an LLM critic |
| [Profiling the data first](docs/decisions/002-data-spike.md) | Rule thresholds that fit the data |
| [A hosted open-weight model](docs/decisions/003-hosted-model.md) | Open weights behind a standard interface; how the model was chosen |
| [A stronger risk score, shown to the model](docs/decisions/004-risk-score-v3.md) | 150 small trees whose every score splits into reasons |
| [Code limits what may close](docs/decisions/005-automatic-closing.md) | And why the borderline investigator was dropped |

## Limits

- **All data is synthetic:** IBM's AMLworld transactions, plus generated customers and
  news ([data card](docs/data-card.md)). Real laundering is messier. The public OFAC
  sanctions list is real, but only invented people are ever matched.
- **The monitoring rules see about a fifth of the laundering.** Recall is measured on
  alerts.
- The demo uses free hosted models, which are sometimes busy. Backup models take over.
- There is no login. A reviewer types a name; a bank would connect its own sign-in.
- Nothing is filed with a regulator.

## Tech

| | |
|---|---|
| `app/agents` | Python 3.12, LangGraph, FastAPI, Postgres: data pipeline, analyst tools, agents, API, worker, evaluation |
| `app/web` | Next.js 16 and TypeScript: alert queue, case view with clickable evidence, review |
| `infra/docker` | Docker Compose: the whole app with one command |
| `specs` | What each part must do, written before the code ([overview](specs/agents/README.md)) |

Models: Nemotron 3 Ultra (agents) and GLM 5.3 Flash (report judge), through NVIDIA's free
API.

## Run it locally

Needs Docker, [uv](https://docs.astral.sh/uv/), the HI-Small files from Kaggle ("IBM
Transactions for Anti Money Laundering") in `data/raw/`, and a free model key from
[build.nvidia.com](https://build.nvidia.com): run `cp .env.example .env` and fill in
`NVIDIA_API_KEY`.

```bash
make db-up && make data   # once: the database, alerts and synthetic customers
make up                   # postgres, api, worker and web in Docker
```

Then open http://localhost:3000. The API docs are at http://localhost:8000/docs.

```bash
make check                # lint, types and tests
make eval NAME=run1       # the 500 evaluation alerts (resumable)
make judge NAME=run1      # a second model checks every report sentence
```

## Licence

The code is under the [MIT licence](LICENSE). The AMLworld data is not included and has its
own terms.
