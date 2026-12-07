# Part 1 — Agent System: Architecture and Scope

**Status:** reviewed (2026-12-06)

An overview of Part 1 in one place: what it does, how it uses LangGraph, what each node
does, how retries are capped, and what we are optimizing. The detailed requirements live
in specs 10–13; if this file and a spec disagree, the spec wins and this file is fixed.

## 1. Scope

**Part 1 takes an alert and produces a recommendation a human can verify in about two
minutes.**

| In scope | Out of scope |
|---|---|
| Mock transaction monitoring: 4 rules over AMLworld HI-Small (spec 10) | Real bank data, real monitoring systems |
| Synthetic KYC, OFAC near-matches, synthetic adverse media (spec 10) | Real people or companies, OpenSanctions |
| LangGraph investigation graph: 3 analysts, decision, SAR or close memo (spec 11) | More analysts, LLM critic, free-form agent loops |
| Citation check in code; every claim tied to evidence (spec 11) | Trusting any number the LLM writes |
| Human review: approve, edit, override; follow-up questions (`ask`) (specs 11, 12) | Filing to regulators |
| FastAPI service, Postgres queue, Next.js case view (spec 12) | Redis, Kafka, auth beyond a single local user |
| Eval harness with baselines and quality gate (spec 13) | Fine-tuning models |
| Request traces for Part 2 (contract §6) | Serving and inference tuning (that's Part 2) |

**Definition of done for Part 1:** an investigator opens a case in the UI, watches it run,
clicks any claim to see its evidence, asks a follow-up, and approves or overrides; and
`make eval` reports recall, workload reduction and citation validity against the
baselines on the frozen `eval` split.

## 2. Components

```
                 ┌──────────────┐  generated TS client (OpenAPI)
                 │ web (Next.js)│◀────────────────────────────┐
                 └──────┬───────┘                             │
                 HTTP + SSE                                   │
                 ┌──────▼───────┐       enqueue       ┌───────┴──────┐
                 │ api (FastAPI)│────────────────────▶│   Postgres   │
                 └──────────────┘  LISTEN/NOTIFY ◀────│  alerts, txns│
                                                      │  queue,      │
                 ┌──────────────┐  SKIP LOCKED  ┌────▶│  evidence,   │
                 │ worker       │───────────────┘     │  audit,      │
                 │ (LangGraph)  │  checkpoints ──────▶│  checkpoints │
                 └──────┬───────┘                     └──────────────┘
                        │ OpenAI-compatible HTTP (contract 01)
                 ┌──────▼───────┐
                 │ model server │  llama.cpp on the Mac, vLLM on the GPU (Part 2)
                 └──────────────┘
```

- **One execution path.** Every graph run, batch or interactive, runs in the worker.
  The api only enqueues; interactive jobs are dequeued first. Node progress is written
  to a `case_events` table and pushed to the UI through Postgres `LISTEN/NOTIFY` and SSE.
- **The worker** runs several cases concurrently with asyncio (setting
  `WORKER_CONCURRENCY`, default 4). With 3 parallel analysts that means up to 12 LLM
  requests in flight, which is the traffic Part 2 tunes for.
- **LLM client:** the `openai` Python SDK, called directly, not LangChain chat models.
  That gives direct control over headers, `response_format`, `seed` and the `priority`
  body field (contract §2), with one less layer. LangGraph doesn't require LangChain
  models.

## 3. How we use LangGraph

| LangGraph feature | What we use it for |
|---|---|
| `StateGraph(CaseState)` | One graph per investigation; `CaseState` is a TypedDict (spec 11) |
| Static parallel edges | `intake` → the 3 analysts run in the same step; `aggregator` waits for all 3. (The analysts are fixed, so the dynamic `Send` API isn't needed.) |
| Reducers | `evidence` and `findings` use list concatenation; `timings`, `token_usage` and `node_errors` use a dict merge. Without reducers, the parallel analysts writing the same key would raise an error |
| Conditional edges | After `decision` (close or escalate), after `citation_check` (pass, retry, or give up), after `close_memo` (auto-close or review) |
| `RetryPolicy` per node | Transient LLM errors only (see §5) |
| `interrupt()` and `Command(resume=…)` | `human_review` pauses the graph; `POST /cases/{id}/review` resumes it |
| `AsyncPostgresSaver` checkpointer | `thread_id = case_id`. State survives restarts; the audit trail can replay any step |
| `get_stream_writer()` (custom stream) | Writer tokens and node start/finish events, sent on to `case_events` |
| `recursion_limit` | Set to 25 as a backstop; the explicit caps in §5 should always hit first |

**Rule for `human_review`:** on resume, LangGraph re-runs the interrupted node from the
start, so nothing with side effects happens before the `interrupt()` call. The audit write
happens after it.

**`ask` is a separate small graph** with its own thread (`thread_id = case_id:ask:<n>`).
It reads the case's checkpointed state but never writes to it, so a follow-up question
can't change the decision or the draft. New evidence from `ask` is stored in the
`evidence` table with ids prefixed `A`, linked to the case, and shown in the case view.

### Graph

```
START → intake ─┬─▶ txn_analyst ─────┐
                ├─▶ network_analyst ─┼─▶ aggregator → decision ─┬─ close ───▶ close_memo ─┬─ auto-close ─▶ finalize → END
                └─▶ screening ───────┘                          │                         └─ otherwise ──▶ human_review ─▶ finalize
                                                                └─ escalate ─▶ sar_writer ─▶ citation_check ─┬─ pass ───────────▶ human_review
                                                                                   ▲                         ├─ fail, retries<2 ─▶ sar_writer
                                                                                   └─────────────────────────┘ fail, retries=2 ─▶ human_review (flagged)
```

## 4. What each node does

LLM nodes share one helper, `call_llm(node, schema, messages, validate)`. It builds the
prompt in contract §3 layout, sends the request with the metadata headers, validates the
output, does the one repair retry (§5), and records tokens, latency, prompt version and
trace.

| Node | Kind | Model role | Does | Output |
|---|---|---|---|---|
| `intake` | LLM | fast | Normalizes the alert, proposes 1–3 typology hypotheses, sets priority | `IntakeResult` |
| `txn_analyst` | tools → LLM | reasoner | Runs transaction and KYC tools, then interprets the numbers: what is unusual for this customer, and why | `Finding[]` + `Evidence[]` |
| `network_analyst` | tools → LLM | reasoner | Builds the k-hop counterparty graph, finds cycles and shared counterparties, interprets the structure (fan-in, layering, cycles) | `Finding[]` + `Evidence[]` |
| `screening` | tools → LLM | fast | Fuzzy-matches the customer against OFAC and searches the news index, then judges whether each hit is really the same entity (DOB, country, context) | `ScreeningResult` + `Evidence[]` |
| `aggregator` | code | – | Merges and dedupes evidence, computes the versioned `risk_score`, builds the decision bundle | `risk_score` |
| `decision` | LLM | reasoner | Weighs the findings: close or escalate, typology, cited rationale | `Decision` |
| `sar_writer` | LLM | writer | Drafts the SAR: who, what, when, where, why, how, with every sentence a cited claim. On a retry it gets the citation issues | `SarDraft` |
| `citation_check` | code | – | The three failure rules from spec 11, then renders placeholders into final text | `CitationReport` |
| `close_memo` | code | – | Fills the close template from the decision's rationale | `CloseMemo` |
| `human_review` | interrupt | – | Waits for approve, edit or override (reason required for override) | `human_action` |
| `finalize` | code | – | Sets the case status, writes the audit record, flags 10% of auto-closes for QA | – |
| `ask` (own graph) | tools → LLM, looped | reasoner | Answers a follow-up question; may request up to 3 allow-listed tool runs | `Claim[]` |

### Tools (deterministic Python, all unit-tested)

Every tool returns `Evidence` with an `evidence_id`, a reference to its source rows, and a
`value` dict that claims can use as placeholders.

| Used by | Tool | Returns (examples of `value` fields) |
|---|---|---|
| txn | `window_aggregates(account, start, end)` | `inbound_usd`, `outbound_usd`, `inbound_count`, `first_date`, `last_date` |
| txn | `cash_structuring(account, window)` | `near_threshold_count`, `deposits[]` |
| txn | `pass_through(account, window)` | `ach_outbound_to_inbound_share`, `median_hold_hours` |
| txn | `round_amounts(alert)` | `round_count`, `round_share` |
| txn | `kyc_profile(customer)` | `type`, `occupation`, `declared_monthly_usd`, `risk_rating`, `onboarded` |
| txn | `expected_vs_actual(customer, window)` | `expected_usd`, `actual_usd`, `actual_to_expected_ratio` |
| network | `counterparty_graph(alert)` | `direct_counterparty_count`, `top_counterparties[]` |
| network | `follow_money(alert)` | `cycle_count`, `cycles[]`, `longest_chain` |
| network | `find_common_endpoints(alert)` | accounts linked through ≥2 intermediaries: `shared_destinations[]`, `shared_origins[]` |
| screening | `sanctions_match(name, dob, country)` | `candidates[]` with `name_score`, `dob_match`, `country_match` |
| screening | `media_search(name, k=5)` | `items[]` with `headline`, `text`, `name_score` |

## 5. Retries: every loop has a cap

Summary of spec 11, Retries and failure handling (the spec is authoritative).

| Layer | What fails | Cap | After the cap |
|---|---|---|---|
| Transport | Timeout, connection error, HTTP 429/5xx | `RetryPolicy(max_attempts=3)`, exponential backoff with jitter; 60 s timeout per call | Node records an error in `node_errors` (see below) |
| Output repair | Invalid JSON or schema; for claim-producing nodes, a citation error | **1 retry**, with the validation error added to the messages (contract §4) | Same as above |
| SAR rewrite | `citation_check` fails on the SAR | **2 rewrites** (3 drafts in total) | Case goes to `human_review` flagged "citations failed", with the issues listed |
| `ask` tools | LLM keeps requesting tools | **3 tool runs** per question | Answers with what it has, or says it can't |
| Whole graph | Something unforeseen loops | `recursion_limit=25` | Run fails and the case is marked `error` |
| Whole case | Very slow run | Case budget (default 5 min batch, 60 s interactive) | Case marked `timeout` and queued for manual review |

**When a node gives up, the case degrades instead of failing:**

- **An analyst fails:** the aggregator continues without it, and the decision prompt says
  that source is missing. A case missing an analyst **cannot be auto-closed**.
- **`intake` fails:** use the alert's rule as the only typology hypothesis.
- **`decision` fails:** case goes to `human_review` as "no recommendation".
- Every retry and failure is counted (`schema_retries`, `citation_retries`,
  `node_errors`) and shows up in evals (spec 13) and dashboards (spec 23).

**LLM calls per case:**
- Typical: 5 for a close (intake, 3 analysts, decision) and 6 for an escalation (+1
  SAR draft).
- Upper bound before transport retries: 16 (8 calls, each with 1 repair retry).

## 6. What we're optimizing

Part 1 optimizes **decision quality and reviewability**. Part 2 then optimizes **speed and
cost** without breaking those (constitution §10).

| Goal | Metric | Target | Part 1 levers |
|---|---|---|---|
| Don't miss laundering (a constraint, not traded away) | Escalation recall | ≥ 0.95 | Prompts, decision rubric, conservative τ |
| Save analyst time (headline) | Workload reduction at equal recall, vs. baselines | Beat the gradient-boosted baseline | `risk_score` formula, τ, decision prompt |
| Trustworthy output | Citation validity | 1.00 | Placeholders, `citation_check`, SAR rewrite loop |
| Readable SARs | Judge score (5 Ws, factual, concise) | ≥ 4.0 / 5 | Writer prompt, template structure |
| Reliable structure | First-try schema validity per node | Report; drives E3 | Schema design, prompt examples |
| Quick human review | Time to verify a case in the UI | ~2 min (measured on myself, 10 cases) | Claim chips, evidence panel layout |
| Fast interactive cases | Decision available p95 | ≤ 20 s on the GPU (spec 21) | Fan-out, small `fast` model where it works, bounded `max_tokens` |
| Low cost per alert | Prompt and completion tokens per alert | Report; feeds $ per 1,000 alerts | Compact evidence bundles, tool output summarized by code |

**Part 1 choices that exist so Part 2 can optimize:**

- the contract §3 prompt layout, so prefix caching works across nodes and cases
- the 3-way parallel fan-out on a shared case bundle (E1)
- batch vs. interactive priority on every call (E2)
- strict JSON schemas with validity logged (E3)
- model roles in `models.yaml`, so each role can get its own model or quantization (E4, E5)
- request traces written in `bench` mode (W1 replay)

## 7. Code layout (`app/agents/`)

```
app/agents/
  pyproject.toml   uv project; package code lives in src/aml_agents/
  src/aml_agents/
  config/          models.yaml, rules.yaml (from spec 10), settings
  prompts/         shared.v1.md, intake.v1.md, txn_analyst.v1.md, …
  schemas/         Pydantic models (Evidence, Finding, Claim, Decision, SarDraft, …) + exported JSON Schema
  tools/           txn.py, network.py, screening.py   (deterministic, no LLM)
  graph/
    state.py       CaseState and reducers
    nodes/         one module per node
    build.py       graph wiring, retry policies, checkpointer
    ask.py         the ask graph
  llm/             call_llm helper, headers, tracing, trace writer (bench mode)
  citations.py     placeholder rendering and the three checks
  risk.py          versioned risk_score
  api/             FastAPI app, SSE
  worker/          queue consumer
  evals/           harness, baselines, judge (spec 13)
  tests/
```

## 8. Decisions in this document to confirm

1. **Every run goes through the worker**, including interactive runs. This is simpler
   than running graphs in the api process too. It costs one queue hop, which is small
   next to LLM latency.
2. **`openai` SDK directly, not LangChain chat models.**
3. **Static parallel edges, not `Send`.** Spec 11 updated to match.
4. **`ask` never writes to the case state.** It adds evidence alongside the case instead.
5. **A case with a failed analyst can't be auto-closed.**
6. **Human edits aren't citation-checked.** An edited SAR is stored as human-authored text
   and marked as such in the audit trail.

## 9. Open questions

- **Should `intake` be an LLM node at all?** Its typology hypotheses could come from the
  rule that fired, in code, which would save one call per case. My suggestion: start
  with code, and add the LLM only if the decision's typology accuracy suffers.
- **Should `decision` see the `risk_score`?** Seeing it may anchor the LLM to the score,
  so the two are no longer independent checks. My suggestion: hide it in v1, then measure
  both ways on `dev`.
