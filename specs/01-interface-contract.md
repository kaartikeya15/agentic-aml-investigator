# 01 — Model Contract

How the agents talk to a model. Any server that meets this can be used.

**Contract version:** 0.3 (`docs/decisions/003-hosted-model.md`)

## 1. Transport

- **API:** OpenAI-compatible `POST /v1/chat/completions`.
- Each *role* (`fast`, `reasoner`, `writer`, `judge`) resolves to a base URL, a model and the name
  of the environment variable with its key, in `app/agents/config/models.yaml`. Code never
  names a model. One model serves the three agent roles; the judge uses another.
- **Keys** are read from the environment (`.env` locally) and never logged.
- **Limits:** requests are spaced out to stay under `requests_per_minute`. Errors 429 and
  5xx, and timeouts, are retried with exponential backoff.

## 2. Request metadata

Sent as headers and written to the audit log. Servers ignore them.

| Header | Values |
|---|---|
| `X-Priority` | `interactive` \| `batch` |
| `X-Agent-Node` | node name from spec 11, e.g. `txn_analyst` |
| `X-Case-Id` | case id |
| `X-Run-Mode` | `eval` \| `live` |
| `traceparent` | W3C trace context, one trace per case |

## 3. Prompt layout

What every node shares comes first, so a server that caches prefixes can reuse it:

```
[system]  shared AML policy and typology reference     identical for every node and case
[user]    case bundle (canonical JSON, sorted keys)    identical for every node of one case
          node role prompt, output format, and tool    node-specific
          output for this node
```

- The case bundle and the node's part are one user message, because some chat templates
  reject two in a row.
- No dynamic content before the node's part: no timestamps, ids or random ordering.
- Prompt files are versioned (`<name>.v<N>.md` in `app/agents/src/aml_agents/prompts/`),
  and their versions are logged with every call.
- A unit test asserts that the shared parts are byte-identical.

## 4. Structured output and tools

- Every call sends `response_format: {type: "json_schema", json_schema: ...}`, built from
  the Pydantic models in `schemas.py`.
- **The server should enforce the schema's `pattern`.** It stops the model from writing
  digits outside placeholders. If a server ignores it, the citation check still rejects
  those claims, at the cost of more retries.
- Every response is validated and retried at most once, with the problems spelled out.
- **No native tool calling.** Nodes run their tools in Python before the call. `ask` gets
  a JSON lookup request, which Python validates and runs.

## 5. Sampling

`temperature=0` with `seed` set, thinking off, and `max_tokens` set per node (spec 11).
