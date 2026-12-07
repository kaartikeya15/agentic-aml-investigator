"""The whole graph against a fake model server: paths, retry caps, prompts (spec 11)."""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from aml_agents.data.common import REPO_ROOT
from aml_agents.graph.build import build_graph
from aml_agents.graph.nodes import Nodes
from aml_agents.risk import RiskModel
from tests.fakes import BAD, FINDINGS, FakeServer, FakeTools, decide, same, sar

RISK = RiskModel.load(REPO_ROOT / "data/config/risk.v1.json")
APPROVE = {"action": "approve", "reviewer": "me"}


async def run(
    server: FakeServer,
    tools: FakeTools | None = None,
    below: float = 1.0,
    review: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Final state, and the nodes the graph is waiting at."""
    settings = {"auto_close_below": below, "qa_sample_share": 1.0}
    nodes = Nodes(server.llm(), tools or FakeTools(), RISK, settings)
    graph = build_graph(nodes, InMemorySaver())
    config: Any = {"configurable": {"thread_id": "c1"}, "recursion_limit": 25}
    start: Any = {
        "case_id": "c1",
        "alert_id": "A1",
        "priority": "batch",
        "run_mode": "live",
    }
    await graph.ainvoke(start, config)
    if review:
        await graph.ainvoke(Command(resume=review), config)
    snapshot = await graph.aget_state(config)
    return dict(snapshot.values), snapshot.next


async def test_low_risk_close_skips_the_human_and_is_sampled_for_qa() -> None:
    server = FakeServer()
    state, waiting = await run(server)
    assert waiting == ()
    assert (state["outcome"], state["auto_closed"], state["qa_flag"]) == (
        "closed",
        True,
        True,
    )
    assert "Received $500.00." in state["report_text"]
    assert len(server.records) == 3  # two analysts and the decision; nothing to screen


async def test_close_above_threshold_waits_for_a_human() -> None:
    state, waiting = await run(FakeServer(), below=0.0)
    assert waiting == ("human_review",)
    assert "outcome" not in state


async def test_escalation_always_waits_for_a_human_then_resumes() -> None:
    server = FakeServer(decision=decide("escalate"))
    state, waiting = await run(server)
    assert waiting == ("human_review",)
    assert state["report_text"] == " ".join(["Received $500.00."] * 6)
    state, waiting = await run(FakeServer(decision=decide("escalate")), review=APPROVE)
    assert (waiting, state["outcome"]) == ((), "escalated")


async def test_override_flips_the_recommendation_and_edit_replaces_the_text() -> None:
    override = {"action": "override", "reviewer": "me", "reason": "known customer"}
    state, _ = await run(FakeServer(decision=decide("escalate")), review=override)
    assert state["outcome"] == "closed"
    edit = {"action": "edit", "reviewer": "me", "edited_text": "My words, 3 of them."}
    state, _ = await run(FakeServer(decision=decide("escalate")), review=edit)
    assert (state["outcome"], state["report_text"]) == (
        "escalated",
        "My words, 3 of them.",
    )


async def test_transport_errors_get_three_attempts_then_block_auto_close() -> None:
    server = FakeServer(network_analyst=[503, 503, FINDINGS])
    state, _ = await run(server)
    assert server.calls("network_analyst") == 3
    assert state["outcome"] == "closed"

    server = FakeServer(network_analyst=503)
    state, waiting = await run(server)
    assert server.calls("network_analyst") == 3
    assert waiting == ("human_review",)
    assert list(state["node_errors"]) == ["network_analyst"]
    sent = server.requests["decision"][0]["messages"][-1]["content"]
    assert '"missing_sources":["network_analyst"]' in sent


@pytest.mark.parametrize("bad", ["not json", {"findings": []}])
async def test_invalid_output_gets_one_repair(bad: Any) -> None:
    server = FakeServer(txn_analyst=[bad, FINDINGS])
    state, _ = await run(server)
    assert server.calls("txn_analyst") == 2
    assert "problems" in server.requests["txn_analyst"][1]["messages"][-1]["content"]
    assert "node_errors" not in state or not state["node_errors"]

    server = FakeServer(txn_analyst=bad)
    state, waiting = await run(server)
    assert server.calls("txn_analyst") == 2
    assert "txn_analyst" in state["node_errors"]
    assert waiting == ("human_review",)


async def test_findings_that_still_break_the_rules_are_dropped() -> None:
    mixed = {"findings": [*FINDINGS["findings"], {**BAD, "severity": "high"}]}
    server = FakeServer(txn_analyst=mixed)
    state, _ = await run(server)
    assert server.calls("txn_analyst") == 2
    assert all("$500" not in f["template"] for f in state["findings"])
    assert len(state["findings"]) == 2


async def test_decision_failure_means_no_recommendation() -> None:
    state, waiting = await run(FakeServer(decision="nope"))
    assert state["decision"] is None
    assert (waiting, state["flags"]) == (("human_review",), ["no recommendation"])


async def test_decision_with_bad_citations_cannot_auto_close() -> None:
    state, waiting = await run(FakeServer(decision=decide("close", BAD)))
    assert waiting == ("human_review",)
    assert state["flags"] == ["decision citations failed"]
    assert state["decision"]["rendered"] == []


async def test_sar_is_rewritten_at_most_twice() -> None:
    server = FakeServer(decision=decide("escalate"), sar_writer=[sar(BAD), sar()])
    state, _ = await run(server)
    assert server.calls("sar_writer") == 2
    assert "fix_these_problems" in str(server.requests["sar_writer"][1]["messages"])
    assert state["report_text"] and not state["flags"]

    server = FakeServer(decision=decide("escalate"), sar_writer=sar(BAD))
    state, waiting = await run(server)
    assert server.calls("sar_writer") == 3
    assert (waiting, state["flags"]) == (("human_review",), ["citations failed"])
    assert state["report_text"] is None


async def test_screening_judgments_reach_the_risk_score_and_decision() -> None:
    tools = FakeTools(listed=1, news=("Fraud charges filed against Zed Secret",))
    matched = {"sanctions": [same(0)], "media": [same(0)]}
    other = {"sanctions": [same(0, "different")], "media": [same(0, "different")]}
    hit, _ = await run(FakeServer(screening=matched), tools)
    miss, _ = await run(FakeServer(screening=other), tools)
    assert hit["risk_score"] > miss["risk_score"]
    outcome = next(e for e in hit["evidence"] if e["tool"] == "screening_outcome")
    assert outcome["evidence_id"] == "S2"
    assert outcome["value"]["adverse_news_about_customer"] is True


async def test_unclear_or_incomplete_screening_blocks_auto_close() -> None:
    unclear = {"sanctions": [same(0, "unclear")], "media": []}
    state, waiting = await run(FakeServer(screening=unclear), FakeTools(listed=1))
    assert (waiting, state["flags"]) == (("human_review",), ["screening unclear"])
    server = FakeServer()  # says nothing about the one candidate
    state, waiting = await run(server, FakeTools(listed=1))
    assert server.calls("screening") == 2
    assert waiting == ("human_review",) and "screening" in state["node_errors"]


async def test_only_screening_and_the_sar_writer_see_who_the_customer_is() -> None:
    server = FakeServer(
        decision=decide("escalate"), screening={"sanctions": [same(0)], "media": []}
    )
    await run(server, FakeTools(listed=1))
    for node, requests in server.requests.items():
        seen = "Zed Secret" in str(requests) or "Narnia" in str(requests)
        assert seen == (node in ("screening", "sar_writer")), node


async def test_prompts_share_byte_identical_prefixes() -> None:
    """Contract §3: one system message for all; one case prefix per case."""
    server = FakeServer(
        decision=decide("escalate"), screening={"sanctions": [same(0)], "media": []}
    )
    await run(server, FakeTools(listed=1))
    messages = [r[0]["messages"] for r in server.requests.values()]
    assert len(messages) == 5
    assert len({m[0]["content"] for m in messages}) == 1
    assert len({m[1]["content"].split("# Your role")[0] for m in messages}) == 1


async def test_requests_follow_the_contract() -> None:
    server = FakeServer()
    await run(server)
    body = server.requests["decision"][0]
    assert (body["temperature"], body["seed"], body["priority"]) == (0.0, 7, 10)
    assert body["max_tokens"] and body["response_format"]["type"] == "json_schema"
    wanted = {"X-Priority", "X-Agent-Node", "X-Case-Id", "X-Run-Mode", "traceparent"}
    assert all(wanted <= {k for k in wanted if k in h} for h in server.headers)
    record = server.records[-1]
    assert record["prompts"][0].startswith("shared.v1@")
    assert record["messages"] and record["output"]
