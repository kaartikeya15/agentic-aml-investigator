"""Deterministic risk score, 0 to 1, used for auto-close (spec 11).

A logistic formula over evidence features, so each feature's contribution can be read
off and explained. Weights are versioned in `data/config/risk.v<N>.json` and fitted on
the `pool` split by `aml_agents.risk_fit`. Country, nationality, names and age are never
features.
"""

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aml_agents.schemas import Evidence

RULES = ("R1", "R2", "R3", "R4")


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
    }


@dataclass(frozen=True)
class RiskModel:
    version: str
    intercept: float
    weights: dict[str, float]

    @classmethod
    def load(cls, path: Path) -> "RiskModel":
        raw = json.loads(path.read_text())
        return cls(raw["version"], raw["intercept"], raw["weights"])

    def contributions(self, features: dict[str, float]) -> dict[str, float]:
        if features.keys() != self.weights.keys():
            raise ValueError("features don't match the risk model's version")
        return {k: self.weights[k] * x for k, x in features.items()}

    def score(self, features: dict[str, float]) -> float:
        z = self.intercept + sum(self.contributions(features).values())
        return 1 / (1 + math.exp(-z))
