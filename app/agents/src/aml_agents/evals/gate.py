"""Quality gate: is a variant as good as the reference on the same alerts? (spec 13)"""

from dataclasses import dataclass
from typing import Any

MAX_NEWLY_MISSED = 3
MAX_SCHEMA_DROP = 0.02
MAX_JUDGE_DROP = 0.2
Json = dict[str, Any]


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


def check(reference: Json, variant: Json) -> list[Check]:
    """Compare two result files. Raises if they didn't run the same alerts."""
    ref = {c["alert_id"]: c for c in reference["cases"]}
    var = {c["alert_id"]: c for c in variant["cases"]}
    if ref.keys() != var.keys():
        raise ValueError("the two results cover different alerts")
    missed = [
        a
        for a, c in ref.items()
        if c["true_positive"]
        and c["action"] == "escalate"
        and var[a]["action"] != "escalate"
    ]
    r, v = reference["summary"], variant["summary"]
    drop = r["schema_validity"] - v["schema_validity"]
    checks = [
        Check(
            "true positives newly missed",
            len(missed) <= MAX_NEWLY_MISSED,
            f"{len(missed)} (at most {MAX_NEWLY_MISSED})",
        ),
        Check(
            "citation validity",
            v["citation_validity"] == 1.0,
            f"{v['citation_validity']:.3f} (must be 1)",
        ),
        Check(
            "first-try schema validity",
            drop <= MAX_SCHEMA_DROP + 1e-9,
            f"{r['schema_validity']:.3f} -> {v['schema_validity']:.3f}",
        ),
    ]
    if r.get("sar_judge_mean") is not None and v.get("sar_judge_mean") is not None:
        judge_drop = r["sar_judge_mean"] - v["sar_judge_mean"]
        checks.append(
            Check(
                "SAR judge mean",
                judge_drop <= MAX_JUDGE_DROP + 1e-9,
                f"{r['sar_judge_mean']:.2f} -> {v['sar_judge_mean']:.2f}",
            )
        )
    return checks
