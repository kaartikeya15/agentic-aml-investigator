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
MAX_EARLIER = 4  # lookups from earlier questions the model still sees
Json = dict[str, Any]


class Lookup(Strict):
    tool: LookupName
    account: str = Field(max_length=40)


class AskTurn(Strict):
    """Either a lookup to run, or the answer."""

    lookup: Lookup | None
    answer: list[Claim] = Field(max_length=2)


def _unused(claims: Sequence[Claim], found: dict[str, str]) -> list[str]:
    """Looking an account up and then quoting another one's figures is a mistake the
    citation check can't see, so an answer has to cite what was looked up for it."""
    cited = {i for c in claims for i in c.evidence_ids}
    if not found or cited & found.keys():
        return []
    return [
        f"the answer does not use {i}, which is what was looked up about {account}; "
        f"other evidence is about other accounts, so take {account}'s figures from {i}"
        for i, account in found.items()
    ]


def _problems(
    turn: AskTurn, evidence: Sequence[Evidence], can_look: bool, found: dict[str, str]
) -> list[str]:
    if turn.lookup is not None:
        if can_look:
            return []
        return ["no lookups are left: set lookup to null and answer with what you have"]
    if not turn.answer:
        return ["answer is empty: answer the question, or say what the evidence lacks"]
    report = check_claims(turn.answer, evidence)
    issues = [f"claim {i.claim + 1} {i.problem}" for i in report.issues]
    return issues + _unused(turn.answer, found)


async def answer_question(
    llm: LLM,
    tools: Tools,
    state: CaseState,
    question: str,
    earlier: Sequence[Evidence] = (),
) -> Json:
    """The answer as sentences with their evidence, and what was looked up.

    `earlier` is what previous questions on this case added. It keeps its ids, so an id
    means one thing for the whole case, and it can be cited again.
    """
    known = [*confirmed_only(evidence_of(state)), *earlier]
    log = EvidenceLog(known)
    first_new = len(log.items)
    if not any(e.tool == "who_paid_whom" for e in known):
        await tools.gather("question", state["alert_id"], log)
    hidden = _too_old(earlier)
    lookups: list[Json] = []
    found: dict[str, str] = {}  # evidence id of each lookup, and its account
    ctx = CallContext(state["case_id"], "interactive", "live")
    for run in range(MAX_LOOKUPS + 1):
        can_look = run < MAX_LOOKUPS
        evidence = [e for e in log.items if e.evidence_id not in hidden]
        node_input: Json = {
            "question": question,
            "evidence": citable(evidence),
            "lookups_left": MAX_LOOKUPS - run,
            "lookups_so_far": lookups,
            "looked_up": [{"account": a, "evidence": i} for i, a in found.items()],
        }
        try:
            turn, problems = await llm.call(
                ctx,
                "ask",
                "reasoner",
                build_messages("ask", case_bundle(state), node_input),
                AskTurn,
                600,
                lambda t, e=evidence, c=can_look: _problems(t, e, c, found),  # type: ignore[misc]
            )
        except LLMFailure as error:
            return _result(question, [], log, first_new, lookups, str(error))
        if turn.lookup is not None and can_look and not problems:
            request = turn.lookup
            before = len(log.items)
            problem = await tools.lookup(
                request.tool, request.account, state["alert_id"], log
            )
            lookups.append({**request.model_dump(), "problem": problem})
            found.update({e.evidence_id: request.account for e in log.items[before:]})
            continue
        kept = [c for c in turn.answer if check_claims([c], evidence).passed]
        if _unused(kept, found):
            kept = []  # no answer is better than one about the wrong account
        rendered = check_claims(kept, evidence).rendered
        sentences = split_claims("answer", kept, rendered)
        problem = "; ".join(problems) if problems and not sentences else None
        return _result(question, sentences, log, first_new, lookups, problem)
    raise AssertionError("unreachable: the last turn always answers")


def _too_old(earlier: Sequence[Evidence]) -> set[str]:
    """Earlier lookups to leave out, so many questions still fit the model's context."""
    lookups = [e.evidence_id for e in earlier if e.tool != "who_paid_whom"]
    return set(lookups[:-MAX_EARLIER])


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
