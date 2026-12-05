# 001 — Simplify scope and fix spec gaps

**Date:** 2026-12-05
**Status:** accepted

## Context

A review of the first draft of the specs found design gaps and a scope too large for
four weeks of solo work.

## Gaps fixed

1. **Prompt layout blocked cross-node prefix caching.** Node-specific prompts came before
   the case bundle, so the parallel analysts could never share it. New layout: shared
   policy → case bundle → node prompt (contract §3).
2. **Rule windows may not fit the data.** AMLworld HI-Small may cover only about 10 days,
   too short for 30–90-day windows. Windows are now settings, and a week-0 data spike
   sets them (spec 10).
3. **Synthetic layers had no defined link to the labels.** Added per-signal
   probabilities, red herrings both ways, and a leakage check (spec 10).
4. **Eval set too small for its gates.** ~50 positives can't detect a 0.01 recall drop.
   Now ≥150 positives, confidence intervals, and a paired gate (spec 13).
5. **No non-LLM baselines.** Added always-escalate, rule score, gradient-boosted model
   and risk score only, compared at equal recall (spec 13).
6. **LLMs could write numbers.** Claims now use evidence placeholders that code renders
   and checks (spec 11, constitution §3).
7. **Auto-close relied on LLM-reported confidence.** Now uses a deterministic risk
   score (spec 11, constitution §4).
8. **"Reproducible" was undefined.** Now means replay from recorded outputs
   (constitution §5).
9. **Open questions in contract 01** resolved: JSON output with Python tool dispatch;
   no gateway.

## Simplifications

| Area | Before | After |
|---|---|---|
| Analysts | 5 (txn, kyc, network, sanctions, media) | 3: `txn_analyst` (includes KYC), `network_analyst`, `screening` (sanctions and media) |
| Critic | code check plus LLM review, rewrite loop | code-only `citation_check` |
| Close memo | LLM node | template |
| Rules | 6 | 4 (dropped velocity vs. 90-day baseline and high-risk geography) |
| Sanctions data | OFAC plus OpenSanctions | OFAC only |
| Splits | dev, eval, 5,000-alert bench | dev, eval, pool |
| UI | 4 screens, force-directed graph | queue and case view (audit as a tab), network as a table |
| GPU environments | bench-1 and 2-GPU bench-2 | one GPU |
| Gateway | LiteLLM or custom router | none; vLLM priority scheduling and per-role base URLs |
| Experiments | E0–E12 | E0–E5 (layout audit, prefix caching, priority, structured output, quantization, right-sized models) |
| Workloads | W1–W4 | W1 replay and W4 mixed |
| Observability | 3 dashboards, joined engine spans, DCGM | 2 dashboards; joined engine spans are a stretch goal |
| CI/CD | GPU bench workflow, multi-arch images, Trivy, SBOM, release, CodeQL | local `make bench` with teardown, single-arch images, `reaper.yml`; the rest is stretch |

Kept on purpose: the investigator follow-up (`ask`), because it's part of the review
experience.

## Consequences

Week 1 becomes achievable and the GPU work fits in week 3. Experiments were renumbered:
old E1→E1, E4→E2, E7→E3, E8→E4, E9→E5.
