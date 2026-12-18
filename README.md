# AML Investigator

<!-- progress:start -->
**Progress:** `███████████████░░░░░` **74%** (17/23 roadmap tasks)

<details><summary>By week</summary>

| Phase | Done |
|---|---|
| Week 0 (Dec 5–7): Specs and data spike | `█████████░` 7/8 |
| Week 1 (Dec 8–14): Data and agent core | `██████████` 3/3 |
| Week 2 (Dec 15–21): Product, quality and finish | `██████░░░░` 7/12 |

</details>

_Generated from `ROADMAP.md` by `scripts/update_progress.py`._
<!-- progress:end -->

**Three AI agents investigate a money-laundering alert, recommend what to do, and draft the
report. Every sentence links to the evidence behind it, and a person makes the final call.**

![A case: the report in the middle, with a sentence and its evidence highlighted](docs/images/case.png)

## The problem

Banks run rules over every transaction, and the rules raise thousands of alerts a day.
Roughly 90–95% are false alarms, yet an analyst spends 30–90 minutes on each one:
collecting payments, checking the customer, screening names, and writing it all down.

This project does that first pass in about a minute, and leaves a person something they
can check in about two.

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

Blue steps use a language model, green ones are plain code, and yellow is a person. After
the review, an investigator can keep asking questions about the case, and the model can
look up other accounts to answer.

**Code owns the facts and the safety-critical decisions. The model reads, explains and
writes.** In practice:

- **The model never writes a number.** It writes a placeholder such as
  `{{T1.inbound_usd}}`, and code fills in the value. The model server can't even produce a
  digit outside a placeholder.
- **Every sentence cites its evidence**, and a check rejects the ones that don't hold up.
- **A confirmed sanctions or news match always goes to a person**, whatever the model says.
- **The model can't close a risky case.** A case closes without a person only if the risk
  score is very low *and* the model agrees.
- **Everything is logged:** every model call, its prompt version, and every human action.

## What I measured, and what changed because of it

| Question | Finding | What I did |
|---|---|---|
| Does the model decide better than a simple risk model? | No, about the same. On 180 alerts with 60 real cases it caught 50, and the score caught 47 for as many escalations | Code decides what may close; the model explains, and can keep a case open |
| Is the model's "close" safe by itself? | No. It closed 10 of those 60 real cases | It needs a very low risk score too |
| Why did it miss schemes? | They show one step away from the customer, where no tool looked | A new tool for the accounts around the customer. Alerts that can safely close: 31% → 54% |
| Does letting the model investigate borderline alerts help? | Not in an early test: one more real case for three more false alarms | Left out |
| Can a citation check catch every mistake? | No. A real number can sit in a wrong sentence, such as fan-in called fan-out | A second model now checks each sentence |

"Safely close" means at a cutoff that keeps 95% of the real cases, cross-validated on 15,053
alerts. The final measurement, on 500 alerts that nothing was tuned on, is still to come.
Details are in `docs/decisions/` and `specs/agents/13-evals.md`.

## Why this matters to a bank

- **Time:** analysts start from a finished file instead of a blank page.
- **Audit:** a regulator can ask why a case was closed, and get the evidence, the score's
  reasons, the model and prompt versions, and who approved it.
- **Control:** the parts that must never be wrong are rules and statistics, not a prompt.
- **Privacy:** the model has open weights and sits behind a standard interface, so a bank
  could run it on its own servers.

## Limits

- **All data is synthetic:** IBM's AMLworld transactions, plus generated customers and news.
  Real laundering is messier. The public OFAC sanctions list is real, but only invented
  people are ever matched.
- The demo uses a free hosted model, which is sometimes busy. A backup model takes over.
- There is no login. A reviewer types a name; a bank would connect its own sign-in.
- Nothing is filed with a regulator.

## What is in it

| Folder | What |
|---|---|
| `app/agents` | Python: data pipeline, analyst tools, LangGraph agents, FastAPI, worker, evaluation |
| `app/web` | TypeScript, Next.js: alert queue, case view with clickable evidence, review |
| `specs`, `docs/decisions` | What it should do, and why it changed |
| `infra/docker` | The whole app with one command |

## Spec-driven workflow

1. **Specify:** write or update the spec (what and why, acceptance criteria). No code yet.
2. **Plan:** add a `## Plan` section to the spec (how: files, libraries, data flow).
3. **Tasks:** break the plan into checkboxes in `ROADMAP.md`.
4. **Implement:** build until the spec's acceptance criteria pass.
5. **Record:** log decisions that change direction in `docs/decisions/NNN-title.md`.

A spec is the source of truth. If the code needs to differ, change the spec first.

## Spec index

- `specs/00-constitution.md`: non-negotiable principles
- `specs/01-interface-contract.md`: how the agents talk to a model
- `specs/02-ci-cd.md`: GitHub Actions CI and image builds
- `specs/agents/README.md`: architecture and scope overview (start here)
- `specs/agents/10-domain-and-data.md`: datasets, synthetic data, alerts, ground truth
- `specs/agents/11-agent-graph.md`: LangGraph nodes, evidence and claims, citation check, follow-up questions
- `specs/agents/12-api-and-ui.md`: API, investigator screen, approvals
- `specs/agents/13-evals.md`: quality metrics and eval harness

Decision records are in `docs/decisions/`.

## Run it locally

Needs Docker, [uv](https://docs.astral.sh/uv/), the HI-Small data (spec 10), and a free
model key from [build.nvidia.com](https://build.nvidia.com): run `cp .env.example .env` and
fill in `NVIDIA_API_KEY`.

```bash
make db-up && make data   # once: the database, alerts and synthetic customers
make up                   # postgres, api, worker and web in Docker
```

Then open http://localhost:3000. The API and its docs are at http://localhost:8000/docs.
For development, `make api`, `make worker` and `make web` run the same three outside
Docker, with reloading.

## Status

See `ROADMAP.md`.

## Licence

The code is under the MIT licence (`LICENSE`). The AMLworld data is not included, and has
its own terms.
