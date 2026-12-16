# 004 — A stronger risk score, shown to the model

**Date:** 2026-12-16
**Status:** accepted

## Context

On the 50 `dev` alerts the model caught 11 of 15 real cases and closed 24 of 35 false
positives. Its mistakes had two causes:

- **It did not know what matters here.** Laundering in this data is mostly ACH. The model
  escalated cash and cheque patterns that are almost always harmless.
- **The tools missed the schemes.** These often show one step away: the customer looks
  ordinary, but the account paying it also pays many others. The network tools mixed all
  payment types and did not look at how busy the neighbours were.

## Decision

1. **New tool `ach_network`:** the customer's ACH payments, amounts passed on, chains
   before and after, and how many accounts the senders and recipients deal with.
2. **Risk score v3:** 150 small decision trees instead of a formula, fitted on `pool` and
   stored as JSON. Every score splits exactly into what raised and what lowered it.
3. **The model sees the score** as evidence (`similar_alerts`), with those reasons. Before,
   it was hidden to keep the model's view independent.

## Results

Cross-validated on the 15,053 `pool` alerts:

| | AUC | Alerts closable at 0.95 recall |
|---|---|---|
| v2, a formula | 0.843 | 0.31 |
| v3 | 0.921 | 0.54 |

On `dev`, which it was not fitted on, the score alone catches 12 of 15 and closes 30 of 35.

**Does the model decide better than the score?** Checked on 180 `pool` alerts, 60 real,
with scores from models that had not seen those accounts:

| | Real cases caught | False positives closed |
|---|---|---|
| Model (Nemotron 120B) | 50 of 60 | 108 of 120 |
| Score, as many escalated | 47 of 60 | 105 of 120 |
| Score, cautious cutoff | 57 of 60 | 64 of 120 |

About level: the difference is within chance, and the model saw a score fitted on these
same alerts, which flatters it. Letting the model add escalations to the cautious cutoff
caught no more real cases.

## Consequences

- The score is the safeguard for closing. The model's `close` alone is not safe: it closed
  10 real cases, most of them with middling scores.
- The model's value is in the findings, the report and the answers, not in the decision.
