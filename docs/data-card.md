# Data card

Built by `make data` (spec 10) from seed 20261206. Two consecutive builds gave identical
data. Figures come from `results/data/summary.json`.

## Sources

| Layer | Source | Real or synthetic | Licence |
|---|---|---|---|
| Transactions, laundering labels, typologies | IBM AMLworld `HI-Small` (Kaggle) | Synthetic (IBM's simulator) | To confirm on the Kaggle page before publishing anything derived from it |
| Sanctions list | OFAC SDN individuals (7,574) | **Real, public** | US government work, public domain |
| Extra sanctions entries (600) | Generated | Synthetic | – |
| Customers, news items | Generated (Faker names, templates) | Synthetic | – |

Raw data is not committed. No customer, alert or news item is based on a real person:
customers are only matched to the 600 invented sanctions entries. Generated names can
still coincide with real ones by chance.

## Contents

- 5,077,237 transactions and 515,078 accounts, Sep 1–10, 2022. The mostly-laundering
  tail after that is dropped (`docs/decisions/002-data-spike.md`).
- 15,749 alerts on 14,516 accounts:

| Rule | Alerts | True positives | FP rate |
|---|---|---|---|
| R1 structuring | 844 | 19 | 0.977 |
| R2 rapid movement | 4,880 | 647 | 0.867 |
| R3 fan-in / fan-out | 5,130 | 346 | 0.933 |
| R4 profile mismatch | 4,895 | 262 | 0.946 |
| **All** | **15,749** | **1,274** | **0.919** |

| Split | Alerts | True positives |
|---|---|---|
| `dev` | 50 | 15 |
| `eval` (frozen, `data/manifests/splits.json`) | 500 | 170 |
| `pool` | 15,053 | 1,037 |
| `held_out` (the retired first `dev` set, and other alerts of the accounts in all three) | 146 | 52 |

## Synthetic signals

Measured on alerted accounts. "Involved" means the account touches a laundering
transaction.

| Signal | Involved (1,194) | Clean (13,322) |
|---|---|---|
| KYC mismatch | 0.567 | 0.408 |
| Sanctions, genuine match | 0.028 | 0.000 |
| Sanctions, near-match | 0.036 | 0.033 |
| Media, true hit | 0.246 | 0.031 |
| Media, name collision | 0.095 | 0.099 |

KYC mismatch is common among clean alerted accounts because R4 selects for it. Sanctions
rates are below the configured ones because only individuals can match.

**Leakage check** (cross-validated AUC on `pool`): synthetic signals only 0.666,
transactions only 0.823, both 0.869. The synthetic-only model sees the true signal flags,
so 0.666 is the most a perfect KYC and screening analyst could get from them.

## Known biases and limits

- **Rules see a fifth of the laundering.** Only 19.3% of involved accounts have a
  true-positive alert. Recall in spec 13 is recall on alerts, not on all laundering.
- **Rules were tuned using the labels**, including R2's restriction to ACH. The tuning
  used all alerts, before the splits existed, so alert-level precision is optimistic.
- **The money-following tool's limits** (amounts, days) were set after looking at the
  labelled cycles, so it suits this simulator better than it would real data.
- **An alert counts as a true positive if any transaction in its window is laundering**,
  even when that transaction isn't what triggered the rule.
- **Country follows currency**, and involvement varies by currency (0.6–1.6% of
  accounts). Country and nationality are therefore not risk features.
- **Names are simplified.** Customers in China, Japan, Russia, Israel and Saudi Arabia get
  US-style names, because Faker has no Latin-script names for them.
- **News is templated**, with three adverse and three neutral templates, so it is much
  easier to read than real news.
- **Ten days of history** per account, far less than a real bank has.
