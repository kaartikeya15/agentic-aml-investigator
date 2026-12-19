# 002 — Data spike on HI-Small: trim the tail, retune R2 and R3

## Context

The monitoring rules needed thresholds that fit the data, so AMLworld HI-Small was
profiled before any rule was fixed. Scripts:
`scripts/spike_hi_small.py` (dataset profile and default rules) and
`scripts/spike_sweep.py` (R2/R3 threshold sweep). Their reports go to
`results/spike/`, which is not committed; the numbers below come from them.

## Findings

**Dataset**

- 5,078,345 transactions, 515,088 accounts; 5,177 laundering transactions (0.10%)
  touching 6,357 accounts.
- **Main activity covers 10 days, Sep 1–10, 2022.** Sep 11–18 is a tail of 1,108
  transactions, 52% of them laundering, from patterns that finish after the main period.
- **Laundering is mostly ACH:** 4,483 of 5,177 transactions (87%). Cash 108, Bitcoin 56,
  Wire 0, Reinvestment 0.
- 3,209 laundering transactions (62%) belong to one of 370 pattern instances: bipartite,
  cycle, fan-in, fan-out, gather-scatter, random, scatter-gather, stack. The rest have
  no typology (`unknown`).
- USD rates for all 15 currencies can be derived from cross-currency transactions.

**Rules at spec 10's original defaults (full 18 days)**

| Rule | Alerts | True positives | FP rate |
|---|---|---|---|
| R1 structuring | 844 | 20 | 0.976 |
| R2 rapid movement (all formats, 2d, ≥$10k, ≥70%) | 43,732 | 793 | 0.982 |
| R3 fan-in/out (7d, ≥10) | 6,149 | 408 | 0.934 |

**Sweep (data trimmed to Sep 1–10; 4,522 laundering transactions, 5,862 accounts)**

- R2 gets *worse* as amounts rise: laundering here moves smaller sums than the noisy
  legitimate pass-through traffic.
- Restricting R2 to ACH brings it into range. Chosen: 3d, ≥$5k in, ≥70% out →
  4,880 alerts, 647 true positives, FP 0.867.
- R3 is fairly insensitive to window length. Chosen: 5d, ≥10 counterparties →
  5,130 alerts, 346 true positives, FP 0.933.

## Decision

1. **Trim to transactions before 2022-09-11.** The tail would create alerts that are
   almost all true positives.
2. **New rule defaults** (spec 10 updated):
   - R1: unchanged (7d, ≥3 cash deposits $8k–$10k). It catches little laundering here but
     is realistic and produces false positives the agent must close.
   - R2: ACH only, 3d, inbound ≥ $5k, outbound ≥ 70% of inbound.
   - R3: 5d, ≥10 distinct counterparties in or out.
   - R4: tuned after KYC generation.
3. Expected volume with R1–R3: about 10,850 alerts, about 1,010 true positives,
   FP ≈ 0.91, inside the 85–95% target. Enough for `dev` (50), `eval` (500 with ≥150
   positives) and a `pool` of about 10,000.

## Consequences

- **Rules see only part of the laundering:** R1–R3 together alert on roughly 15–20% of
  laundering accounts. Escalation recall (spec 13) is therefore recall **on alerted
  cases**. Rule coverage is reported separately, and the write-up must say so.
- **R2's ACH restriction was chosen by looking at labels.** Banks tune rules on past
  outcomes too, but this is disclosed in the data card.
- If later stages need more true positives or longer histories, move to HI-Medium; the
  scripts work unchanged.
