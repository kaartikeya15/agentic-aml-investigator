"""The SAR sections that code writes (spec 11)."""

from aml_agents.sar import as_text, assemble, fact_sentences, split_claims
from aml_agents.schemas import Claim, Evidence


def evidence(tool: str, evidence_id: str, **value: object) -> Evidence:
    return Evidence(
        evidence_id=evidence_id, source="txn", tool=tool, ref={}, value=value
    )


ACH = {"ach_inbound_usd": 5549.62, "ach_outbound_usd": 1895359.66}


def texts(found: list[dict[str, object]]) -> list[object]:
    return [s["text"] for s in found]


def test_facts_are_rendered_and_missing_values_left_out() -> None:
    found = fact_sentences(
        [
            evidence("pass_through", "T3", median_hold_hours=None, **ACH),
            evidence("cash_structuring", "T2", near_threshold_count=0),
            evidence("follow_money", "G2", cycle_count=0, chain_pattern="ordinary"),
        ]
    )
    assert found == [
        {
            "section": "how",
            "text": "ACH money in: $5,549.62. ACH money out: $1,895,359.66.",
            "evidence_ids": ["T3"],
            "written_by": "code",
        }
    ]


def test_loops_and_structuring_appear_only_when_found() -> None:
    cycle = {"route": "A -> B -> A"}
    found = fact_sentences(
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
    assert texts(found) == [
        "Cash deposits just below the $10,000.00 reporting threshold: 3, totalling "
        "$27,500.00.",
        "Loops of payments that returned money to the account: 1. For example: "
        "A -> B -> A.",
    ]


def test_report_is_in_the_usual_order_without_repeats() -> None:
    claim = Claim(template="Odd.", evidence_ids=["T1"])
    what = split_claims("what", [claim], ["Odd. Very odd."])
    why = split_claims("why", [claim], ["Policy. Very odd."])
    facts = [
        {"section": s, "text": t, "evidence_ids": ["T1"], "written_by": "code"}
        for s, t in (("how", "Fact."), ("who", "Name."))
    ]
    report = assemble([*facts, *why, *what])
    assert texts(report) == ["Name.", "Odd.", "Very odd.", "Policy.", "Fact."]
    assert (
        as_text(report) == "Who: Name.\nWhat: Odd. Very odd.\nWhy: Policy.\nHow: Fact."
    )
    assert report[1]["evidence_ids"] == ["T1"]
