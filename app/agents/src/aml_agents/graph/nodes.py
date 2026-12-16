"""The graph's nodes. LLM nodes run their tools first, then make one structured call."""

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from langgraph.types import interrupt

from aml_agents.citations import check_claims, placeholders
from aml_agents.graph.state import CaseState, Json
from aml_agents.llm import LLM, CallContext, LLMFailure, build_messages
from aml_agents.risk import RiskModel, risk_features, similar_alerts
from aml_agents.sar import as_text, assemble, fact_sentences, salvage, split_claims
from aml_agents.schemas import (
    AnalystReport,
    Claim,
    Decision,
    Evidence,
    NewsReading,
    Review,
    SarDraft,
    ScreeningResult,
)
from aml_agents.tools.base import EvidenceLog
from aml_agents.tools.lookup import LookupName
from aml_agents.tools.screening import (
    news_verdict,
    normalize,
    sanctions_verdict,
)

MAX_REWRITES = 2
RULE_TYPOLOGIES = {
    "R1": ["structuring"],
    "R2": ["pass-through", "cycle", "stack"],
    "R3": ["fan-in", "fan-out", "gather-scatter"],
    "R4": ["profile-mismatch"],
}
Update = dict[str, Any]
Gather = Literal["case_facts", "txn", "network", "screening", "question"]


class Tools(Protocol):
    """Runs a group of tools for an alert. Tests replace it."""

    def alert(self, alert_id: str) -> Json: ...

    async def gather(self, group: Gather, alert_id: str, log: EvidenceLog) -> None: ...

    async def lookup(
        self, tool: LookupName, account: str, alert_id: str, log: EvidenceLog
    ) -> str | None:
        """Add a follow-up lookup's evidence to `log`, or return why it couldn't run."""
        ...


def dump(evidence: Sequence[Evidence]) -> list[Json]:
    return [e.model_dump(mode="json") for e in evidence]


def evidence_of(state: CaseState, *sources: str) -> list[Evidence]:
    """Evidence so far, in a stable order, optionally only from some sources."""
    items = [Evidence(**e) for e in state["evidence"]]
    kept = [e for e in items if not sources or e.source in sources]
    return sorted(kept, key=lambda e: (e.source, int(e.evidence_id[1:])))


def citable(evidence: Sequence[Evidence]) -> list[Json]:
    """Evidence for nodes that write claims: values listed by their placeholder."""
    return [
        {"id": e.evidence_id, "tool": e.tool, "values": placeholders(e)}
        for e in evidence
    ]


def confirmed_only(evidence: Sequence[Evidence]) -> list[Evidence]:
    """Evidence without the matches that screening didn't confirm.

    A report must not cite news or a sanctions entry about someone else. Positions are
    kept, so placeholders still point at the same items.
    """
    outcome = next((e for e in evidence if e.tool == "screening_outcome"), None)
    verdicts = outcome.ref["verdicts"] if outcome else {"sanctions": [], "media": []}
    lists = {
        "sanctions_match": ("candidates", verdicts["sanctions"]),
        "media_search": ("items", verdicts["media"]),
    }
    kept = []
    for e in evidence:
        if e.tool in lists:
            key, judged = lists[e.tool]
            same = {v["index"] for v in judged if v["verdict"] == "same"}
            found = [x if i in same else None for i, x in enumerate(e.value[key])]
            e = e.model_copy(update={"value": {key: found}})
        kept.append(e)
    return kept


def case_bundle(state: CaseState) -> Json:
    """Facts every node of a case starts with, byte-identical for all of them."""
    facts = [
        e for e in evidence_of(state) if e.tool in ("window_aggregates", "kyc_profile")
    ]
    return {"alert": state["alert"], "evidence": citable(facts)}


def context(state: CaseState) -> CallContext:
    return CallContext(state["case_id"], state["priority"], state["run_mode"])  # type: ignore[arg-type]


def citation_problems(claims: Sequence[Claim], evidence: list[Evidence]) -> list[str]:
    report = check_claims(claims, evidence)
    return [f"claim {i.claim + 1} {i.problem}" for i in report.issues]


