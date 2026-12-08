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
| Sanctions list | **OFAC SDN** (public domain) plus invented entries | Some synthetic customers deliberately match an invented entry: exactly, or with typos and transliterations |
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
| R4 profile mismatch | Volume > 3× the declared expected volume, prorated to the window; ≥ $200k and ≥ 20 transactions | 7d | 4,895 alerts, FP 0.946 |

Overlapping windows for the same account and rule are merged into one alert.

**Ground truth label per alert:** `true_positive` if any transaction **of the alerted
account** inside the alert window is labeled laundering in AMLworld, otherwise
`false_positive`. For true positives, also store `true_typology` from the pattern files
(or `unknown` if the transaction is in no pattern; about a third of them). Target: the
overall false-positive rate stays between 85% and 95%.

**Coverage caveat:** R1–R4 alert on only 19% of laundering accounts. Escalation
recall in spec 13 is measured on alerted cases.

## How synthetic layers relate to the labels

KYC, sanctions and media are generated, so we choose how much they reveal. Two failure
modes to avoid: layers that are pure noise (those analysts add nothing), and layers that
give the answer away (the agent learns a shortcut and the results are inflated).

Rules:

- Each synthetic signal is drawn per **account**, with a different probability for
  accounts that touch a laundering transaction ("involved") and all others ("clean"). It
  can't be drawn per alert, because R4's alerts themselves depend on the KYC layer.
  Probabilities are set in `data/config/synthetic.yaml`. Starting values:

| Signal | P(signal \| involved) | P(signal \| clean) |
|---|---|---|
| KYC: declared volume understated, or occupation inconsistent with activity | 0.50 | 0.15 |
| Sanctions: genuine match (exact or close, DOB and country agree) | 0.05 | 0.00 |
| Sanctions: name-only near-match that a careful reviewer rejects | 0.08 | 0.08 |
| Media: true adverse hit about this customer | 0.25 | 0.03 |
| Media: name-collision hit about a different person | 0.10 | 0.10 |

- **Country is never a risk feature.** It is drawn from the account's main currency, not
  from the label, but involvement varies slightly by currency in AMLworld (0.6–1.6% of
  accounts). So country and nationality are excluded from the risk score and the
  baseline models. They are used only to tell people apart in screening.
- **Only alerted accounts** get sanctions and media signals; nobody investigates the rest.
  Sanctions signals apply to individuals only.
- **No synthetic case is about a real person** (constitution §6). 600 invented people are
  added to the real OFAC list, and customers are only ever matched to those. The real
  entries stay as the haystack that screening has to search.
- **Red herrings both ways:** some false positives carry a suspicious-looking signal, and
  many true positives carry none.
- **Transactions remain the main signal.** Leakage check: a gradient-boosted model trained
  only on synthetic-layer features must score clearly below one trained on transaction
  features. Both scores go in the data card.

## Storage

- **Postgres:** customers, accounts, transactions, alerts, cases, evidence, audit log,
  LangGraph checkpoints.
- **Parquet:** raw dataset snapshots in `data/raw/`, which is gitignored.
- **Labels are kept apart.** Laundering flags, alert labels, typologies, synthetic-signal
  flags and splits live in a separate `truth` schema. The agents connect as the role
  `aml_agent`, which has no access to it, so no tool can leak the answer.
- **Seeded and deterministic:** `make data` rebuilds everything from a seed.

## Datasets for runs

| Split | Size | Use |
|---|---|---|
| `dev` | 50 alerts | Iterating on prompts |
| `eval` | 500 alerts, stratified by rule, with **≥150 true positives** (positives oversampled) | Quality scoring (spec 13), frozen once created |
| `pool` | All other alerts | Choosing τ (never on `eval`), training the baseline model, and the batch backlog in benchmarks (spec 21) |

Splits are **account-disjoint**: `dev` and `eval` take at most one alert per account, and
that account's other alerts are marked `held_out` and not used anywhere.

**`dev` was redrawn on Dec 7.** By chance, 80% of the first set's true positives had a
confirmed sanctions or news match, against 26% elsewhere, which made it too easy. The new
set is also stratified by confirmed match (27%). The first set is still drawn before
`eval`, then marked `held_out`, so `eval` and its hash are unchanged.

Because `eval` oversamples positives, precision and workload reduction are reported
reweighted to the real positive rate (spec 13).

## Acceptance criteria

- [x] Data spike done and recorded in `docs/decisions/002-data-spike.md`
- [x] `make data` reads AMLworld HI-Small from `data/raw/`, builds Postgres, generates KYC, sanctions
      matches, media corpus and alerts in under 30 minutes on the Mac
- [x] Alert false-positive rate between 85% and 95%; every alert has a label, and every
      true positive has a typology
- [x] Leakage check passes (synthetic-only model clearly below transaction model)
- [x] Frozen `eval` split with a manifest hash committed; a rebuild gives the same hash
- [x] The `aml_agent` role cannot read the `truth` schema (tested)
- [x] Data card in `docs/data-card.md` (sources, licences, synthetic-generation method and
      probabilities, leakage check, known biases)

## Plan

Code: `app/agents/src/aml_agents/data/`. Entry point: `python -m aml_agents.data.build`
(`make data`). Config: `data/config/rules.yaml`, `data/config/synthetic.yaml` (with the seed).

| Step | Module | Does |
|---|---|---|
| 1 | `transactions.py` | Read HI-Small, trim to before 2022-09-11, derive USD rates, build per-account legs |
| 2 | `customers.py` | One KYC profile per account, sampled with a seeded generator from Faker name pools. Country follows the account's main currency. Declared volume is actual volume × noise, or understated when the KYC signal is drawn |
| 3 | `sanctions.py` | Download and parse the OFAC SDN individuals (name, DOB, country), add invented entries. Rename the customers drawn for a genuine match or a name-only near-match |
| 4 | `media.py` | Template-generated news: true hits, name collisions, irrelevant items |
| 5 | `rules.py` | R1–R4, overlapping windows merged into alerts, stable ids (hash of account, rule, start) |
| 6 | `labels.py` | Label and typology per alert |
| 7 | `splits.py` | Account-disjoint `dev`, `eval`, `pool`; writes `data/manifests/splits.json` with a SHA-256 of the `eval` ids |
| 8 | `leakage.py` | Cross-validated gradient-boosted models on synthetic-only and transaction-only features. Pass: synthetic-only AUC is at least 0.05 below transaction-only |
| 9 | `db.py` | Create `public` and `truth` schemas and the `aml_agent` role; load with `COPY` |

The raw AMLworld files must be in `data/raw/` (Kaggle needs a login, so `make data` doesn't
download them; it says what to fetch if they are missing). The OFAC file is downloaded once
and cached there. It changes over time, so its SHA-256 is recorded in the manifest.

Libraries: polars, numpy, faker, pyyaml, scikit-learn, psycopg.
