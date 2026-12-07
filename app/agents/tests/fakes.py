"""A fake OpenAI-compatible server and fake tools: no model or database needed."""

import json
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import httpx2 as httpx

from aml_agents.graph.nodes import Gather
from aml_agents.llm import LLM, Record
from aml_agents.tools.base import EvidenceLog

Json = dict[str, Any]
CONFIG: Json = {
    "roles": {
        r: {"base_url": "http://fake/v1", "model": f"{r}-model"}
        for r in ("fast", "reasoner", "writer")
    },
    "priority": {"enabled": True, "interactive": 0, "batch": 10},
    "timeout_s": 5,
    "seed": 7,
    "extra_body": {},
}


def claim(template: str, *ids: str) -> Json:
    return {"template": template, "evidence_ids": list(ids)}


GOOD = claim("Received {{T1.inbound_usd}}.", "T1")
BAD = claim("Received $500.", "T1")
FINDINGS = {"findings": [{**GOOD, "severity": "low"}]}
SECTIONS = ("who", "what", "when", "where", "why", "how")


def decide(action: str, rationale: Json = GOOD) -> Json:
    return {"rationale": [rationale], "typology": "other", "action": action}


def sar(text: Json = GOOD) -> Json:
    return dict.fromkeys(SECTIONS, text)


def same(index: int, verdict: str = "same") -> Json:
    return {"index": index, "agrees_on": [], "differs_on": [], "verdict": verdict}


class FakeServer:
    """Answers by node. A list is used up one answer at a time; the last one repeats.

    An int answers with that HTTP status.
    """

    def __init__(self, **answers: Any) -> None:
        self.answers: Json = {
            "txn_analyst": FINDINGS,
            "network_analyst": FINDINGS,
            "screening": {"sanctions": [], "media": []},
            "decision": decide("close"),
            "sar_writer": sar(),
            **answers,
        }
        self.requests: dict[str, list[Json]] = defaultdict(list)
        self.headers: list[httpx.Headers] = []
        self.records: list[Record] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        node = request.headers["X-Agent-Node"]
        self.requests[node].append(json.loads(request.content))
        self.headers.append(request.headers)
        answer = self.answers[node]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, int):
            return httpx.Response(answer, json={"error": {"message": "fake"}})
        text = answer if isinstance(answer, str) else json.dumps(answer)
        message = {"role": "assistant", "content": text}
        return httpx.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "fake",
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 9,
                    "completion_tokens": 1,
                    "total_tokens": 10,
                },
            },
        )

    def llm(self) -> LLM:
        return LLM(CONFIG, self.records.append, httpx.MockTransport(self))

    def calls(self, node: str) -> int:
        return len(self.requests[node])


class FakeTools:
    def __init__(self, listed: int = 0, news: tuple[str, ...] = ()) -> None:
        self.listed = listed
        self.news = news

    def alert(self, alert_id: str) -> Json:
        return {"rule": "R2", "window_start": "2022-09-01", "window_end": "2022-09-04"}

    async def gather(self, group: Gather, alert_id: str, log: EvidenceLog) -> None:
        add: Callable[..., Any] = log.add
        if group == "case_facts":
            add("txn", "window_aggregates", {}, {"inbound_usd": 500.0})
            add("kyc", "kyc_profile", {}, {"customer_type": "individual"})
        elif group == "txn":
            add("txn", "pass_through", {}, {"ach_inbound_usd": 500.0})
        elif group == "network":
            add("graph", "follow_money", {}, {"cycle_count": 0})
        else:
            add("identity", "identity", {}, {"name": "Zed Secret", "country": "Narnia"})
            names = [{"listed_name": "Zed Secret"}] * self.listed
            value = {"candidate_count": self.listed, "candidates": names}
            add("sanctions", "sanctions_match", {}, value)
            items = [{"headline": h} for h in self.news]
            add("media", "media_search", {}, {"item_count": len(items), "items": items})
