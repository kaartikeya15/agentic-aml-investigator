# 01 — Interface Contract (Part 1 ↔ Part 2)

This is the only coupling between the agent system and the infrastructure. Both sides
build against this document. A breaking change needs a decision record and a version bump.

**Contract version:** 0.2 (approved 2026-12-06)

## 1. Transport

- **API:** OpenAI-compatible `POST /v1/chat/completions`, streaming and non-streaming.
- **Discovery:** `GET /v1/models`.
- **No gateway.** Part 1 calls engines directly. Each *role* resolves to a base URL and a
  model through config. Part 1 never hard-codes a model name.

```yaml
# app/agents/config/models.yaml  (example; values are owned by Part 2)
roles:
  fast:      { base_url: http://localhost:8080/v1, model: fast }      # screening
  reasoner:  { base_url: http://localhost:8080/v1, model: reasoner }  # analysts, decision, ask
  writer:    { base_url: http://localhost:8080/v1, model: writer }    # SAR narrative
priority:
  enabled: false        # true only when the engine runs with priority scheduling
  interactive: 0        # lower value is served first (vLLM convention)
  batch: 10
```

Part 2 can map several roles to one model, or point roles at different engine processes
or quantizations. Part 1 doesn't change.

## 2. Request metadata

**Headers (every call).** Engines ignore them; Part 1 logs them and uses them in traces.

| Header | Values | Used by |
|---|---|---|
| `X-Priority` | `interactive` \| `batch` | Trace and log filtering |
| `X-Agent-Node` | node name from spec 11, e.g. `txn_analyst` | Per-node metrics |
| `X-Case-Id` | alert or case id | Trace grouping |
| `X-Run-Mode` | `eval` \| `bench` \| `live` | Filtering dashboards |
| `traceparent` | W3C trace context | Joining app spans to inference spans (spec 23) |

**Priority (body).** When `priority.enabled` is true, Part 1 adds the request body field
`priority` with the configured integer for the call's class. This is how engine priority
scheduling works in vLLM (experiment E2). When it is false, the field is omitted, because
some engines reject it.

## 3. Prompt layout rule (needed for prefix caching)

Prefix caching only reuses identical **leading** tokens. To let the analysts of one case
share the cached case bundle, every node's messages follow this order:

```
[system]  shared AML policy and typology reference     ┐ SHARED PREFIX: identical for
          (one file, the same for every node)          │ every node and every case
──────────── boundary 1 ────────────                   ┘
[user]    case bundle (canonical JSON, sorted keys)    ┐ CASE PREFIX: identical for
──────────── boundary 2 ────────────                   ┘ every node of one case
          node role prompt, output format, and tool     ← node-specific
          output for this node
```

- The case bundle and the node's part are one user message, because some chat templates
  reject two in a row. The shared tokens are the same either way.
- No dynamic content before a boundary: no timestamps, ids or random ordering.
- The case bundle contains what every node needs (alert, account summary). Node-specific
  tool output goes after boundary 2.
- Prompt files are versioned: `shared.v<N>.md` and `<node>.v<N>.md`
  in `app/agents/src/aml_agents/prompts/`. Prompt versions are logged with every call.
- A unit test asserts the shared prefix is byte-identical across nodes and the case
  prefix is byte-identical across nodes of one case.

## 4. Structured output and tools

- Nodes that return data send `response_format: {type: "json_schema", json_schema: ...}`.
- Schemas are Pydantic models in `app/agents/src/aml_agents/schemas.py`.
- Part 1 **must** validate every response, retry at most once on failure, and log
  `schema_valid` and `retries`. This lets Part 2 measure the effect of structured-output
  backends (E3).
- **No native tool calling.** Nodes run their deterministic tools in Python before the LLM
  call. `/ask` (spec 12) asks the LLM for a JSON tool request, which Python validates and
  runs. This works on every engine.

## 5. Sampling defaults

- Analysts, decision, ask: `temperature=0`, `seed` set.
- SAR writer: `temperature≤0.3`.
- `max_tokens` set per node (spec 11). It's never unbounded.

## 6. What Part 1 emits for Part 2

- **Request traces:** in `bench` mode, every LLM request (messages, params, headers,
  timestamps, prompt/completion tokens) is written to `data/traces/*.jsonl`. Part 2
  replays these files (spec 21, W1) to load-test without running the agents.
- **Per-case summary:** case id, end-to-end latency, per-node latencies, tokens per role,
  decision, and eval labels.

## 7. What Part 2 guarantees to Part 1

- OpenAI-compatible behavior including `json_schema` response format and streaming.
- Role names in `models.yaml` resolve to a live model.
- SLOs (targets set in spec 21): interactive TTFT p95, batch throughput.

## Resolved questions

- **Tool calling:** JSON-schema output with Python dispatch (§4). Decided in
  `docs/decisions/001-simplify-scope.md`.
- **Gateway:** none. Part 1 calls engines directly in every environment (§1).
