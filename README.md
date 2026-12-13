# AML Investigator

<!-- progress:start -->
**Progress:** `███████████░░░░░░░░░` **54%** (13/24 roadmap tasks)

<details><summary>By week</summary>

| Phase | Done |
|---|---|
| Week 0 (Dec 5–7): Specs and data spike | `█████████░` 7/8 |
| Week 1 (Dec 8–14): Data and agent core (Part 1) | `██████████` 3/3 |
| Week 2 (Dec 15–21): Product and evals (Part 1) · Baseline (Part 2) | `████░░░░░░` 3/7 |
| Week 3 (Dec 22–28): Optimization (Part 2) | `░░░░░░░░░░` 0/3 |
| Week 4 (Dec 29–Jan 4): Ship it | `░░░░░░░░░░` 0/3 |

</details>

_Generated from `ROADMAP.md` by `scripts/update_progress.py`._
<!-- progress:end -->

A self-hosted, multi-agent system that automates Level-1 AML alert investigation:
it triages transaction-monitoring alerts, gathers evidence, decides close vs. escalate,
and drafts SAR narratives for human approval. It runs entirely on open-weight models
served on infrastructure that has been tuned for this agent workload.

**Problem:** Transaction-monitoring systems generate thousands of alerts per day, and
roughly 90–95% are false positives. An L1 analyst spends 30–90 minutes on each one.
**Goal:** Cut that to about 2 minutes of analyst review per alert, with every claim
traceable to evidence and no data leaving the deployment.

## Two parts

| Part | Folder | Spec | What it proves |
|---|---|---|---|
| **1. Agent system** | `app/agents` (Python, LangGraph, FastAPI) and `app/web` (TypeScript, Next.js) | `specs/part1-agents/` | Multi-agent design, human review in the loop, auditability, evals |
| **2. Infra and inference** | `infra/` | `specs/part2-infra/` | Self-hosting, serving optimization, benchmarking, observability |

The parts meet only at **`specs/01-interface-contract.md`**. Part 1 talks to any
OpenAI-compatible endpoint, so it runs against llama.cpp/MLX on a Mac during development
and against vLLM on a rented GPU for benchmarks. Part 2 tunes those endpoints without
touching agent code.

## Spec-driven workflow

1. **Specify:** write or update the spec (what and why, acceptance criteria). No code yet.
2. **Plan:** add a `## Plan` section to the spec (how: files, libraries, data flow).
3. **Tasks:** break the plan into checkboxes in `ROADMAP.md`.
4. **Implement:** build until the spec's acceptance criteria pass.
5. **Record:** log decisions that change direction in `docs/decisions/NNN-title.md`.

A spec is the source of truth. If the code needs to differ, change the spec first.

## Spec index

- `specs/00-constitution.md`: non-negotiable principles
- `specs/01-interface-contract.md`: the boundary between Part 1 and Part 2
- `specs/02-ci-cd.md`: GitHub Actions CI, nightly smoke run, image builds, GPU pod reaper
- Part 1
  - `specs/part1-agents/README.md`: architecture and scope overview (start here)
  - `specs/part1-agents/10-domain-and-data.md`: datasets, synthetic data, alert generation, ground truth
  - `specs/part1-agents/11-agent-graph.md`: LangGraph nodes, state, evidence and claims, citation check, follow-up questions
  - `specs/part1-agents/12-api-and-ui.md`: FastAPI service, Next.js investigator UI, approvals
  - `specs/part1-agents/13-evals.md`: quality metrics and eval harness
- Part 2
  - `specs/part2-infra/20-serving-baseline.md`: models, hardware, deployment, baseline
  - `specs/part2-infra/21-benchmark-harness.md`: workload replay, SLOs, goodput
  - `specs/part2-infra/22-optimization-experiments.md`: experiment log (hypothesis, then result)

Decision records are in `docs/decisions/`. Start with `001-simplify-scope.md`.
  - `specs/part2-infra/23-observability.md`: traces, metrics, dashboards

## Run it locally

Needs Docker, [uv](https://docs.astral.sh/uv/) and the HI-Small data (spec 10).

```bash
make db-up && make data   # once: the database, alerts and synthetic customers
make models               # once: the local model (about 6 GB)
make llm                  # serve the model on the host (about 7 GB of RAM)
make up                   # postgres, api, worker and web in Docker
```

Then open http://localhost:3000. The API and its docs are at http://localhost:8000/docs.
For development, `make api`, `make worker` and `make web` run the same three outside
Docker, with reloading.

## Status

See `ROADMAP.md`.
