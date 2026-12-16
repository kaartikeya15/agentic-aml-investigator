"""Deterministic risk score, 0 to 1 (spec 11): how often similar past alerts were real.

A small set of decision trees over evidence features, fitted by `make risk` on the
`pool` split and stored as readable JSON. Every score splits exactly into one
contribution per feature, so code can say what raised it and what lowered it.
"""

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aml_agents.schemas import Evidence
from aml_agents.tools.base import EvidenceLog

RULES = ("R1", "R2", "R3", "R4")
ACH_FEATURES = (
    "ach_sender_count",
    "ach_recipient_count",
    "ach_received_usd",
    "ach_sent_usd",
    "one_time_sender_count",
    "one_time_recipient_count",
    "similar_amount_passed_on_count",
    "same_amount_passed_on_count",
    "most_accounts_one_sender_pays_count",
    "most_accounts_paying_one_sender_count",
    "most_accounts_paying_one_recipient_count",
    "most_accounts_one_recipient_pays_count",
    "chain_steps_before_count",
    "chain_steps_after_count",
    "received_amount_spread",
    "sent_amount_spread",
    "days_receiving",
    "days_sending",
)
# What each feature is about, for people. Features of one topic are added up.
TOPICS = {
    "how many accounts pay or are paid": (
        "log_senders",
        "log_recipients",
        "log_payments",
        "ach_sender_count",
        "ach_recipient_count",
    ),
    "share and amount of ACH money": ("ach_share", "ach_received_usd", "ach_sent_usd"),
    "money passed on in similar amounts": (
        "ach_passed_through",
        "similar_amount_passed_on_count",
        "same_amount_passed_on_count",
    ),
    "accounts that paid or were paid only once": (
        "one_time_sender_count",
        "one_time_recipient_count",
    ),
    "how many others the senders and recipients deal with": (
        "most_accounts_one_sender_pays_count",
        "most_accounts_paying_one_sender_count",
        "most_accounts_paying_one_recipient_count",
        "most_accounts_one_recipient_pays_count",
    ),
    "chains, cycles and shared accounts": (
        "has_cycle",
        "chain_length",
        "chain_steps_before_count",
        "chain_steps_after_count",
        "shared_destination",
        "shared_origin",
    ),
    "how even the amounts and timing are": (
        "received_amount_spread",
        "sent_amount_spread",
        "days_receiving",
        "days_sending",
    ),
    "volume against the declared profile": ("log_volume", "log_over_declared"),
    "confirmed sanctions match": ("sanctions_same_person",),
    "confirmed adverse news": ("media_same_entity",),
    "the rule that fired": tuple(f"rule_{r}" for r in RULES),
}
NOTABLE = 0.15  # smaller contributions (in log-odds) are not worth mentioning


def _log(x: float | None) -> float:
    return math.log10(1 + max(x or 0.0, 0.0))


def risk_features(
    evidence: Iterable[Evidence],
    rule: str,
    sanctions_same_person: bool,
    media_same_entity: bool,
) -> dict[str, float]:
    """Features from tool output, plus `screening`'s two same-entity judgments.

    Evidence from a failed analyst counts as zero. Such a case can't be auto-closed.
    """
    v: dict[str, dict[str, Any]] = {e.tool: e.value for e in evidence}
    totals = v.get("window_aggregates", {})
    through = v.get("pass_through", {})
    volume = v.get("expected_vs_actual", {})
    money = v.get("follow_money", {})
    shared = v.get("find_common_endpoints", {})
    ach = v.get("ach_network", {})
    sent_on = through.get("ach_outbound_to_inbound_share") or 0.0
    return {
        "log_volume": _log(volume.get("actual_usd")),
        "log_payments": _log(
            totals.get("inbound_count", 0) + totals.get("outbound_count", 0)
        ),
        "log_senders": _log(totals.get("sender_count")),
        "log_recipients": _log(totals.get("recipient_count")),
        "ach_share": totals.get("ach_share") or 0.0,
        "ach_passed_through": float(0.7 <= sent_on <= 1.3),
        "log_over_declared": _log(volume.get("actual_to_expected_ratio")),
        "has_cycle": float(money.get("cycle_count", 0) > 0),
        "chain_length": float(min(money.get("longest_chain_payment_count", 0), 8)),
        "shared_destination": float(shared.get("shared_destination_count", 0) > 0),
        "shared_origin": float(shared.get("shared_origin_count", 0) > 0),
        "sanctions_same_person": float(sanctions_same_person),
        "media_same_entity": float(media_same_entity),
        **{f"rule_{r}": float(rule == r) for r in RULES},
        **{name: _number(ach.get(name)) for name in ACH_FEATURES},
    }