@dataclass
class Nodes:
    llm: LLM
    tools: Tools
    risk: RiskModel
    config: dict[str, Any]
    finalized: Callable[[CaseState], None] = lambda _: None

    async def intake(self, state: CaseState) -> Update:
        """Code only: the rule that fired gives the typologies to look for."""
        alert = self.tools.alert(state["alert_id"])
        log = EvidenceLog()
        await self.tools.gather("case_facts", state["alert_id"], log)
        return {
            "alert": alert,
            "typology_hypotheses": RULE_TYPOLOGIES[alert["rule"]],
            "evidence": dump(log.items),
        }

    async def _gather(self, state: CaseState, group: Gather) -> list[Evidence]:
        log = EvidenceLog(evidence_of(state))
        before = len(log.items)
        await self.tools.gather(group, state["alert_id"], log)
        return [Evidence(**e) for e in dump(log.items[before:])]

    async def _analyst(
        self, state: CaseState, node: str, group: Gather, max_tokens: int
    ) -> Update:
        new = await self._gather(state, group)
        facts = evidence_of(state)
        update: Update = {"evidence": dump(new)}
        try:
            report, problems = await self.llm.call(
                context(state),
                node,
                "reasoner",
                build_messages(
                    node,
                    case_bundle(state),
                    {
                        "evidence": citable(new),
                        "typology_hypotheses": state["typology_hypotheses"],
                    },
                ),
                AnalystReport,
                max_tokens,
                lambda r: citation_problems(r.findings, [*facts, *new]),
            )
        except LLMFailure as error:
            return {**update, "node_errors": {node: str(error)}}
        kept = [
            f for f in report.findings if not citation_problems([f], [*facts, *new])
        ]
        if not kept:
            return {**update, "node_errors": {node: "; ".join(problems)}}
        update["findings"] = [{"node": node, **f.model_dump()} for f in kept]
        return update

    async def txn_analyst(self, state: CaseState) -> Update:
        return await self._analyst(state, "txn_analyst", "txn", 800)

    async def network_analyst(self, state: CaseState) -> Update:
        return await self._analyst(state, "network_analyst", "network", 800)

    async def screening(self, state: CaseState) -> Update:
        """Sanctions are decided by code. The LLM reads news; code compares it."""
        new = await self._gather(state, "screening")
        by_tool = {e.tool: e.value for e in new}
        who = by_tool["identity"]
        listed = [
            {"index": i, "verdict": sanctions_verdict(c)}
            for i, c in enumerate(by_tool["sanctions_match"]["candidates"])
        ]
        items = by_tool["media_search"]["items"]

        def complete(r: ScreeningResult) -> list[str]:
            if sorted(x.index for x in r.items) != list(range(len(items))):
                return [f"items needs one entry for each index, 0 to {len(items) - 1}"]
            return [
                f"item {x.index}: {x.city_in_item} is not a city in that item's text"
                for x in r.items
                if x.city_in_item
                and normalize(x.city_in_item) not in normalize(items[x.index]["text"])
            ]

        readings: list[NewsReading] = []
        if items:
            try:
                result, problems = await self.llm.call(
                    context(state),
                    "screening",
                    "fast",
                    build_messages(
                        "screening",
                        case_bundle(state),
                        {
                            "customer": who,
                            "items": [
                                {
                                    "index": i,
                                    "headline": x["headline"],
                                    "text": x["text"],
                                }
                                for i, x in enumerate(items)
                            ],
                        },
                    ),
                    ScreeningResult,
                    900,
                    complete,
                )
            except LLMFailure as error:
                problems = [str(error)]
            if problems:
                errors = {"screening": "; ".join(problems)}
                return {"evidence": dump(new), "node_errors": errors}
            readings = sorted(result.items, key=lambda x: x.index)
        news = [{**x.model_dump(), "verdict": news_verdict(who, x)} for x in readings]

        def count(judged: list[Json], verdict: str) -> int:
            return sum(v["verdict"] == verdict for v in judged)

        # The decision sees this summary instead of names, countries and news text.
        confirmed = [items[v["index"]] for v in news if v["verdict"] == "same"]
        unclear = count(listed, "unclear") + count(news, "unclear")
        log = EvidenceLog(list(new))
        outcome = log.add(
            "sanctions",
            "screening_outcome",
            {"verdicts": {"sanctions": listed, "media": news}},
            {
                "sanctions_candidate_count": len(listed),
                "sanctions_same_person": count(listed, "same") > 0,
                "sanctions_unclear_count": count(listed, "unclear"),
                "news_item_count": len(items),
                "news_about_customer_count": len(confirmed),
                "adverse_news_about_customer": any(
                    is_adverse(x["headline"]) for x in confirmed
                ),
                "news_unclear_count": count(news, "unclear"),
            },
        )
        return {
            "evidence": dump([*new, outcome]),
            "flags": ["screening unclear"] if unclear else [],
        }

    async def aggregator(self, state: CaseState) -> Update:
        evidence = evidence_of(state)
        screened = next(
            (e.value for e in evidence if e.tool == "screening_outcome"), {}
        )
        features = risk_features(
            evidence,
            state["alert"]["rule"],
            screened.get("sanctions_same_person", False),
            screened.get("adverse_news_about_customer", False),
        )
        log = EvidenceLog(evidence)
        similar = similar_alerts(self.risk, features, log)
        return {
            "evidence": dump([similar]),
            "risk_score": similar.value["real_among_similar_alerts_share"],
            "risk_version": self.risk.version,
        }

    async def decision(self, state: CaseState) -> Update:
        # No identity, names or news text.
        seen = [
            e
            for e in evidence_of(state, "txn", "kyc", "graph", "sanctions", "history")
            if e.tool != "sanctions_match"
        ]
        forced = must_escalate(seen)
        in_bundle = {e["id"] for e in case_bundle(state)["evidence"]}
        findings = sorted(state.get("findings", []), key=lambda f: f["node"])
        try:
            decision, problems = await self.llm.call(
                context(state),
                "decision",
                "reasoner",
                build_messages(
                    "decision",
                    case_bundle(state),
                    {
                        "evidence": citable(
                            [e for e in seen if e.evidence_id not in in_bundle]
                        ),
                        "findings": findings,
                        "missing_sources": sorted(state.get("node_errors", {})),
                    },
                ),
                Decision,
                900,
                lambda d: citation_problems(d.rationale, seen),
            )
        except LLMFailure as error:
            decision, problems = None, []
            update: Update = {"node_errors": {"decision": str(error)}}
            if not forced:
                return {**update, "decision": None, "flags": ["no recommendation"]}
        else:
            update = {"flags": ["decision citations failed"] if problems else []}
        written = decision.rationale if decision else []
        claims = [*forced, *(c for c in written if not citation_problems([c], seen))]
        model_action = decision.action if decision else None
        update["decision"] = {
            "action": "escalate" if forced else model_action,
            "decided_by": "policy" if forced else "model",
            "model_action": model_action,
            "typology": decision.typology if decision else "other",
            "rationale": [c.model_dump() for c in claims],
            "rendered": check_claims(claims, seen).rendered,
        }
        return update

    async def close_memo(self, state: CaseState) -> Update:
        """Code only: the memo is the decision's checked rationale."""
        decision = state["decision"]
        assert decision is not None
        claims = [Claim(**c) for c in decision["rationale"]]
        report = split_claims("why", claims, decision["rendered"])
        lines = [f"- {s['text']}" for s in report]
        memo = "\n".join(["Recommended: close. No suspicious activity found.", *lines])
        return {
            "report": report,
            "report_text": memo,
            "auto_closed": self._can_auto_close(state),
        }

    def _can_auto_close(self, state: CaseState) -> bool:
        below = state["risk_score"] < self.config["auto_close_below"]
        return below and not state.get("node_errors") and not state.get("flags")

    async def sar_writer(self, state: CaseState) -> Update:
        decision = state["decision"]
        assert decision is not None
        in_bundle = {e["id"] for e in case_bundle(state)["evidence"]}
        node_input: Json = {
            "decision": {
                "typology": decision["typology"],
                "decided_by": decision["decided_by"],
                "rationale": _without_history(decision),
            },
            "evidence": citable(
                [
                    e
                    for e in confirmed_only(evidence_of(state))
                    # A SAR states facts about the customer, not a model's score.
                    if e.evidence_id not in in_bundle and e.source != "history"
                ]
            ),
        }
        reports = state.get("citation_reports", [])
        good: Json = {}
        if reports:
            # Faulty sections aren't shown, or the model tends to copy them.
            faulty = {i["section"] for i in reports[-1]["issues"]}
            good = {k: v for k, v in (state["draft"] or {}).items() if k not in faulty}
            node_input["sections_already_done"] = good
            node_input["fix_these_problems"] = [
                i["problem"] for i in reports[-1]["issues"]
            ]
        try:
            draft, _ = await self.llm.call(
                context(state),
                "sar_writer",
                "writer",
                build_messages("sar_writer", case_bundle(state), node_input),
                SarDraft,
                1500,
                temperature=0.2,
            )
        except LLMFailure as error:
            return {
                "draft": None,
                "node_errors": {"sar_writer": str(error)},
                "flags": ["no SAR draft"],
            }
        # A rewrite only replaces faulty sections, so it can't spoil the others.
        return {"draft": {**draft.model_dump(), **good}}

    async def citation_check(self, state: CaseState) -> Update:
        draft = SarDraft(**(state["draft"] or {}))
        usable = confirmed_only(evidence_of(state))
        report = check_claims(draft.claims(), usable)
        sections = list(SarDraft.model_fields)
        written = [
            s
            for section, claim, text in zip(
                sections, draft.claims(), report.rendered, strict=True
            )
            for s in split_claims(section, [claim], [text])
        ]
        sentences = assemble([*fact_sentences(usable), *written])
        issues = [
            {
                "section": sections[i.claim],
                "problem": f"{sections[i.claim]} {i.problem}",
            }
            for i in report.issues
        ]
        update: Update = {
            "citation_reports": [{"passed": report.passed, "issues": issues}],
            "report": sentences if report.passed else None,
            "report_text": as_text(sentences) if report.passed else None,
        }
        if issues and len(state.get("citation_reports", [])) >= MAX_REWRITES:
            # No rewrites are left. A report without the faulty sentences helps the
            # investigator more than no report, as long as it says so.
            faulty = {i["section"] for i in issues}
            reasons = [Claim(**c) for c in _without_history(state["decision"])]
            kept = [s for s in written if s["section"] not in faulty]
            for section, claim in zip(sections, draft.claims(), strict=True):
                if section in faulty:
                    kept += salvage(section, claim, reasons, usable)
            if {s["section"] for s in kept} == set(sections):
                sentences = assemble([*fact_sentences(usable), *kept])
                update["report"] = sentences
                update["report_text"] = as_text(sentences)
                update["flags"] = ["faulty sentences removed"]
            else:
                update["flags"] = ["citations failed"]
        return update

    async def human_review(self, state: CaseState) -> Update:
        # LangGraph re-runs this node on resume: nothing may happen before interrupt().
        answer = interrupt(
            {"case_id": state["case_id"], "flags": state.get("flags", [])}
        )
        return {"human_action": Review.model_validate(answer).model_dump()}

    async def finalize(self, state: CaseState) -> Update:
        recommended = (state.get("decision") or {}).get("action")
        review = state.get("human_action")
        if review is None:
            outcome = "closed"  # auto-close is the only way past human_review
        elif review["action"] == "override":
            outcome = "closed" if recommended == "escalate" else "escalated"
        else:
            outcome = "escalated" if recommended == "escalate" else "closed"
        update: Update = {
            "outcome": outcome,
            "qa_flag": review is None
            and sampled(state["case_id"], self.config["qa_sample_share"]),
        }
        if review and review["action"] == "edit":
            update["report_text"] = review["edited_text"]
        self.finalized({**state, **update})  # type: ignore[typeddict-item]
        return update


