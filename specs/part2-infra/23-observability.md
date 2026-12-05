# 23 — Observability

**Status:** draft

## Why

Two audiences. **Engineers** need to see where time goes inside a case: which node, and
whether it was queueing, prefill or decode. **Compliance** needs an audit trail of what
the model saw and said. Keep the stack small: Prometheus, Grafana, and Jaeger for traces.

## Traces (OpenTelemetry)

- Part 1: one span per graph run (`case_id`), a child span per node, and a child span per
  LLM call with its token counts and latency. W3C `traceparent` is sent in the request
  headers (contract §2).
- Backend: Jaeger (local Docker).
- **Stretch:** join vLLM's own OTLP request spans to the same trace, to see "decision
  node: 4.2 s = 2.9 s queued + 0.4 s prefill + 0.9 s decode".

## Metrics (Prometheus)

| Source | Metrics |
|---|---|
| Engine (vLLM `/metrics`) | TTFT and TPOT histograms, running/waiting requests, KV-cache usage %, prefix-cache hit rate |
| App (FastAPI `/metrics`) | Cases by status, node latency histograms, schema retries, citation-check retries, auto-close rate, human override rate, `ask` count |

## Dashboards (Grafana, provisioned as code in `infra/observability/`)

1. **Serving:** TTFT/TPOT p50/p95/p99 by priority, KV-cache %, cache hit rate, queue depth, goodput
2. **Agents and business:** latency per node, tokens per role, schema and citation retries,
   alerts processed per hour, auto-close %, escalation %, override %, $ per 1,000 alerts

## Audit (distinct from telemetry)

The audit log lives in Postgres (spec 12). It is not sampled and not subject to retention
limits. It stores the exact prompt versions and hashes, model id and revision, tool calls,
outputs and human actions. Traces may be sampled. The audit log may not.

## Acceptance criteria

- [ ] `make obs-up` runs Prometheus, Grafana and Jaeger locally, with both dashboards loading
- [ ] One case trace shows the graph run, node and LLM-call spans
- [ ] Dashboards work unchanged against the bench environment

## Plan

_TBD._
