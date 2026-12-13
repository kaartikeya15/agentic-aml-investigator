# 12 — API (Python) and Investigator UI (TypeScript)

**Status:** approved (Dec 12). Built Dec 13: API, worker, screen and Docker Compose.

## Why

The human review step is the product. A bank will only adopt this if an investigator can
check the agent's reasoning against the evidence within a couple of minutes, then
approve, edit or override, with all of it audited.

## Service: `app/agents` (FastAPI)

| Method | Path | Purpose |
|---|---|---|
| GET | `/alerts?status=&new=&rule=&qa=&page=` | Alert queue, with each alert's latest case |
| POST | `/cases/{alert_id}/run` | Start an investigation (interactive priority) |
| POST | `/batch/runs` | Queue a list of alerts, or N alerts without a case (batch priority) |
| GET | `/cases/{id}` | Full case: evidence, rendered findings, risk score, decision, the report as sentences with their evidence, citation reports, answers |
| GET | `/cases/{id}/events` | SSE stream of each finished step, until the case stops running; resumes with `Last-Event-ID` |
| POST | `/cases/{id}/review` | `{action: approve|edit|override, reviewer, edited_text?, reason}` resumes the interrupt |
| POST | `/cases/{id}/ask` | Investigator follow-up question (interactive, spec 11 `ask`) |
| GET | `/cases/{id}/audit` | Ordered audit log |

Queue: the `app.cases` table itself. `POST …/run` adds a `queued` case; `make worker`
claims the oldest, interactive first, with `FOR UPDATE SKIP LOCKED`. No Redis. A case a
stopped worker left running resumes from its checkpoint, and the worker only takes cases
while the model server answers. Reviews and follow-up questions run in the API.

**Decided on approval:** no word-by-word streaming of the writer (its raw output is JSON
with placeholders), `/metrics` moves to spec 23, no login (a reviewer name per review; a
bank would plug in its own sign-in), and the report is stored as sentences with their
evidence ids, so every sentence can be checked.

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

- [x] From the UI an investigator can run a case, watch progress, inspect every claim's
      evidence, ask a follow-up, and approve or edit or override
- [x] An override with a reason is persisted and visible in the audit tab
- [x] Type-safe client generated from OpenAPI, with no hand-written request types
- [x] Docker Compose brings up postgres, api, worker and web with one command

## Plan

**Step 1, API (done).** `api/app.py`, `api/models.py`, `worker.py`, `ask.py`,
`tools/lookup.py`. Tests: `test_api.py` (whole flow with a fake model, needs the local
database) and `test_ask.py`.

First real run: a case streamed its steps and stopped in review. Asked who received the
money and whether that account paid anyone else, the model looked the account up by
itself and answered correctly with cited figures in 18 s.

**Step 2, UI (done).** Next.js 16 in `app/web`, talking to the API from the browser.
`make openapi` writes the API's schema to `app/web/src/api/openapi.json` and generates
`src/api/schema.ts` from it; `test_openapi.py` fails if the committed schema is stale.

- `components/AlertQueue.tsx`: filters kept in the URL, Investigate, Run batch.
- `components/CaseScreen.tsx`: alert and recommendation, live run steps (SSE), the report
  as sentence chips marked `code` or `AI`, analyst findings, history.
- `components/Evidence.tsx`: tabs; a clicked sentence highlights its evidence and opens
  its tab. Lookups made by follow-up questions join the evidence.
- `components/Actions.tsx`: approve, edit, override (a reason is required), and the ask
  box. The reviewer's name is remembered in the browser.
- `lib/format.ts`: labels and number formats, unit-tested with vitest.

Docker: `make up` builds one image for api and worker and one for web. The model stays
on the host, where it can use the Mac's GPU; containers reach it at
`host.docker.internal:8080` through `AML_LLM_URL`.

First run through the screen, in Docker: an alert went from Investigate to review in
54 s, a follow-up question was answered in 14 s, and an override with a reason showed up
in the history. The answer misread the counterparty table (it read money the customer
received from an account as money sent to it), the same kind of error as calling fan-in
"fan-out": the evidence chips make it quick to catch, and spec 13's judge should count
it.
