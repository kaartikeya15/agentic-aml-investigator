"""Metrics with 95% confidence intervals, reweighted to the real alert mix.

`eval` oversamples true positives. Each alert's weight says how many real alerts it
stands for, so precision and workload use weights. Recall only looks at true positives.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Z = 1.959964
Array = NDArray[np.float64]


@dataclass(frozen=True)
class Outcome:
    """What a system did with one alert."""

    alert_id: str
    true_positive: bool
    weight: float
    flagged: bool  # kept for a person, rather than closed


@dataclass(frozen=True)
class Estimate:
    value: float
    low: float
    high: float

    def __str__(self) -> str:
        return f"{self.value:.3f} ({self.low:.3f}-{self.high:.3f})"


def wilson(successes: int, n: int) -> Estimate:
    """A proportion's interval. Unlike the simple formula, it works near 0 and 1."""
    if n == 0:
        return Estimate(math.nan, 0.0, 1.0)
    p = successes / n
    scale = 1 + Z**2 / n
    centre = (p + Z**2 / (2 * n)) / scale
    half = Z * math.sqrt(p * (1 - p) / n + Z**2 / (4 * n**2)) / scale
    return Estimate(p, max(0.0, centre - half), min(1.0, centre + half))


def bootstrap(
    n: int, statistic: Callable[[NDArray[np.int64]], float], rounds: int = 2000
) -> Estimate:
    """Interval for any statistic of resampled rows, with a fixed seed."""
    rng = np.random.default_rng(0)
    samples = [statistic(rng.integers(0, n, n)) for _ in range(rounds)]
    low, high = np.nanpercentile(samples, [2.5, 97.5])
    return Estimate(statistic(np.arange(n)), float(low), float(high))


def recall(outcomes: Sequence[Outcome]) -> Estimate:
    positives = [o for o in outcomes if o.true_positive]
    return wilson(sum(o.flagged for o in positives), len(positives))


def _weighted_share(part: Array, whole: Array) -> Callable[[NDArray[np.int64]], float]:
    def share(rows: NDArray[np.int64]) -> float:
        total = whole[rows].sum()
        return float(part[rows].sum() / total) if total else math.nan

    return share


def precision(outcomes: Sequence[Outcome]) -> Estimate:
    flagged = np.array([o.weight * o.flagged for o in outcomes])
    correct = np.array([o.weight * (o.flagged and o.true_positive) for o in outcomes])
    return bootstrap(len(outcomes), _weighted_share(correct, flagged))


def workload_reduction(outcomes: Sequence[Outcome]) -> Estimate:
    """Share of all alerts that no analyst has to look at."""
    weights = np.array([o.weight for o in outcomes])
    closed = np.array([o.weight * (not o.flagged) for o in outcomes])
    return bootstrap(len(outcomes), _weighted_share(closed, weights))


def threshold_for_recall(scores: Array, positive: Array, target: float) -> float:
    """The highest cutoff where `target` of the positives score at or above it."""
    ranked = np.sort(scores[positive.astype(bool)])
    return float(ranked[math.floor((1 - target) * len(ranked) + 1e-9)])
