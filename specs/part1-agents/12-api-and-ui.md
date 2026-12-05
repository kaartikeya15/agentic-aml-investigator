# 12 — API (Python) and Investigator UI (TypeScript)

**Status:** draft

## Why

The human review step is the product. A bank will only adopt this if an investigator can
check the agent's reasoning against the evidence within a couple of minutes, then
approve, edit or override, with all of it audited.

## Service: `app/agents` (FastAPI)

| Method | Path | Purpose |
|---|---|---|
| GET | `/alerts?status=&rule=&qa=&page=` | Alert queue |
| POST | `/cases/{alert_id}/run` | Start an investigation (interactive priority) |
| POST | `/batch/runs` | Queue N alerts (batch priority) |
| GET | `/cases/{id}` | Full case: state, evidence, findings, risk score, decision, draft, citation reports |
| GET | `/cases/{id}/events` | SSE stream of node start/finish and token streaming for the writer |
| POST | `/cases/{id}/review` | `{action: approve|edit|override, edited_draft?, reason}` resumes the interrupt |
| POST | `/cases/{id}/ask` | Investigator follow-up question (interactive, spec 11 `ask`) |
| GET | `/cases/{id}/audit` | Ordered audit log |
| GET | `/metrics` | Prometheus (app-level metrics, spec 23) |

Queue: Postgres-backed (`SELECT … FOR UPDATE SKIP LOCKED`). No Redis.

## UI: `app/web` (Next.js and TypeScript)

The TypeScript API client is generated from the FastAPI OpenAPI schema (`openapi-typescript`).

**Screens**

1. **Alert queue:** table with filters (rule, status, priority, QA sample) and a
   "Run batch" control.
2. **Case view** (main screen)
   - Left: alert summary, recommended action, risk score, typology
   - Centre: the SAR draft or close memo. **Every claim is a clickable chip** that
     highlights its evidence.
   - Right: evidence panel with tabs (Transactions, KYC, Network, Screening). The
     Network tab is a table of counterparties and paths, not a graph drawing.
   - Ask box: follow-up questions, answers shown as cited claims
   - Live progress of the graph run (from SSE), showing which node is running
   - Approve / Edit / Override, with a required reason on override
   - **Audit tab:** timeline of node runs, model and prompt versions, questions asked,
     human actions

## Acceptance criteria

- [ ] From the UI an investigator can run a case, watch progress, inspect every claim's
      evidence, ask a follow-up, and approve or edit or override
- [ ] An override with a reason is persisted and visible in the audit tab
- [ ] Type-safe client generated from OpenAPI, with no hand-written request types
- [ ] Docker Compose brings up postgres, api, worker and web with one command

## Plan

_TBD._