def _number(value: Any) -> float:
    """Missing is its own value: no payments is not the same as zero days apart."""
    return -1.0 if value is None else float(value)


@dataclass(frozen=True)
class RiskModel:
    """Trees are nested dicts: a leaf has only `value`, the log-odds it adds.

    Inner nodes also have a `value`, the average of their leaves. Walking down a tree,
    the change in value at each step is what that step's feature contributed.
    """

    version: str
    features: tuple[str, ...]
    intercept: float
    trees: list[dict[str, Any]]
    typical_share: float
    cutoffs: dict[str, float]

    @classmethod
    def load(cls, path: Path) -> "RiskModel":
        raw = json.loads(path.read_text())
        return cls(
            raw["version"],
            tuple(raw["features"]),
            raw["intercept"],
            raw["trees"],
            raw["typical_share"],
            raw["cutoffs"],
        )

    def contributions(self, features: dict[str, float]) -> dict[str, float]:
        """What each feature adds to the log-odds of an average alert."""
        if set(features) != set(self.features):
            raise ValueError("features don't match the risk model's version")
        added = dict.fromkeys(self.features, 0.0)
        for node in self.trees:
            while "feature" in node:
                below = features[node["feature"]] <= node["at_most"]
                child = node["yes" if below else "no"]
                added[node["feature"]] += child["value"] - node["value"]
                node = child
        return added

    def score(self, features: dict[str, float]) -> float:
        z = self.intercept + sum(self.contributions(features).values())
        return 1 / (1 + math.exp(-z))

    def topics(self, features: dict[str, float]) -> tuple[list[str], list[str]]:
        """The topics that raised and lowered the score most, strongest first."""
        added = self.contributions(features)
        totals = {t: sum(added[f] for f in fs) for t, fs in TOPICS.items()}
        ranked = sorted(totals, key=lambda t: -abs(totals[t]))
        notable = [t for t in ranked if abs(totals[t]) >= NOTABLE]
        raised = [t for t in notable if totals[t] > 0]
        lowered = [t for t in notable if totals[t] < 0]
        return raised[:3], lowered[:3]


def similar_alerts(
    model: RiskModel, features: dict[str, float], log: EvidenceLog
) -> Evidence:
    """The score as evidence: how past alerts with the same signals turned out."""
    score = round(model.score(features), 4)
    raised, lowered = model.topics(features)
    return log.add(
        "history",
        "similar_alerts",
        {"table": "past alerts", "risk_model": model.version},
        {
            "real_among_similar_alerts_share": score,
            "real_among_all_alerts_share": model.typical_share,
            "level": level(model, score),
            "points_to_laundering": "; ".join(raised) or None,
            "points_away_from_laundering": "; ".join(lowered) or None,
        },
    )


def level(model: RiskModel, score: float) -> str:
    """Words for a score, from cutoffs measured on past alerts."""
    if score < model.cutoffs["0.95"]:
        return "very low: almost no past alerts like this were real"
    if score < model.typical_share:
        return "below average, but real cases do occur at this level"
    if score < 3 * model.typical_share:
        return "above average"
    return "high: several times the average"
