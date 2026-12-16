"""The citation check's failure rules (spec 11)."""

import re
from datetime import date

import pytest

from aml_agents.citations import check_claims, placeholders
from aml_agents.schemas import Claim, Evidence
from aml_agents.tools.txn import counterparty_pattern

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
        ("Operating account .", ["T1"], "leaves a gap"),
        (
            "No deposits, asshownbyaandatotalsofnothingatall.",
            ["T1"],
            "runs words together",
        ),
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


def test_using_evidence_in_a_template_cites_it() -> None:
    claim = Claim(template="Got {{T1.inbound_usd}}.", evidence_ids=["K1"])
    assert claim.evidence_ids == ["K1", "T1"]
    assert check_claims([claim], EVIDENCE).passed


@pytest.mark.parametrize(
    ("template", "allowed"),
    [
        ("Got {{T1.inbound_usd}} via {{G2.cycles.0.route}}, quickly.", True),
        ("No cycles were found.", True),
        ("Got 16 payments.", False),
        ("Got {{T1.inbound_usd}} and 5 more.", False),
        ("Got {T1.inbound_usd}.", False),
        ("Holding account   ", False),
        ("Holding account .", False),
        ("Ruled out, asshownbyaandatotalsofnothing.", False),
        ("The customer (a lawyer) got {{T1.inbound_usd}}.", True),
        ("and " * 200 + "so on.", False),
        ("Got \u5341\u516d payments.", False),
    ],
)
def test_pattern_sent_to_the_server_rules_out_digits(
    template: str, allowed: bool
) -> None:
    pattern = Claim.model_json_schema()["properties"]["template"]["pattern"]
    assert bool(re.search(pattern, template)) is allowed


def test_every_placeholder_shown_to_the_model_passes_the_check() -> None:
    shown = placeholders(EVIDENCE[0])
    assert shown["{{T1.cycles.0.first_usd}}"] == "$10.00"
    assert "{{T1.missing}}" not in shown  # empty values can't be cited
    claims = [Claim(template=p, evidence_ids=["T1"]) for p in shown]
    report = check_claims(claims, EVIDENCE)
    assert report.passed and report.rendered == list(shown.values())


def test_fan_out_is_rejected_when_the_counts_show_fan_in() -> None:
    def evidence(i: str, tool: str, value: dict[str, str]) -> Evidence:
        return Evidence(evidence_id=i, source="txn", tool=tool, ref={}, value=value)

    facts = [
        evidence(
            "T1",
            "window_aggregates",
            {"counterparty_pattern": counterparty_pattern(11, 1)},
        ),
        evidence("T2", "pass_through", {}),
        evidence("T5", "account_activity", {}),
    ]

    def passes(template: str, cited: str = "T1") -> bool:
        claim = Claim(template=template, evidence_ids=[cited])
        return check_claims([claim], facts).passed

    assert not passes("The account shows a fan-out pattern.")
    assert not passes("The account shows a fan-out pattern.", "T2")
    assert passes("The account shows a fan-in pattern.")
    assert passes("There is no fan-out pattern.")
    assert passes("The recipient shows a fan-out pattern.", "T5")


def test_a_written_number_is_answered_with_the_placeholder_to_use() -> None:
    facts = [
        Evidence(
            evidence_id="T1",
            source="txn",
            tool="x",
            ref={},
            value={"sender_count": 11, "inbound_usd": 500.0},
        )
    ]

    def problem(template: str) -> str:
        claim = Claim(template=template, evidence_ids=["T1"])
        return check_claims([claim], facts).issues[0].problem

    assert "such as {{T1.sender_count}}" in problem("Eleven senders paid.")
    assert "such as {{T1.inbound_usd}}" in problem("Received $500.00 in cash.")
    assert "such as" not in problem("Twelve senders paid.")
