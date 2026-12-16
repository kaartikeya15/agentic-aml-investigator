# 003 — Hosted open model, and no inference part

**Date:** 2026-12-15
**Status:** accepted

## Context

The project had two parts: the agent system, and serving its models on a rented GPU.
Part 2 cost money and time without making the agents better. Without it, the only reason
to run a small model on a laptop was gone, and that model was slow: about 60 s per alert,
so every experiment on 50 alerts took 50 minutes.

## Decision

1. **Drop Part 2** (specs 20–23, the GPU work and its CI). Git history keeps them.
2. **Use a hosted open-weight model** on NVIDIA's free API. The local model, its scripts
   and its settings are gone. Which model: see Update below.
3. **Any OpenAI-compatible server still works.** A bank would host the same model itself
   and change two lines in `models.yaml`.

Compared on the 50 `dev` alerts, 15 of them real, with the same prompts and tools:

| | Real cases caught | False positives closed | Seconds per alert* |
|---|---|---|---|
| **Qwen4-35B-A3B** | 11 | 24 of 35 | 8 |
| Nemotron 3.5 Super 120B | 9 | 15 of 35 | 10 |

\* Four alerts at a time. With 15 real cases, recall is only known to about ±20 points.

Gemma 4 31B was the first choice, but NVIDIA had retired it. GLM 5.3 Flash and Kimi K3.1
Pro were too slow or overloaded, and two Nemotron models broke the output format.

**No comparison with the old local model on these alerts.** Its last full run (14 of 15
caught) was on a retired set where 12 of the 15 were escalated by policy, not by the
model. In the new set it is 4 of 15.

## Consequences

- **Data now leaves the machine.** That is acceptable only because all of it is synthetic
  (constitution 1 and 6). Real customer data would need a self-hosted model.
- The server still enforces the JSON schema and its `pattern`, so the model can't write
  digits outside placeholders. Checked against the live service.
- The free tier allows about 40 requests a minute and is for development, not production.
  One limit of 30 is shared by every process, through Postgres, retries included.
- A hosted model can be retired without notice. The model name is logged with every call,
  and `make dev` re-checks a replacement in minutes.

## Update (Dec 16): Nemotron 3.5 Super 120B

Qwen4 was chosen first and answered 536 calls. Then it refused every request, and its page
now says it has no free endpoint. Nemotron 3.5 Super 120B has one, and serves every role.

With the new evidence (decision 004) it caught 50 of 60 real cases and closed 108 of 120
false positives on 180 `pool` alerts, with no failed steps. One model is used for every
role until a second one is shown to help on the same alerts.

**Later the same day: Nemotron 3 Ultra 550B, with backups.** These free models are refused
at random when the service is busy: the 120B model answered every call at 1 am and about
one in five at 4 pm. Live cases therefore start with Ultra and switch to 120B, then to the
30B Lightning model, when one refuses. The audit log names the model that answered.
Evaluations never switch, so their numbers describe one model.
