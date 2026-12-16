# 11 — Agent Graph (LangGraph, Python)

**Status:** approved (2026-12-06)

## Why

L1 investigation is a fixed procedure with steps that can run in parallel: collect
evidence from several angles, weigh it, decide, document. That maps naturally to a graph
with a parallel fan-out, a decision node, a writer, a citation check, and a human gate.
The graph is kept small on purpose (constitution §7).

## Graph

```
            ┌──────────┐
 alert ───▶ │  intake  │  case facts, typologies to look for             (code)
            └────┬─────┘
     ┌───────────┼────────────────┐        (parallel edges, one step)
     ▼           ▼                ▼
 txn_analyst  network_analyst  screening
 [reasoner]   [reasoner]       [fast]
     └───────────┴────────────────┘
                 ▼
         ┌────────────────┐
         │   aggregator   │  merge evidence, dedupe, risk score         (code)
         └───────┬────────┘
                 ▼
         ┌────────────────┐
         │    decision    │  close | escalate, typology, rationale      [reasoner]
         └───────┬────────┘
       close ┌───┴──────────┐ escalate
             ▼              ▼
        close_memo      sar_writer                                     [writer]
        (template)          │
             │              ▼
             │       ┌────────────────┐  fail (max 2 retries)
             │       │ citation_check │ ──────────────▶ sar_writer
             │       └───────┬────────┘                               (code)
             └───────┬───────┘ pass
                     ▼
             ┌────────────────┐
             │  human_review  │  interrupt(): approve / edit / override
             └───────┬────────┘   (skipped on auto-close, see Modes)
                     ▼
                 finalize  → audit log, case status
```

The decision rationale is checked the same way, inside its node. Claims that still fail
after the repair are dropped, and the case is flagged so it can't be auto-closed.

**Policy rule:** a confirmed sanctions match, or confirmed adverse news about the customer,
always escalates, whatever `decision` recommends. Code applies it, and the case records
both the model's action and `decided_by: policy`.

**Who decides what:** code owns the safety-critical parts (the policy rule, and the risk
score that limits auto-close). The LLM reads news, explains the evidence and drafts the
report. A case is auto-closed only when the model says close *and* the risk score is low.

**Who sees the customer's identity:** name, date of birth, nationality, country and city
go only to `screening` and `sar_writer`. The analysts and `decision` never see them.
`decision` gets a summary of the screening verdicts instead, and doesn't see the risk
score, so the two stay independent.

## Node contracts

Each analyst node calls **deterministic tools** first, then makes one LLM call that
interprets the tool output and emits `Finding`s.

| Node | Tools (code) | LLM output schema | max_tokens |
|---|---|---|---|
| intake | alert lookup, window totals, KYC profile. Typology hypotheses come from the rule that fired | none (code) | – |
| txn_analyst | windowed aggregates, velocity, round-amount ratio, in/out ratio, cash share, KYC profile lookup, expected-vs-actual volume | `Finding[]` | 800 |
| network_analyst | 2-hop counterparty graph, following the money (loops and chains of similar payments), shared destinations and origins | `Finding[]` | 800 |
| screening | fuzzy name match against OFAC (rapidfuzz plus transliteration), DOB and country comparison; fuzzy name search of the synthetic news | `ScreeningResult {items[]}`: what each news item says (city, age, activity) and whether name and activity match. Code compares it with the customer and gives the verdict: same / different / unclear. Sanctions verdicts are code only (date of birth, nationality) | 900 |
| aggregator | merge, dedupe, compute `risk_score` from evidence features | none | – |
| decision | none | `Decision {rationale: Claim[], typology, action}` | 900 |
| sar_writer | none | `SarDraft {what, why}`, one claim each. Code writes who, when, where and how from fixed sentences (`sar.py`) | 1500 |
| citation_check | code only (below) | `CitationReport {pass, issues[]}` | – |
| close_memo | template filled from `Decision.rationale` | `CloseMemo {summary, claims: Claim[]}` | – |

## Evidence model and Claims

```python
Evidence  { evidence_id, source: "txn"|"kyc"|"graph"|"sanctions"|"media",
            ref: {table, ids[] | query}, value: dict, produced_by: node }
Finding   { finding_id, statement: str, severity: low|med|high, evidence_ids[] }
Claim     { template: str, evidence_ids[] }   # rendered to text by code
```

**The LLM never writes numbers.** A claim's `template` refers to evidence values with
placeholders, and code renders them:

```
template: "Received {{E12.inbound_count}} deposits totalling {{E12.inbound_usd}} between
           {{E12.first_date}} and {{E12.last_date}}, then moved {{E14.outbound_share}} out."
```

`citation_check` (pure code) fails a claim when:

1. it cites no evidence, or cites an `evidence_id` that doesn't exist;
2. a placeholder refers to evidence that doesn't exist, or to a field that is missing or
   empty (using a placeholder counts as citing it, listed or not);
3. the template contains a digit or a number word ("twelve", "half") outside a
   placeholder, a malformed placeholder, or a gap where a value should be ("account .").

Failures go back to `sar_writer` with the list of issues. `Finding.statement` follows the
same placeholder rule.

