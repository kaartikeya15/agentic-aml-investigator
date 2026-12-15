# AML Investigator

<!-- progress:start -->
**Progress:** `█████████████░░░░░░░` **67%** (14/21 roadmap tasks)

<details><summary>By week</summary>

| Phase | Done |
|---|---|
| Week 0 (Dec 5–7): Specs and data spike | `█████████░` 7/8 |
| Week 1 (Dec 8–14): Data and agent core | `██████████` 3/3 |
| Week 2 (Dec 15–21): Product, quality and finish | `████░░░░░░` 4/10 |

</details>

_Generated from `ROADMAP.md` by `scripts/update_progress.py`._
<!-- progress:end -->

A multi-agent system for banks that automates Level-1 AML alert investigation:
it triages transaction-monitoring alerts, gathers evidence, decides close vs. escalate,
and drafts SAR narratives for human approval. It uses an open-weight model that a bank can
host itself; this demo calls a hosted copy, with synthetic data only.

**Problem:** Transaction-monitoring systems generate thousands of alerts per day, and
roughly 90–95% are false positives. An L1 analyst spends 30–90 minutes on each one.
**Goal:** Cut that to about 2 minutes of analyst review per alert, with every claim
traceable to evidence.

## What is in it

| Folder | What |
|---|---|
| `app/agents` | Python: data pipeline, analyst tools, LangGraph agents, API, worker, evals |
| `app/web` | TypeScript, Next.js: alert queue, case view with clickable evidence, review |
| `specs`, `docs/decisions` | What it should do, and why it changed |
| `infra/docker` | The whole app with one command |

The main idea: **code owns the facts and the safety-critical decisions; the AI reads,
explains and writes.** The model never writes a number. It writes a placeholder such as
`{{T1.inbound_usd}}`, code fills in the value, and every sentence links to its evidence.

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

Needs Docker, [uv](https://docs.astral.sh/uv/) the HI-Small data (spec 10), and a free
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
