# 22 — Optimization Experiments

**Status:** draft. This file becomes the lab notebook. Each experiment is a config diff
against baseline, measured with spec 21 and quality-gated with spec 13.

## Template

```
### E<n> — <name>
Hypothesis:      <what should change and why, in terms of mechanism>
Config diff:     configs/e<n>-*.yaml
Primary metric:  <one metric>
Quality gate:    spec 13 default gate, or a tighter one stated here
Result:          <table: baseline vs variant, median of 3>
Verdict:         adopt | reject | conditional (<when>)
Notes:           <surprises, what I'd explain in an interview>
```

## Baseline

_Numbers go here after spec 20 is done._

## Planned experiments (in order)

| # | Experiment | Hypothesis (short) | Primary metric |
|---|---|---|---|
| E0 | Prompt layout audit | Contract §3 prefixes really are byte-stable. Measure from traces how many prompt tokens are shared: across all cases (shared prefix) and across the nodes of one case (case prefix) | % of prompt tokens that are shareable |
| E1 | Automatic prefix caching ON | The shared prefix plus the case bundle reused by the parallel analysts lead to a large TTFT drop | TTFT p95 (W4 interactive), cached-token % |
| E2 | Priority scheduling | With the batch backlog running, vLLM priority scheduling (contract §2) lets interactive requests through first | Interactive goodput under W4 |
| E3 | Structured-output backend | xgrammar vs. another backend vs. unconstrained with a retry: compare validity, overhead and TPOT | First-try schema validity, TPOT |
| E4 | Quantization | FP8 and INT4 (AWQ/GPTQ) vs BF16: throughput and $ per 1,000 alerts against the quality gate | $ per 1,000 alerts at equal quality |
| E5 | Right-sized models per role | Small model for `fast` nodes, bigger for `reasoner`, two engine processes on one GPU, against one model for everything | $ per 1,000 alerts, recall |

Out of scope for now (see `docs/decisions/001-simplify-scope.md`): cache-aware routing
over replicas, chunked-prefill tuning, speculative decoding, KV-cache capacity tuning,
separate prefill/decode GPUs, vLLM vs SGLang.

## Final deliverable

An ablation table that stacks the adopted optimizations one after another
(baseline → +E1 → +E2 → …) on W4, with goodput, $ per 1,000 alerts and quality columns.
This table goes in the top-level README and the write-up.
