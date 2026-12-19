# 13 — Evals

## Why

The LLM pipeline is only worth it if it beats simple baselines, and a change to a prompt
or model is only worth keeping if it helps. Both need numbers.

## Metrics (on the frozen `eval` split)

`eval` has 500 alerts, 170 of them real laundering (spec 10). Nothing was tuned on it.
Positives are oversampled, so precision and workload reduction are reweighted to the real
positive rate.

| Metric | Definition | Target |
|---|---|---|
| **Escalation recall** | Share of true-positive *alerts* that are escalated (the rules' own coverage of laundering is reported separately, spec 10) | ≥ 0.95: missing laundering is the expensive error |
| Escalation precision | Share of escalations that are true positives (reweighted) | Report it; maximize it subject to recall |
| **Analyst workload reduction** | Share of alerts closed without a person while recall holds (reweighted) | Headline metric |
| **Citation validity** | Share of reports whose every sentence passes `citation_check` | 1.00 after retries |
| Schema validity | Share of model answers valid the first time | Report it |
| **Report accuracy** | Share of AI-written sentences that the cited evidence supports, checked one by one by a second model | Report it, with the judge calibrated on 30 hand-graded reports |
| Report quality | The judge's marks for clarity, neutrality and usefulness, 1–5 | ≥ 4.0 mean |
| Calls and tokens per alert | From the call records | Report it |

**Uncertainty:** every rate has a 95% interval (Wilson for proportions, bootstrap for
means). With 170 positives, recall is known to about ±0.03, so targets are read against
the interval.

**Cutoff:** the risk-score cutoff for closing (0.0171) was chosen on `pool` to keep 95% of
real cases, before `eval` was run, and was not moved afterwards.

**What is compared:** the *system* (a case leaves the queue only if it closes
automatically), the model's own recommendation alone, and the risk score alone at the same
cutoff, all on the same alerts and the same run.

**Why check sentences:** the citation check proves that a number is real, not that the
sentence is right about it. Mistakes seen during development: fan-in called fan-out,
senders taken for recipients, different amounts called the same. In a trial with 5 planted
mistakes among 9 sentences, 3 of the 7 candidate judges answered in time, and all 3 found
every one.

## Baselines (same split, cutoffs chosen on `pool` for 0.95 recall)

| Baseline | What it is |
|---|---|
| Always escalate | Recall 1.0, workload reduction 0: the floor |
| Rule score | Number and severity of rules fired |
| Gradient-boosted model | Trained on `pool` with the aggregator's features, no LLM |
| Risk score v2 | The earlier risk score, a formula (decision 004 replaced it) |

The baselines use the true news flags, as if screening were perfect, so they are slightly
generous.

## Results

**Decisions**, on all 500 alerts (95% intervals):

| | Caught | Recall | Workload reduction | Precision |
|---|---|---|---|---|
| **System** (score + model + checks) | 165 of 170 | **0.971** (0.933–0.987) | **0.512** (0.462–0.559) | 0.161 (0.132–0.192) |
| Model alone | 134 of 170 | 0.788 (0.721–0.843) | 0.800 (0.764–0.836) | 0.319 (0.256–0.397) |
| Risk score v3 alone | 164 of 170 | 0.965 (0.925–0.984) | 0.562 (0.512–0.608) | 0.178 (0.146–0.213) |
| *Baseline:* gradient-boosted model | | 0.971 (0.933–0.987) | 0.289 (0.239–0.333) | 0.111 (0.092–0.131) |
| *Baseline:* risk score v2 | | 0.935 (0.888–0.963) | 0.328 (0.284–0.377) | 0.113 (0.093–0.134) |
| *Baseline:* rule score | | 0.988 (0.958–0.997) | 0.053 (0.031–0.077) | 0.085 (0.071–0.101) |
| *Baseline:* always escalate | | 1.000 (0.978–1.000) | 0 | 0.081 (0.068–0.096) |

- **The recall target holds:** 0.971, with half of all alerts closed without a person.
- **The model alone is not safe:** it would have closed 36 real cases. Code limits closing,
  and the system misses 5.
- **The model adds little to *which* alerts close.** The v3 score alone is within the
  intervals on both recall and workload. The model's value is in the findings, the cited
  report and the answers to questions (decision 005).
- 54 of 500 cases were escalated by the policy rule (a confirmed sanctions or news match).

**Reports and reliability:**

| | Result |
|---|---|
| Reports passing the citation check | 183 of 183 (4 needed faulty sentences removed) |
| Model answers valid the first time | 0.817 |
| Cases with no recommendation | 0 |
| Screening mistakes | Sanctions 0; news 1 |
| Model calls and input tokens per alert | 4.5 calls, about 13,500 tokens |

**The judge** (GLM 5.3 Flash) checked every AI-written sentence of 484 of the 500 reports:

| | Reports | Sentences supported | Reports with no wrong sentence | Clarity / neutrality / usefulness |
|---|---|---|---|---|
| **All** | 484 | **0.916** (0.902–0.929) of 1,649 | 0.738 (0.697–0.775) | 4.41 / 4.89 / 3.73 |
| Escalation reports | 169 | 0.863 (0.825–0.893) of 400 | 0.704 (0.631–0.768) | 4.17 / 4.80 / 3.06 |
| Close memos | 315 | 0.934 (0.918–0.946) of 1,249 | 0.756 (0.705–0.800) | 4.54 / 4.93 / 4.08 |

- Escalation reports are the weak spot: about one sentence in seven is not supported by its
  evidence, and their usefulness scores 3.1 of 5, under the 4.0 target.
- 33 reports first got an empty answer from the judge; one retry recovered 17. The 16 left
  are mostly long escalation reports.

**Not reported:** typology accuracy. The model names behaviours (`pass-through`,
`structuring`, `profile-mismatch`) that don't map one-to-one to AMLworld's patterns, and a
third of true positives have no pattern at all.

## Quality gate for changing a prompt or model

Comparisons are **paired**: the variant and the reference run on the same alerts.

- True positives escalated by the reference but missed by the variant: **≤ 3**
- Citation validity: **1.00**
- First-try schema validity: drop **≤ 0.02**
- Report judge mean: drop **≤ 0.2**

## Harness

Code: `app/agents/src/aml_agents/evals/`.

| Command | Module | Does |
|---|---|---|
| `make baselines` | `baselines.py` | The baseline rows, once per data version |
| `make eval NAME=...` | `run.py` | Runs `eval` through the agents and reports the system, the model alone and the score alone. Resumable: each alert is saved when it finishes, provider refusals are waited out and retried, and a run refuses to continue with a different model, prompt or code |
| `make judge NAME=...` | `judge.py` | Checks every AI-written sentence of a run and marks each report. Resumable the same way |
| `make grade NAME=...` | `grade.py`, `grade.html` | An offline page for grading 30 reports by hand, without the judge's marks; `--grades FILE` then measures how far the judge agrees |
| – | `metrics.py`, `gate.py` | Intervals and reweighting; the paired gate above |

## Acceptance criteria

- [x] One command produces the full metrics, with intervals
- [x] Baseline rows computed and shown next to the pipeline
- [x] Every AI-written sentence checked by a judge from a different model
- [ ] On 30 hand-graded reports, the judge finds most of the wrong sentences I find, and its
      marks rank reports as mine do (Spearman ≥ 0.7)
