# 13 — Evals

**Status:** approved (Dec 18)

## Why

The LLM pipeline is only worth it if it beats simple baselines, and a change to a prompt
or model is only worth keeping if it helps. Both need numbers.

## Metrics (on the frozen `eval` split)

`eval` has 500 alerts with ≥150 true positives (spec 10). Positives are oversampled, so
precision and workload reduction are reweighted to the real positive rate.

| Metric | Definition | Target (initial guess) |
|---|---|---|
| **Escalation recall** | Share of true-positive *alerts* that are escalated (the rules' own coverage of laundering is reported separately, spec 10) | ≥ 0.95 (missing laundering is the expensive error) |
| Escalation precision | Share of escalations that are true positives (reweighted) | Report it; maximize it subject to recall |
| **Analyst workload reduction** | Share of alerts auto-closed at τ while recall holds (reweighted) | Headline metric |
| Typology accuracy | Predicted vs `true_typology`, true positives only | Report it |
| **Citation validity** | Share of claims passing `citation_check` | 1.00 after retries |
| Schema validity | First-try valid JSON rate, per node | Report per model |
| **Report accuracy** | Share of AI-written sentences that the evidence supports, checked one by one by a second model | Report it; I hand-grade 30 reports to calibrate the judge |
| Report quality | The judge's marks for clarity, neutrality and usefulness, 1–5 | ≥ 4.0 mean |
| Sanctions adjudication | Precision and recall on all 511 seeded matches (33 genuine), run through `screening` alone; `eval` has only 4 genuine ones, too few to score | Report it |
| E2E latency, tokens per alert | From the audit log | Report it |

**Uncertainty:** every rate is reported with a 95% confidence interval (Wilson interval
for proportions, bootstrap for means). With ~150 positives, recall is only known to
about ±0.03, so targets are read against the interval.

**Calibration:** plot recall against auto-close rate as τ varies, and pick τ on the
`pool` split, never on `eval`.

**What is compared:** the *system* (a case leaves the queue only if it is auto-closed), the
model alone, and the risk score alone, on the same alerts.

**Why check sentences:** the citation check proves that a number is real, not that the
sentence is right about it. Mistakes seen so far: fan-in called fan-out, senders taken for
recipients, different amounts called the same. In a trial with 5 planted mistakes among 9
sentences, 3 of the 7 candidate judges answered in time, and all 3 found every one.

## Baselines (same metrics, same split)

| Baseline | What it is |
|---|---|
| Always escalate | Recall 1.0, workload reduction 0. The floor any system must beat on workload |
| Rule score | Number and severity of rules fired, thresholded at the same recall |
| Gradient-boosted model | Trained on `pool` using the aggregator's features (no LLM), thresholded at the same recall |
| Risk score only | The aggregator's `risk_score` alone, thresholded at the same recall |

The headline result compares workload reduction **at equal recall** across these and the
full pipeline. If the LLM pipeline doesn't beat the gradient-boosted model on workload,
we say so; its value then lies in the narrative, citations and review speed.

## Quality gate for changing a prompt or model

Comparisons are **paired**: the variant and the reference run on the same alerts. Default
gate (an experiment may tighten it):

- True positives escalated by the reference but missed by the variant: **≤ 3**
- Citation validity: **1.00**
- First-try schema validity: drop **≤ 0.02**
- SAR judge mean: drop **≤ 0.2**

## Harness

- `make eval CONFIG=<serving-config>` runs the `eval` split, writes
  `results/eval/<timestamp>_<config>.json`, prints metrics with intervals, and checks the
  quality gate against the reference result.
- `make baselines` computes the baseline rows once per data version.
- The judge model is fixed and versioned. Run the judge separately from the system under test.

## Acceptance criteria

- [ ] One command produces the full metrics JSON plus a markdown summary, with intervals
- [ ] Baseline rows computed and shown next to the pipeline
- [ ] The diff view shows two configs side by side with each metric's change and the gate result
- [ ] On 30 hand-graded reports, the judge finds most of the wrong sentences I find, and its
      marks rank reports as mine do (Spearman ≥ 0.7)

## Plan

Code: `app/agents/src/aml_agents/evals/`.

| Step | Module | Status |
|---|---|---|
| Metrics with intervals, reweighting | `metrics.py` | done |
| Baselines (`make baselines`) | `baselines.py` | done |
| Quality gate | `gate.py` | done |
| `make eval NAME=...`: resumable run over `eval`, waits out provider limits, compares the model, the score and both | `run.py` | done; not run on `eval` yet |
| `make judge NAME=...`: checks every AI-written sentence and marks the report | `judge.py` | done; not run on `eval` yet |
| `make grade NAME=...`: a page for grading 30 reports by hand, then the judge's agreement with it | `grade.py`, `grade.html` | done; grading to do |

**Baseline results on `eval`** (cutoffs chosen on `pool` for 0.95 recall, 95% intervals):

| Baseline | Recall | Workload reduction | Precision |
|---|---|---|---|
| Always escalate | 1.000 (0.978–1.000) | 0 | 0.081 (0.068–0.096) |
| Rule score | 0.988 (0.958–0.997) | 0.053 (0.031–0.077) | 0.085 (0.071–0.101) |
| Risk score | 0.935 (0.888–0.963) | 0.328 (0.284–0.377) | 0.113 (0.093–0.134) |
| Gradient-boosted model | 0.971 (0.933–0.987) | 0.289 (0.239–0.333) | 0.111 (0.092–0.131) |

The baselines use the true news flags, as if screening were perfect, so they are slightly
generous. The last two are within each other's intervals.
