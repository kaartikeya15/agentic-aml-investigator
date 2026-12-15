"""Follow-up questions against a fake model server (spec 11, `ask`)."""

import json
from typing import Any

from aml_agents.ask import MAX_LOOKUPS, answer_question
from aml_agents.graph.state import CaseState
from aml_agents.schemas import Evidence
from aml_agents.tools.base import EvidenceLog
from tests.fakes import BAD, FakeServer, FakeTools, answer, claim

LOOKUP = {"tool": "payments_with", "account": "B2"}


def case() -> CaseState:
    log = EvidenceLog()
    log.add("txn", "window_aggregates", {}, {"inbound_usd": 500.0})
    log.add("kyc", "kyc_profile", {}, {"customer_type": "individual"})
    return {
        "case_id": "C1",
        "alert_id": "A1",
        "alert": {"rule": "R2"},
        "evidence": [e.model_dump(mode="json") for e in log.items],
    }


async def ask(server: FakeServer, question: str = "Who paid B2?") -> dict[str, Any]:
    return await answer_question(server.llm(), FakeTools(), case(), question)


async def test_answer_from_the_evidence_is_rendered_and_cited() -> None:
    server = FakeServer()
    result = await ask(server)
    assert result["answered"]
    assert result["answer"] == [
        {
            "section": "answer",
            "text": "Received $500.00.",
            "evidence_ids": ["T1"],
            "written_by": "model",
        }
    ]
    sent = server.requests["ask"][0]
    assert sent["messages"][1]["content"].count("Who paid B2?") == 1
    assert server.headers[0]["X-Priority"] == "interactive"


async def test_a_lookup_adds_evidence_the_answer_can_cite() -> None:
    uses_lookup = answer(claim("Sent {{T2.customer_paid_usd}} to it.", "T2"))
    server = FakeServer(ask=[answer(lookup=LOOKUP), uses_lookup])
    result = await ask(server)
    assert [s["text"] for s in result["answer"]] == ["Sent $250.00 to it."]
    assert result["lookups"] == [{**LOOKUP, "problem": None}]
    assert [e["evidence_id"] for e in result["evidence"]] == ["T2"]


async def test_an_answer_must_use_what_was_looked_up() -> None:
    wrong = answer()  # cites T1 only
    right = answer(claim("Sent {{T2.customer_paid_usd}} to it.", "T2"))
    server = FakeServer(ask=[answer(lookup=LOOKUP), wrong, right])
    assert (await ask(server))["answer"][0]["evidence_ids"] == ["T2"]
    server = FakeServer(ask=[answer(lookup=LOOKUP), wrong, wrong])
    result = await ask(server)
    assert not result["answered"] and "does not use T2" in result["problem"]


async def test_evidence_from_earlier_questions_keeps_its_id() -> None:
    server = FakeServer(ask=[answer(lookup=LOOKUP), answer()])
    log = EvidenceLog([Evidence(**e) for e in case()["evidence"]])
    log.add("txn", "account_activity", {}, {"account": "B9"})  # T2
    result = await answer_question(
        server.llm(), FakeTools(), case(), "Who is B2?", log.items[2:]
    )
    assert [e["evidence_id"] for e in result["evidence"]] == ["T3"]
    assert "T2.account" in server.requests["ask"][0]["messages"][1]["content"]


async def test_an_unknown_account_is_reported_back_to_the_model() -> None:
    unknown = {"tool": "path_to", "account": "Z9"}
    server = FakeServer(ask=[answer(lookup=unknown), answer()])
    result = await ask(server)
    assert result["lookups"][0]["problem"] == "there is no account Z9"
    second = json.loads(
        server.requests["ask"][1]["messages"][1]["content"].split("# Input\n\n")[1]
    )
    assert second["lookups_so_far"][0]["problem"] == "there is no account Z9"
    assert result["answered"] and result["evidence"] == []


async def test_lookups_are_capped() -> None:
    server = FakeServer(ask=answer(lookup=LOOKUP))
    result = await ask(server)
    assert len(result["lookups"]) == MAX_LOOKUPS
    assert server.calls("ask") == MAX_LOOKUPS + 2  # the last turn gets one repair
    assert not result["answered"]
    assert "no lookups are left" in result["problem"]


async def test_claims_that_break_the_rules_are_dropped() -> None:
    server = FakeServer(ask=answer(BAD))
    result = await ask(server)
    assert server.calls("ask") == 2
    assert not result["answered"] and "writes a number" in result["problem"]
