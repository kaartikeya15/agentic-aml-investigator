# 005 — Code limits what may close, and no borderline investigator

**Date:** 2026-12-16
**Status:** accepted

## Context

Decision 004 found that the model decides about as well as the risk score, and that its
`close` alone is not safe: it closed 10 of 60 real cases. Two questions were left: when may
a case close without a person, and can the model add something the score can't?

## Automatic closing is on

A case closes without a person only when **all** of these hold:

- its risk score is below 0.0171, the cutoff that keeps 95% of real cases on `pool`;
- the model also recommends closing;
- no step failed, nothing is flagged, and no sanctions or news match is confirmed.

So the model can keep a case open, but can't close one the score considers risky. One in
ten of these cases is marked for a quality check by a person.

## The borderline investigator: tried, not kept

For alerts between the cutoff and three times the average score, the model chose up to
three lookups about nearby accounts and reported what it found before the decision. Each
alert was decided twice, with and without it, with a risk score fitted without these
alerts.

| 39 borderline alerts | Real cases caught (of 19) | False positives closed (of 20) |
|---|---|---|
| Without the investigator | 10 | 16 |
| With it | 11 | 13 |
| Score alone, escalating as many as with it | 13 | 15 |

**The test was stopped early**, at 39 of 120 planned alerts, so this doesn't prove that the
idea can't work. It caught one more real case for three more false alarms, used up to four
more calls per alert, and the score did better at the same number of escalations. That was
not promising enough for the hours it needed on a busy free service.

## Consequences

- The decision step stays in the graph: it gives the reasons, names the typology and can
  stop a case from closing. It is measured separately from the score (`make eval`).
- The model's main work is the findings, the report and the answers. `make judge` and
  `make grade` measure the reports.
