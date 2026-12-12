"""Follow-up questions about a case (`ask`, spec 11).

The model either answers with cited claims or asks for one lookup from a fixed list,
which code runs. At most `MAX_LOOKUPS` lookups per question. The answer never changes
the case: the decision and report stay as they are.
"""

from collections.abc import Sequence
from typing import Any

from pydantic import Field

from aml_agents.citations import check_claims
from aml_agents.graph.nodes import (
    Tools,
    case_bundle,
    citable,
    confirmed_only,
    evidence_of,
)
from aml_agents.graph.state import CaseState
from aml_agents.llm import LLM, CallContext, LLMFailure, build_messages
from aml_agents.sar import split_claims
from aml_agents.schemas import Claim, Evidence, Strict
from aml_agents.tools.base import EvidenceLog
from aml_agents.tools.lookup import LookupName

MAX_LOOKUPS = 3
Json = dict[str, Any]


class Lookup(Strict):
    tool: LookupName
    account: str = Field(max_length=40)


class AskTurn(Strict):
    """Either a lookup to run, or the answer."""

    lookup: Lookup | None
    answer: list[Claim] = Field(max_length=4)


def _problems(turn: AskTurn, evidence: Sequence[Evidence], can_look: bool) -> list[str]:
    if turn.lookup is not None:
        if can_look:
            return []
        return ["no lookups are left: set lookup to null and answer with what you have"]
    if not turn.answer:
        return ["answer is empty: answer the question, or say what the evidence lacks"]
    report = check_claims(turn.answer, evidence)
    return [f"claim {i.claim + 1} {i.problem}" for i in report.issues]


async def answer_question(
    llm: LLM, tools: Tools, state: CaseState, question: str
) -> Json:
    """The answer as sentences with their evidence, and what was looked up."""
    log = EvidenceLog(confirmed_only(evidence_of(state)))
    first_new = len(log.items)
    lookups: list[Json] = []
    ctx = CallContext(state["case_id"], "interactive", "live")
    for run in range(MAX_LOOKUPS + 1):
        can_look = run < MAX_LOOKUPS
        node_input: Json = {
            "question": question,
            "evidence": citable(log.items),
            "lookups_left": MAX_LOOKUPS - run,
            "lookups_so_far": lookups,
        }
        evidence = list(log.items)
        try:
            turn, problems = await llm.call(
                ctx,
                "ask",
                "reasoner",
                build_messages("ask", case_bundle(state), node_input),
                AskTurn,
                600,
                lambda t, e=evidence, c=can_look: _problems(t, e, c),  # type: ignore[misc]
            )
        except LLMFailure as error:
            return _result(question, [], log, first_new, lookups, str(error))
        if turn.lookup is not None and can_look and not problems:
            request = turn.lookup
            problem = await tools.lookup(
                request.tool, request.account, state["alert_id"], log
            )
            lookups.append({**request.model_dump(), "problem": problem})
            continue
        kept = [c for c in turn.answer if check_claims([c], evidence).passed]
        rendered = check_claims(kept, evidence).rendered
        sentences = split_claims("answer", kept, rendered)
        problem = "; ".join(problems) if problems and not sentences else None
        return _result(question, sentences, log, first_new, lookups, problem)
    raise AssertionError("unreachable: the last turn always answers")


def _result(
    question: str,
    sentences: list[Json],
    log: EvidenceLog,
    first_new: int,
    lookups: list[Json],
    problem: str | None,
) -> Json:
    return {
        "question": question,
        "answer": sentences,
        "answered": bool(sentences),
        "problem": problem,
        "lookups": lookups,
        "evidence": [e.model_dump(mode="json") for e in log.items[first_new:]],
    }
