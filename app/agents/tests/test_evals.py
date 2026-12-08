"""Metrics and the quality gate on small cases with known answers (spec 13)."""

from typing import Any

import numpy as np
import pytest

from aml_agents.evals.gate import check
from aml_agents.evals.metrics import (
    Outcome,
    precision,
    recall,
    threshold_for_recall,
    wilson,
    workload_reduction,
)


def test_wilson_matches_published_values_and_stays_in_range() -> None:
    e = wilson(81, 263)  # Newcombe (1998), table I: 0.2553 to 0.3662
    assert (round(e.low, 4), round(e.high, 4)) == (0.2553, 0.3662)
    assert wilson(10, 10).high == pytest.approx(1.0) and wilson(10, 10).low < 0.8
    assert wilson(0, 10).low == pytest.approx(0.0)


def test_weights_undo_the_oversampling() -> None:
    outcomes = [
        Outcome("a", True, 1, True),
        Outcome("b", True, 1, False),
        Outcome("c", False, 9, True),
        Outcome("d", False, 9, False),
    ]
    assert recall(outcomes).value == 0.5
    assert precision(outcomes).value == pytest.approx(1 / 10)
    assert workload_reduction(outcomes).value == pytest.approx(10 / 20)


def test_threshold_keeps_the_target_recall() -> None:
    scores = np.arange(100, dtype=np.float64)
    positive = np.ones(100)
    cutoff = threshold_for_recall(scores, positive, 0.95)
    assert np.mean(scores >= cutoff) == 0.95


def result(actions: list[str], **summary: Any) -> dict[str, Any]:
    cases = [
        {"alert_id": str(i), "true_positive": i < 6, "action": a}
        for i, a in enumerate(actions)
    ]
    base = {"schema_validity": 0.9, "citation_validity": 1.0}
    return {"cases": cases, "summary": {**base, **summary}}


def failed(reference: dict[str, Any], variant: dict[str, Any]) -> list[str]:
    return [c.name for c in check(reference, variant) if not c.passed]


def test_gate_counts_newly_missed_true_positives_only() -> None:
    reference = result(["escalate"] * 8)
    three = ["close"] * 3 + ["escalate"] * 3 + ["close"] * 2
    assert failed(reference, result(three)) == []
    four = ["close"] * 4 + ["escalate"] * 4
    assert failed(reference, result(four)) == ["true positives newly missed"]
    # Catching others doesn't make up for new misses, and old misses don't count.
    assert failed(result(four), result(four)) == []


def test_gate_checks_citations_schema_and_judge() -> None:
    reference = result(["escalate"] * 8, sar_judge_mean=4.2)
    worse = result(
        ["escalate"] * 8,
        schema_validity=0.87,
        citation_validity=0.99,
        sar_judge_mean=3.9,
    )
    assert failed(reference, worse) == [
        "citation validity",
        "first-try schema validity",
        "SAR judge mean",
    ]
    with pytest.raises(ValueError, match="different alerts"):
        check(reference, result(["close"]))