## Risk score and auto-close

`risk_score` (0–1) is computed by code in the aggregator: 150 small decision trees over
evidence features (volumes, counterparties, ACH payments and the accounts around them,
loops and chains, declared vs. actual volume, the rule) and `screening`'s same-entity
judgments. Every score splits exactly into one contribution per feature, so code can say
what raised and lowered it. Country, nationality, names and age are never features. The
trees are versioned JSON (`data/config/risk.v3.json`), fitted on `pool` with `make risk`,
and the version is logged with each case. The score is used for auto-close instead of a
confidence reported by the LLM, which is poorly calibrated.

**Result** (cross-validated on `pool`, assuming perfect screening judgments): AUC 0.921,
and 54% of alerts could be closed at 0.95 recall. See
`docs/decisions/004-risk-score-v3.md`. The decision sees the score and its reasons as
evidence (`similar_alerts`); the SAR doesn't, because a SAR states facts.

**Auto-close** needs a score below the 0.95-recall cutoff, a `close` from the model, no
failed step and no flag (`docs/decisions/005-automatic-closing.md`).

## Follow-up questions (`ask`)

An investigator can ask a follow-up about an open case, e.g. "show me the 3-hop path to
account X". The `ask` node (reasoner, `max_tokens` 600) works on the case's checkpointed
state:

1. The LLM returns either an answer or one lookup (`{tool, account}`) from a fixed
   list: `payments_with`, `account_activity`, `path_to`. Python checks the account and runs
   it, adding new `Evidence` to the answer. At most 3 lookups per question.
2. The answer is `Claim[]` and goes through `citation_check`.
3. The question, tool calls and answer are written to the audit log.

`ask` never changes the decision or draft. The investigator does that in review.

## Retries and failure handling

Every retry has a cap. The analysts are the only nodes that run in parallel; everything
else runs in order.

| Layer | Applies to | What fails | Cap | After the cap |
|---|---|---|---|---|
| Transport | All LLM nodes and `ask` | Timeout, connection error, HTTP 429/5xx | 11 attempts, at most 8 s apart when the provider is busy, all within the shared request limit; live cases also switch to backup models; 60 s timeout per call | Node failure (below) |
| Output repair | All LLM nodes and `ask` | Invalid JSON or schema; for `decision`, `ask` and analyst findings, also a citation error | 1 retry with the validation error added (contract §4) | Node failure (below) |
| SAR rewrite | `sar_writer` ↔ `citation_check` | `citation_check` fails. The issue names the placeholder to use | 2 rewrites (3 drafts in total) | The faulty sentences are removed and the case is flagged "faulty sentences removed". If a section has nothing left, the decision's checked claims stand in |
| Tool loop | `ask` | Keeps requesting tools | 3 tool runs per question | Answers with what it has, or says it can't |
| Graph | Whole run | Unexpected loop | `recursion_limit=25` | Case marked `error` |
| Case | Whole run | Too slow | 10 min (batch), 5 min (interactive), in `config/graph.yaml` | Case marked `timeout`, queued for manual review |

Code nodes (`aggregator`, `citation_check`, `close_memo`, `finalize`) don't retry: they
are deterministic, so a failure is a bug and the case is marked `error`.

**Node failure degrades the case instead of stopping it:**

- An analyst fails: the aggregator continues without it, and the decision prompt says
  that source is missing. The case **cannot be auto-closed**.
- An analyst's findings that still break the citation rules after the repair are dropped.
  If none are left, the analyst has failed.
- `screening` makes no LLM call when there is no news to read. An "unclear" verdict blocks
  auto-close.
- `decision` fails: the case goes to `human_review` as "no recommendation".

Retries and failures are counted (`schema_retries`, `citation_retries`, `node_errors`)
for evals (spec 13). LLM calls per case: 3–4 (close) or 4–5
(escalate), depending on whether there is anything to screen; at most 14 before
transport retries.

## State

`CaseState` (TypedDict): `alert`, `intake`, `evidence: Annotated[list, add]`,
`findings: Annotated[list, add]`, `risk_score`, `decision`, `draft`, `citation_reports`,
`retry_count`, `human_action`, `qa_flag`, `node_errors`, `timings`, `token_usage`.
Checkpointer: `PostgresSaver`. `thread_id = case_id`.

## Modes

- **batch:** worker pulls alerts from a queue and runs the graph with batch priority.
  Cases stop at `human_review`.
- **interactive:** an investigator opens a case, runs it, or asks a follow-up. Uses
  interactive priority.
- **auto-close:** if `action=close` and `risk_score < τ`, skip `human_review`. A random
  10% of these get `qa_flag=true` and appear in the QA queue (constitution §4).
  τ is chosen on the `pool` split, never on `eval`.

## Acceptance criteria

- [x] Graph runs end to end on the `dev` split against a real model
- [ ] Every output passes schema validation, and 100% of rendered claims pass `citation_check`
- [x] `citation_check` unit tests cover all three failure rules
- [x] Tests with a fake model server cover every cap in Retries: transport errors, invalid
      output, failed citations, an analyst failing (no auto-close)
