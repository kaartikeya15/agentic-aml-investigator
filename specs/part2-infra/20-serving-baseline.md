# 20 — Serving Baseline

**Status:** draft

## Why

Every experiment needs a fixed, reproducible baseline: a deployment that works but has
had no tuning.

## Model candidates (decide by benchmark, record a decision)

| Role | Candidates (open-weight) | Selection criterion |
|---|---|---|
| fast | Qwen3-4B / 8B, Llama-3.x-8B | Schema validity and screening accuracy on `dev` |
| reasoner | Qwen3-32B, Qwen3-30B-A3B (MoE), gpt-oss-20b | Escalation recall on `dev` |
| writer | Same as reasoner (default) or a separate 8–14B | SAR judge score |
| judge (offline) | Largest model that fits; fixed once chosen | Agreement with my hand grades |

Check licences and the latest releases when we start, and pin exact checkpoints
(HF revision hash) in `infra/models.lock.yaml`.

## Environments

| Env | Hardware | Engine | Purpose |
|---|---|---|---|
| local | M3 Pro, 36 GB | llama.cpp server (GGUF Q4/Q5) or MLX | Agent development, no performance claims |
| bench | 1× H100 80GB (or L40S 48GB) | vLLM | Baseline and all experiments |

Local model: Qwen3.5-9B (Q4_K_M, Apache 2.0), about 7 GB of RAM with the prompt cache
capped (`make llm`). It is for development only, so it isn't chosen by benchmark.

Provider: RunPod or Modal (hourly). Decide by price and availability when we start.

On the bench pod, Part 1 (Postgres, api, worker) runs next to the engine with Docker
Compose, so client-side latency doesn't include internet round trips.

## Baseline definition (frozen)

- vLLM, BF16 weights, default (FCFS) scheduler, **prefix caching OFF**, default
  structured-output backend, one engine process, all roles on one model (reasoner).
- Deployed through `infra/` scripts. One command brings up the endpoint and prints the base URL.

When an experiment uses two models on the one GPU (E5), it runs two vLLM processes with
`gpu_memory_utilization` split between them.

## Deployment layout (`infra/`)

```
infra/
  docker/          compose for local dev and for the bench pod
  deploy/          provider script (runpod/ or modal/), parameterized by config
  configs/         serving configs (baseline.yaml, e1-prefix-cache.yaml, …)
  bench/           spec 21
  observability/   spec 23
  models.lock.yaml
  COSTS.md
```

Every serving config is a YAML file. Each experiment is a diff against `baseline.yaml`.

## Budget guardrails

- Cap: **$200 for December**. Log each run in `infra/COSTS.md` (date, GPU, hours, $).
- The bench script tears the pod down when it exits, on success, failure or Ctrl-C, and
  has a hard time limit (default 60 minutes).
- A scheduled `reaper.yml` deletes any pod tagged `aml-investigator` older than 2 hours.
- All development happens locally. The GPU only runs prepared benchmark scripts.

## Acceptance criteria

- [ ] `make up CONFIG=baseline ENV=bench` gives a working endpoint in under 15 minutes
- [ ] Part 1 runs the `eval` split against it unchanged (only `models.yaml` changes)
- [ ] Teardown verified on success, on failure and on Ctrl-C
- [ ] Baseline numbers recorded in `22-optimization-experiments.md` §Baseline

## Plan

_TBD._
