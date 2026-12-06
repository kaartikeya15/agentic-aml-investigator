# 10 — Domain and Data

**Status:** approved (2026-12-06)

## Why

The system needs realistic alerts with known ground truth so that its decisions can be
scored. No public dataset gives alerts, KYC and news together, so we combine a labeled
public transaction dataset with synthetic layers generated on top of it.

## Sources

| Layer | Source | Notes |
|---|---|---|
| Transactions | **IBM AMLworld** (Kaggle: "IBM Transactions for Anti Money Laundering"). Start with `HI-Small` | Synthetic, with a laundering label per transaction and pattern files (fan-in, fan-out, cycle, scatter-gather, gather-scatter, bipartite, stack) |
| Accounts / customers | Generated (Faker plus rules) | One KYC profile per account: type (individual/business), occupation or industry, declared expected monthly volume, onboarding date, risk rating |
| Sanctions list | **OFAC SDN** (public domain) | A small set of synthetic customers get deliberate near-matches (typos, transliterations) and some exact matches |
| Adverse media | Generated corpus | Short synthetic news items about *synthetic* entities: true hits, name-collision false hits, irrelevant items |

## Week-0 data spike (done)

See `docs/decisions/002-data-spike.md`. In short: HI-Small's main activity covers
**10 days (Sep 1–10, 2022)**, followed by a tail that is mostly laundering, so we **use
only transactions before 2022-09-11**. Laundering is 87% ACH. The rule defaults below
come from the spike's threshold sweep.

## Alert generation (our mock transaction-monitoring system)

The AMLworld data has transactions, not alerts, so we write a simple rules engine that
produces alerts the way a bank's monitoring system would. Every threshold and window is a
setting in `data/config/rules.yaml`. Amounts are converted to USD first, with rates derived
from the dataset's own cross-currency transactions. Self-transfers are ignored.

| Rule id | Rule | Window | Spike result (Sep 1–10) |
|---|---|---|---|
| R1 structuring | ≥3 inbound cash deposits of $8k–$10k | 7d | ~840 alerts, FP ≈ 0.98 |
| R2 rapid movement | ACH only: inbound ≥ $5k and outbound ≥ 70% of inbound | 3d | 4,880 alerts, FP 0.867 |
| R3 fan-in / fan-out | ≥10 distinct counterparties in, or ≥10 out | 5d | 5,130 alerts, FP 0.933 |
| R4 profile mismatch | Volume > 3× the declared expected volume, prorated to the window | 7d | Tuned after KYC generation |

Overlapping windows for the same account and rule are merged into one alert.

**Ground truth label per alert:** `true_positive` if any transaction **of the alerted
account** inside the alert window is labeled laundering in AMLworld, otherwise
`false_positive`. For true positives, also store `true_typology` from the pattern files
(or `unknown` if the transaction is in no pattern; about a third of them). Target: the
overall false-positive rate stays between 85% and 95% (R1–R3 together ≈ 0.91).

**Coverage caveat:** R1–R3 alert on only about 15–20% of laundering accounts. Escalation
recall in spec 13 is measured on alerted cases.

## How synthetic layers relate to the labels

KYC, sanctions and media are generated, so we choose how much they reveal. Two failure
modes to avoid: layers that are pure noise (those analysts add nothing), and layers that
give the answer away (the agent learns a shortcut and the results are inflated).

Rules:

- Each synthetic signal is drawn with a **different probability for true and false
  positives**, set in `data/config/synthetic.yaml`. Starting values:

| Signal | P(signal \| true positive) | P(signal \| false positive) |
|---|---|---|
| KYC: declared volume understated, or occupation inconsistent with activity | 0.50 | 0.15 |
| Sanctions: genuine match (exact or close, DOB and country agree) | 0.05 | 0.00 |
| Sanctions: name-only near-match that a careful reviewer rejects | 0.08 | 0.08 |
| Media: true adverse hit about this customer | 0.25 | 0.03 |
| Media: name-collision hit about a different person | 0.10 | 0.10 |

- **Red herrings both ways:** some false positives carry a suspicious-looking signal, and
  many true positives carry none.
- **Transactions remain the main signal.** Leakage check: a gradient-boosted model trained
  only on synthetic-layer features must score clearly below one trained on transaction
  features. Both scores go in the data card.

## Storage

- **Postgres:** customers, accounts, transactions, alerts, cases, evidence, audit log,
  LangGraph checkpoints.
- **Parquet:** raw dataset snapshots in `data/raw/`, which is gitignored.
- **Seeded and deterministic:** `make data` rebuilds everything from a seed.

## Datasets for runs

| Split | Size | Use |
|---|---|---|
| `dev` | 50 alerts | Iterating on prompts |
| `eval` | 500 alerts, stratified by rule, with **≥150 true positives** (positives oversampled) | Quality scoring (spec 13), frozen once created |
| `pool` | All other alerts | Choosing τ (never on `eval`), training the baseline model, and the batch backlog in benchmarks (spec 21) |

Because `eval` oversamples positives, precision and workload reduction are reported
reweighted to the real positive rate (spec 13).

## Acceptance criteria

- [x] Data spike done and recorded in `docs/decisions/002-data-spike.md`
- [ ] `make data` downloads AMLworld HI-Small, builds Postgres, generates KYC, sanctions
      matches, media corpus and alerts in under 30 minutes on the Mac
- [ ] Alert false-positive rate between 85% and 95%; every alert has a label, and every
      true positive has a typology
- [ ] Leakage check passes (synthetic-only model clearly below transaction model)
- [ ] Frozen `eval` split with a manifest hash committed
- [ ] Data card in `docs/data-card.md` (sources, licences, synthetic-generation method and
      probabilities, leakage check, known biases)

## Plan

_TBD: written after the data spike and approval._
