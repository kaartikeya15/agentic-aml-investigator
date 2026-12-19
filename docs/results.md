# Results

Measured once on 500 alerts that nothing was tuned on, 170 of them real laundering. The
closing cutoff was fixed beforehand on other alerts and not moved afterwards. Every
interval is 95%; the full tables are in [spec 13](../specs/agents/13-evals.md#results).

## Does it catch laundering, and save work?

| | Real cases caught | Alerts closed without a person | Precision |
|---|---|---|---|
| **The system** | **165 of 170 (97.1%)** | **51.2%** | 16.1% |
| The model's own recommendation | 134 of 170 (78.8%) | 80.0% | 31.9% |
| The risk score alone | 164 of 170 (96.5%) | 56.2% | 17.8% |
| Gradient-boosted model (no LLM) | 97.1% | 28.9% | 11.1% |
| The earlier risk score (a formula) | 93.5% | 32.8% | 11.3% |
| Rule score | 98.8% | 5.3% | 8.5% |
| Always escalate | 100% | 0% | 8.1% |

Workload and precision are reweighted to the real share of laundering among alerts, about
8%. So a precision of 16% is twice what escalating everything gives.

**What this shows:**

1. **The target holds.** The system catches 97.1% of real cases (93.3–98.7%) and closes
   half of all alerts without a person.
2. **The model must not decide alone.** Its own recommendation would have closed 36 real
   cases. Code lets a case close only when the risk score is also very low, and the system
   misses 5.
3. **The model barely changes *which* alerts close.** The risk score alone does as well
   within the intervals. The model earns its place through what a person reads: the
   findings, the cited report, and answers to follow-up questions.
4. **Better evidence beat better prompting.** A network tool and a stronger risk score
   (decision 004) took closable alerts from 33% to 56% at the same recall.

## Can the reports be trusted?

**By construction:** all 183 escalation reports passed the citation check. The model never
writes a number; it writes a placeholder, and code fills in the value.

**By measurement:** a second model (GLM 5.3 Flash) checked every AI-written sentence
against the evidence it cites, in 484 of the 500 reports.

| | Sentences supported by their evidence | Reports with no wrong sentence | Usefulness (1–5) |
|---|---|---|---|
| All reports | **91.6%** of 1,649 | 73.8% | 3.7 |
| Escalation reports | 86.3% of 400 | 70.4% | 3.1 |
| Close memos | 93.4% of 1,249 | 75.6% | 4.1 |

The weak spot is the escalation report, which is the one an analyst reads most closely:
about one sentence in seven misreads its evidence, for example calling a fan-in a fan-out.
The citation check can prove a number is real, not that the sentence describes it
correctly. That is what the judge measures, and it is the first thing to improve.

## What didn't work

| Tried | Result | Kept? |
|---|---|---|
| Letting the model decide on its own | Missed 36 of 170 real cases on `eval`, and 10 of 60 earlier | No: code limits closing |
| A borderline investigator: the model chose extra lookups for unclear alerts | One more real case caught for three more false alarms, on 39 alerts | No (decision 005) |
| Constraining the model to placeholders that exist | It put a wrong value into the sentence, which then passed the check | No |
| Hiding the risk score from the model, to keep it independent | It escalated cash patterns that are almost always harmless here | No: it now sees the score and its reasons |

## Cost and reliability

- 4.5 model calls and about 13,500 input tokens per alert.
- 82% of model answers were valid the first time; every case got a recommendation.
- Screening: no sanctions mistakes, one news mistake, in 500 alerts.

## Limits of these numbers

- **The data is synthetic** (IBM's AMLworld simulator plus generated customers and news).
  Real laundering is messier.
- **Recall is on alerts.** The monitoring rules see about a fifth of the laundering
  accounts; what the rules miss, nothing downstream can catch.
- **The rules and one tool were tuned with the labels in view**, before the splits existed,
  so alert precision is optimistic ([data card](data-card.md)).
- **The judge is a model too.** Its agreement with hand grades is measured with
  `make grade`.