- [x] Interrupt and resume works across process restarts (checkpoint in Postgres)
- [x] `ask` answers a follow-up with cited claims and writes it to the audit log
- [x] Prompt files follow the layout in contract §3; a unit test asserts byte-stable prefixes

## Plan

**Step 1, no LLM (done).**

| Module (`app/agents/src/aml_agents/`) | Does |
|---|---|
| `schemas.py` | `Evidence`, `Claim`, `Finding`, `CitationReport` |
| `citations.py` | Checks and renders claims |
| `tools/txn.py`, `tools/network.py`, `tools/screening.py` | The analysts' tools, about 10 ms per case. They connect as `aml_agent`, read-only |
| `risk.py`, `risk_fit.py` | Risk score, and fitting it |

Evidence ids are numbered per source (`T1`, `K1`, `G1`, `S1`, `M1`), so parallel analysts
can't hand out the same id.

*Following the money:* from a payment, the next one leaves the receiving account within 4
days with 80–125% of the amount, up to 8 steps forwards and backwards from the subject.
The limits were set after looking at the known cycles in AMLworld. On samples of `pool`,
it finds a loop in 37% of cycle alerts and 1% of false positives. Many of the rest are
still open when the alert fires.

**Step 2, the graph (done).**

| Module | Does |
|---|---|
| `prompts/*.v<N>.md`, `llm.py` | Prompt layout (contract §3), structured output, repair, records of every call |
| `graph/state.py`, `graph/nodes.py`, `graph/build.py` | State, nodes, wiring |
| `store.py` | `app` schema: cases, checkpoints, and an audit log the agents can add to but not change |
| `runner.py` | Start, time budget, resume after review |
| `dev_run.py` | `make dev`: the `dev` alerts against the configured model |
| `tests/fakes.py` | Fake model server and tools, so CI needs neither a model nor a database |

**What the first `dev` run changed** (Qwen3.5-9B, 50 alerts, prompts v1: 8 of 15 true
positives caught, 23 of 35 false positives closed):

- The model closed 5 cases despite confirmed adverse news → the policy rule.
- It copied numbers out of the evidence and the prompt → evidence is listed by
  placeholder, code puts thresholds into words (`relay_pattern`, `volume_pattern`), and the
  schema's `pattern` stops the server generating digits outside placeholders.
- It compared real numbers wrongly → the raw declared volume is no longer shown.
- It confused near-identical news items → it only reads them, and code compares. On
  customers outside `dev`: all 511 planted sanctions matches and 65 of 66 news items right.
- A report cited news that screening had ruled out → the writer and `citation_check` only
  see confirmed matches.

**Second run** (same 50 alerts, prompts v2): 14 of 15 true positives caught, 12 of them by
the policy rule, 27 of 35 false positives closed, 19 of 22 reports passed. These 50 were
unusually easy (spec 10), so expect lower recall on the new `dev` set. The three failed
reports led to:

- Blocked from writing an account number, the model produced spaces until it was cut off,
  or left a gap → the `pattern` allows neither, and `citation_check` rejects gaps.
- It repeated a draft that used fields without a value → a rewrite is told to leave the
  fact out, isn't shown the faulty sections, and code keeps the sections that passed.
- Tried and dropped: letting the server generate only placeholders that exist. The model
  then put a wrong value into the sentence, which passed the check.

All three now pass, but one still has a sentence that misdescribes real numbers (the known
limit below).

**Writer v3 (Dec 11):** the model writes only *what* is suspicious and *why*. Code writes
who, when, where and how from fixed sentences that use the same placeholders and check,
leaving out any whose value is missing, so every total and date is right and sits next
to the model's reading of it. Code also drops sentences repeated from *what*, and the
`pattern` stops words running together. On 6 escalations (3 old failures, 3 from the new
`dev`), all 6 reports passed. One still called a fan-in a fan-out.

**Step 3, `ask` (done).** `ask.py`. Lookups: `payments_with`, `account_activity`,
`path_to` (`tools/lookup.py`), each about an account the model names, which code checks
first. Answers are stored in the audit log and never change the case.

**Who paid whom (Dec 15):** the model swapped senders and recipients in follow-up
answers, and called fan-in "fan-out". `counterparty_graph` gave it one mixed list that
also counted payments from before the alert without saying so. Now:
- `counterparty_graph` has separate lists of senders and recipients, for the alert period
  and for before it, and says in words which way money moved.
- `window_aggregates` says in words whether the counts are fan-in or fan-out, and the
  citation check rejects a claim that says the opposite.
- `shared.v3` explains these fields. `ask.v2` tells the model to check what a question
  takes for granted, and an answer has at most two claims.

- Before a question reaches the model, code adds `who_paid_whom`: totals for and before
  the alert period, and the three biggest senders and recipients with what each did.
- An answer must cite what was looked up for it, or it is not shown. Evidence ids stay
  unique across a case's questions.

Checked on five alerts by comparing answers with the database. Cases run earlier keep
their old evidence.

**Known limit:** the citation check proves that a number is real and cited. It can't
prove that the sentence describes it correctly, such as calling a median an average.
Prompts reduce this, human review catches it, and spec 13's judge measures it.