def _without_history(decision: Json | None) -> list[Json]:
    """The decision's claims that don't rest on how past alerts turned out."""
    claims: list[Json] = (decision or {}).get("rationale", [])
    return [c for c in claims if not any(i.startswith("H") for i in c["evidence_ids"])]


ADVERSE_WORDS = ("laundering", "fraud", "evasion", "charged", "investigation", "probe")


def is_adverse(headline: str) -> bool:
    return any(word in headline.lower() for word in ADVERSE_WORDS)


def must_escalate(evidence: Sequence[Evidence]) -> list[Claim]:
    """Bank policy, not a judgment: a confirmed match always goes to a person."""
    claims = []
    for e in evidence:
        if e.tool != "screening_outcome":
            continue
        if e.value["sanctions_same_person"]:
            text = "Screening confirmed that the customer is on the sanctions list."
            claims.append(Claim(template=text, evidence_ids=[e.evidence_id]))
        if e.value["adverse_news_about_customer"]:
            text = "Screening confirmed that adverse news is about this customer."
            claims.append(Claim(template=text, evidence_ids=[e.evidence_id]))
    return claims


def sampled(case_id: str, share: float) -> bool:
    """A repeatable pseudo-random choice, so resuming a case can't change it."""
    return int(hashlib.sha256(case_id.encode()).hexdigest()[:8], 16) / 2**32 < share


def after_decision(
    state: CaseState,
) -> Literal["close_memo", "sar_writer", "human_review"]:
    decision = state["decision"]
    if decision is None:
        return "human_review"
    return "sar_writer" if decision["action"] == "escalate" else "close_memo"


def after_close_memo(state: CaseState) -> Literal["finalize", "human_review"]:
    return "finalize" if state["auto_closed"] else "human_review"


def after_sar_writer(state: CaseState) -> Literal["citation_check", "human_review"]:
    return "human_review" if state["draft"] is None else "citation_check"


def after_citation_check(state: CaseState) -> Literal["sar_writer", "human_review"]:
    reports = state["citation_reports"]
    if reports[-1]["passed"] or len(reports) > MAX_REWRITES:
        return "human_review"
    return "sar_writer"
