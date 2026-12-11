"""The SAR sections that code writes (spec 11)."""

from aml_agents.sar import fact_sections, report_text
from aml_agents.schemas import Evidence


def evidence(tool: str, evidence_id: str, **value: object) -> Evidence:
    return Evidence(
        evidence_id=evidence_id, source="txn", tool=tool, ref={}, value=value
    )


ACH = {"ach_inbound_usd": 5549.62, "ach_outbound_usd": 1895359.66}


def test_facts_are_rendered_and_missing_values_left_out() -> None:
    facts = fact_sections(
        [
            evidence("pass_through", "T3", median_hold_hours=None, **ACH),
            evidence("cash_structuring", "T2", near_threshold_count=0),
            evidence("follow_money", "G2", cycle_count=0, chain_pattern="ordinary"),
        ]
    )
    assert facts == {"how": ["ACH money in: $5,549.62. ACH money out: $1,895,359.66."]}


def test_loops_and_structuring_appear_only_when_found() -> None:
    cycle = {"route": "A -> B -> A"}
    facts = fact_sections(
        [
            evidence(
                "cash_structuring",
                "T2",
                near_threshold_count=3,
                threshold_usd=10000,
                near_threshold_total_usd=27500.0,
            ),
            evidence("follow_money", "G2", cycle_count=1, cycles=[cycle]),
        ]
    )
    assert facts["how"] == [
        "Cash deposits just below the $10,000.00 reporting threshold: 3, totalling "
        "$27,500.00.",
        "Loops of payments that returned money to the account: 1. For example: "
        "A -> B -> A.",
    ]


def test_report_is_in_the_usual_order_without_repeats() -> None:
    written = {"what": "Odd. Very odd.", "why": "Policy. Very odd."}
    text = report_text({"how": ["Fact."], "who": ["Name."]}, written)
    assert text == "Who: Name.\nWhat: Odd. Very odd.\nWhy: Policy.\nHow: Fact."
