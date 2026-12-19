# 001 — A small system on purpose

## Context

The first design had five analyst agents, an LLM critic that reviewed every report, an LLM
that wrote close memos, six monitoring rules and four screens. Every extra model call is
another place for a mistake, another thing to evaluate, and more latency. A review of
that design also found gaps that would have made the results hard to trust.

## Decision

Keep only what a measured result needs, and close the gaps.

| Area | First design | Chosen |
|---|---|---|
| Analysts | 5 (transactions, KYC, network, sanctions, news) | 3: `txn_analyst` (includes KYC), `network_analyst`, `screening` (sanctions and news) |
| Report review | Code check plus an LLM critic, with a rewrite loop | Code-only `citation_check`, with a rewrite loop |
| Close memo | Written by an LLM | A template filled from the decision's cited reasons |
| Rules | 6 | 4 (structuring, rapid movement, fan-in/out, profile mismatch) |
| Sanctions data | OFAC plus OpenSanctions | OFAC only |
| UI | 4 screens and a force-directed graph | An alert queue and a case view; the network is a table |
| Model access | A gateway or router | None: each role has a base URL and a model in `models.yaml` |

**Gaps closed:**

1. **LLMs could write numbers.** Claims now use evidence placeholders that code fills in
   and checks (spec 11, constitution §3).
2. **Auto-close relied on the model's own confidence.** It now needs a deterministic risk
   score (spec 11, constitution §4).
3. **The eval set was too small.** About 50 positives can't detect a small drop in recall.
   Now 500 alerts with at least 150 positives, confidence intervals and a paired gate
   (spec 13).
4. **No non-LLM baselines.** Added always-escalate, a rule score, a gradient-boosted model
   and the risk score alone, compared at equal recall (spec 13).
5. **Synthetic layers had no defined link to the labels.** Added per-signal probabilities,
   red herrings both ways, and a leakage check (spec 10).
6. **Rule windows might not fit the data.** They became settings, chosen by a data spike
   (decision 002).
7. **The prompt layout blocked prefix caching.** Shared policy now comes first, then the
   case, then the node's part (contract §3).
8. **"Reproducible" was undefined.** It now means replay from recorded outputs
   (constitution §5).

## Consequences

- Fewer model calls per case: 3–4 for a close, 4–5 for an escalation.
- Every remaining component can be tested on its own, and the code parts with no model.
- The investigator's follow-up questions (`ask`) were kept, because they are part of
  reviewing a case.
