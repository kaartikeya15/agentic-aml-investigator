"""A fake OpenAI-compatible server and fake tools: no model or database needed."""

import json
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import httpx2 as httpx

from aml_agents.graph.nodes import Gather
from aml_agents.llm import LLM, Record
from aml_agents.tools.base import EvidenceLog
from aml_agents.tools.lookup import LookupName

Json = dict[str, Any]
CONFIG: Json = {
    "roles": {
        r: {"base_url": "http://fake/v1", "model": f"{r}-model"}
        for r in ("fast", "reasoner", "writer")
    },
    "timeout_s": 5,
    "backoff_s": 0.01,
    "seed": 7,
    "extra_body": {},
}


def claim(template: str, *ids: str) -> Json:
    return {"template": template, "evidence_ids": list(ids)}


GOOD = claim("Received {{T1.inbound_usd}}.", "T1")
BAD = claim("Received $500.", "T1")
FINDINGS = {"findings": [{**GOOD, "severity": "low"}]}
SECTIONS = ("what", "why")


def decide(action: str, rationale: Json = GOOD) -> Json:
    return {"rationale": [rationale], "typology": "other", "action": action}


RULED_OUT = claim("See {{M1.items.1.headline}}.", "M1")
CONFIRMED = claim("See {{M1.items.0.headline}}.", "M1")


def sar(text: Json = GOOD) -> Json:
    return dict.fromkeys(SECTIONS, text)


def answer(*claims: Json, lookup: Json | None = None) -> Json:
    return {"lookup": lookup, "answer": list(claims) if claims or lookup else [GOOD]}


def news(index: int, city: str | None = "Narnia City") -> Json:
    """A reading of a news item. Narnia City is where the fake customer lives."""
    return {
        "index": index,
        "city_in_item": city,
        "age_in_item": None,
        "activity_in_item": None,
        "same_name": True,
        "same_activity": False,
    }


def read(*items: Json) -> Json:
    return {"items": list(items)}


class FakeServer:
    """Answers by node. A list is used up one answer at a time; the last one repeats.

    An int answers with that HTTP status.
    """

    def __init__(self, **answers: Any) -> None:
        self.answers: Json = {
            "txn_analyst": FINDINGS,
            "network_analyst": FINDINGS,
            "screening": {"items": []},
            "decision": decide("close"),
            "sar_writer": sar(),
            "ask": answer(),
            **answers,
        }
        self.requests: dict[str, list[Json]] = defaultdict(list)
        self.headers: list[httpx.Headers] = []
        self.records: list[Record] = []
        self.refusing: set[str] = set()  # models that answer "too many requests"

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        node = request.headers["X-Agent-Node"]
        self.requests[node].append(json.loads(request.content))
        self.headers.append(request.headers)
        if self.requests[node][-1]["model"] in self.refusing:
            return httpx.Response(429, json={"error": {"message": "busy"}})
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

    def llm(self, **config: Any) -> LLM:
        return LLM({**CONFIG, **config}, self.records.append, httpx.MockTransport(self))

    def calls(self, node: str) -> int:
        return len(self.requests[node])


class FakeTools:
    """`listed`: whether the date of birth matches, for each sanctions candidate."""

    def __init__(
        self, listed: tuple[bool | None, ...] = (), news: tuple[str, ...] = ()
    ) -> None:
        self.listed = listed
        self.news = news

    async def lookup(
        self, tool: LookupName, account: str, alert_id: str, log: EvidenceLog
    ) -> str | None:
        if account != "B2":
            return f"there is no account {account}"
        log.add("txn", tool, {}, {"account": account, "customer_paid_usd": 250.0})
        return None

    def alert(self, alert_id: str) -> Json:
        return {"rule": "R2", "window_start": "2022-09-01", "window_end": "2022-09-04"}

    async def gather(self, group: Gather, alert_id: str, log: EvidenceLog) -> None:
        add: Callable[..., Any] = log.add
        if group == "question":
            return
        if group == "case_facts":
            add("txn", "window_aggregates", {}, {"inbound_usd": 500.0})
            add("kyc", "kyc_profile", {}, {"customer_type": "individual"})
        elif group == "txn":
            add("txn", "pass_through", {}, {"ach_inbound_usd": 500.0})
        elif group == "network":
            add("graph", "follow_money", {}, {"cycle_count": 0})
        else:
            who = {"name": "Zed Secret", "city": "Narnia City", "age": 40}
            who["country"] = "Elsewhere Land"
            add("identity", "identity", {}, who)
            names = [
                {"listed_name": "Zed Secret", "dob_match": d, "country_match": True}
                for d in self.listed
            ]
            value = {"candidate_count": len(names), "candidates": names}
            add("sanctions", "sanctions_match", {}, value)
            text = "It happened in Narnia City, not in Elsewhere."
            items = [{"headline": h, "text": text} for h in self.news]
            add("media", "media_search", {}, {"item_count": len(items), "items": items})
