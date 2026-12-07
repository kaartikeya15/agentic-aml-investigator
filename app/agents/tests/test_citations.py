"""The citation check's failure rules (spec 11)."""

from datetime import date

import pytest

from aml_agents.citations import check_claims
from aml_agents.schemas import Claim, Evidence

EVIDENCE = [
    Evidence(
        evidence_id="T1",
        source="txn",
        tool="window_aggregates",
        ref={},
        value={
            "inbound_usd": 12345.6,
            "inbound_count": 1200,
            "ach_share": 0.714,
            "first_date": date(2022, 9, 3),
            "missing": None,
            "cycles": [{"first_usd": 10.0}],
        },
    ),
    Evidence(evidence_id="K1", source="kyc", tool="kyc_profile", ref={}, value={}),
]


def problems(template: str, ids: list[str]) -> str:
    # model_construct skips validation, as the check must not rely on it.
    claim = Claim.model_construct(template=template, evidence_ids=ids)
    return "; ".join(i.problem for i in check_claims([claim], EVIDENCE).issues)


def test_good_claim_is_rendered_with_formatted_values() -> None:
    claim = Claim(
        template="Received {{T1.inbound_count}} deposits worth {{ T1.inbound_usd }} "
        "from {{T1.first_date}}, {{T1.ach_share}} by ACH, "
        "one of {{T1.cycles.0.first_usd}}.",
        evidence_ids=["T1"],
    )
    report = check_claims([claim], EVIDENCE)
    assert report.passed
    assert report.rendered == [
        "Received 1,200 deposits worth $12,345.60 from 2022-09-03, 71% by ACH, "
        "one of $10.00."
    ]


@pytest.mark.parametrize(
    ("template", "ids", "expected"),
    [
        ("Funds moved quickly.", [], "cites no evidence"),
        ("Funds moved quickly.", ["T9"], "T9, which does not exist"),
        ("Got {{T1.inbound_usd}}.", ["K1"], "without listing it"),
        ("Got {{T9.inbound_usd}}.", ["T1"], "which does not exist"),
        ("Got {{T1.nothing}}.", ["T1"], "no field nothing"),
        ("Got {{T1.missing}}.", ["T1"], "no value for missing"),
        ("Got {{T1.cycles.4.first_usd}}.", ["T1"], "no field"),
        ("Got {{T1.cycles}}.", ["T1"], "not a single value"),
        ("Received $12,345.60.", ["T1"], "writes a number directly"),
        ("Received ½ of it.", ["T1"], "writes a number directly"),
        ("Received twelve deposits.", ["T1"], 'writes "twelve"'),
        ("Got {{T1.inbound_usd}.", ["T1"], "malformed"),
        ("Got {{inbound_usd}}.", ["T1"], "malformed"),
    ],
)
def test_bad_claims_are_rejected(template: str, ids: list[str], expected: str) -> None:
    assert expected in problems(template, ids)
