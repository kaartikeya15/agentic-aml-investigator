# 003 — A hosted open-weight model, behind a standard interface

## Context

The agents first ran on a small model on a laptop. It took about 60 s per alert, so one
experiment on the 50 `dev` alerts took 50 minutes, and its answers were weaker than a
larger model's. A bank, though, can't send customer data to a closed model's API: whatever
is used must be something it could host itself.

## Decision

1. **Use open-weight models through NVIDIA's free hosted API.** All data here is synthetic,
   so it may leave the machine (constitution 1 and 6).
2. **Code depends only on an OpenAI-compatible interface** (contract 01). A bank would host
   the same model and change two lines in `models.yaml`.
3. **One model serves every agent role**, until a second one is shown to help on the same
   alerts. The report judge uses a different model, so it doesn't check its own writing.

## Choosing the model

Candidates were compared on the same alerts with the same prompts and tools.

| On the 50 `dev` alerts, 15 real | Real cases caught | False positives closed | Seconds per alert* |
|---|---|---|---|
| Qwen4-35B-A3B | 11 | 24 of 35 | 8 |
| Nemotron 3.5 Super 120B | 9 | 15 of 35 | 10 |

\* Four alerts at a time. With 15 real cases, recall is only known to about ±20 points.

Qwen4 was chosen first, then lost its free endpoint after 536 calls. Gemma 4 had already
been retired; GLM 5.3 Flash and Kimi K3.1 Pro were too slow for the agents, and two Nemotron
models broke the output format.

With the richer evidence of decision 004, Nemotron 3.5 Super 120B caught 50 of 60 real
cases and closed 108 of 120 false positives on 180 `pool` alerts, with no failed steps.

**Final setup:** Nemotron 3 Ultra 550B for every role. Free models are refused at random
when the service is busy, so live cases switch to Nemotron 3.5 Super 120B, then to the 30B
Lightning model, when one refuses; the audit log names the model that answered.
Evaluations never switch, so their numbers describe one model. GLM 5.3 Flash judges the
reports (spec 13).

## Consequences

- **Data leaves the machine.** Acceptable only because it is synthetic. Real customer data
  would need a self-hosted model.
- The server still enforces the JSON schema and its `pattern`, so the model can't write
  digits outside placeholders. Checked against the live service.
- The free tier allows about 40 requests a minute. One limit of 30 is shared by every
  process through Postgres, retries included.
- A hosted model can be retired without notice. The model name is logged with every call,
  and `make dev` checks a replacement in minutes.
