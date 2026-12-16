"""The factual sections of a SAR, written by code (spec 11).

The writer model only explains what is suspicious and why. Who, when, where and how the
money moved are facts, so code writes them from fixed sentences. The sentences use the
same placeholders as the model's claims and go through the same citation check, and one
whose value is missing is left out.
"""

import re
from collections.abc import Callable, Sequence
from typing import Any

from aml_agents.citations import check_claims
from aml_agents.schemas import Claim, Evidence

Values = dict[str, dict[str, Any]]
Json = dict[str, Any]
Sentence = tuple[str, str, Callable[[Values], bool] | None]
ORDER = ("who", "what", "when", "where", "why", "how")
SENTENCES: list[Sentence] = [
    ("who", "Customer: {identity.name}, account {identity.account_id}.", None),
    ("who", "Customer type: {kyc_profile.customer_type}.", None),
    ("who", "Declared business: {kyc_profile.occupation_or_industry}.", None),
    ("who", "Customer since {kyc_profile.onboarded_date}.", None),
    ("who", "Risk rating: {kyc_profile.risk_rating}.", None),
    (
        "when",
        "Alert period: {window_aggregates.alert_start_date} to "
        "{window_aggregates.alert_end_date}.",
        None,
    ),
    (
        "when",
        "First and last payment in the period: {window_aggregates.first_date} and "
        "{window_aggregates.last_date}.",
        None,
    ),
    ("where", "Customer location: {identity.city}, {identity.country}.", None),
    (
        "where",
        "Senders: {window_aggregates.sender_count}. Recipients: "
        "{window_aggregates.recipient_count}.",
        None,
    ),
    (
        "how",
        "Money in: {window_aggregates.inbound_usd}, in payments: "
        "{window_aggregates.inbound_count}.",
        None,
    ),
    (
        "how",
        "Money out: {window_aggregates.outbound_usd}, in payments: "
        "{window_aggregates.outbound_count}.",
        None,
    ),
    (
        "how",
        "Share of payments by ACH: {window_aggregates.ach_share}. In cash: "
        "{window_aggregates.cash_share}.",
        None,
    ),
    (
        "how",
        "ACH money in: {pass_through.ach_inbound_usd}. ACH money out: "
        "{pass_through.ach_outbound_usd}.",
        lambda v: bool(
            v["pass_through"].get("ach_inbound_usd")
            or v["pass_through"].get("ach_outbound_usd")
        ),
    ),
    (
        "how",
        "Median time ACH money stayed in the account: "
        "{pass_through.median_hold_hours} hours.",
        None,
    ),
    (
        "how",
        "Cash deposits just below the {cash_structuring.threshold_usd} reporting "
        "threshold: {cash_structuring.near_threshold_count}, totalling "
        "{cash_structuring.near_threshold_total_usd}.",
        lambda v: bool(v["cash_structuring"].get("near_threshold_count")),
    ),
    (
        "how",
        "Loops of payments that returned money to the account: "
        "{follow_money.cycle_count}. For example: {follow_money.cycles.0.route}.",
        lambda v: bool(v["follow_money"].get("cycle_count")),
    ),
    (
        "how",
        "Longest chain of similar payments through the account: "
        "{follow_money.longest_chain_payment_count} payments long.",
        lambda v: v["follow_money"].get("chain_pattern") == "unusually long",
    ),
]
FIELD = re.compile(r"\{(\w+)\.([\w.]+)\}")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def fact_sentences(evidence: Sequence[Evidence]) -> list[Json]:
    """Rendered fact sentences that pass the check, with their evidence."""
    ids = {e.tool: e.evidence_id for e in evidence}
    values: Values = {e.tool: e.value for e in evidence}
    found: list[Json] = []
    for section, text, applies in SENTENCES:
        tools = {tool for tool, _ in FIELD.findall(text)}
        if not tools <= ids.keys() or (applies and not applies(values)):
            continue
        template = FIELD.sub(lambda m: f"{{{{{ids[m[1]]}.{m[2]}}}}}", text)
        claim = Claim(template=template, evidence_ids=sorted(ids[t] for t in tools))
        report = check_claims([claim], evidence)
        if report.passed:
            found.append(sentence(section, report.rendered[0], claim, "code"))
    return found


def sentence(section: str, text: str, claim: Claim, written_by: str) -> Json:
    return {
        "section": section,
        "text": text,
        "evidence_ids": claim.evidence_ids,
        "written_by": written_by,
    }


def split_claims(
    section: str, claims: Sequence[Claim], rendered: Sequence[str]
) -> list[Json]:
    """The model's claims as single sentences, each keeping its claim's evidence."""
    return [
        sentence(section, part, claim, "model")
        for claim, text in zip(claims, rendered, strict=True)
        for part in SENTENCE_END.split(text.strip())
        if part
    ]


def salvage(
    section: str, claim: Claim, fallback: Sequence[Claim], evidence: Sequence[Evidence]
) -> list[Json]:
    """What can be kept of a section that still fails after every rewrite.

    Its sentences that pass on their own, or else the decision's checked claims.
    """
    parts = SENTENCE_END.split(claim.template.strip())
    sentences = [
        Claim.model_validate({"template": p, "evidence_ids": claim.evidence_ids})
        for p in parts
        if p
    ]
    for candidates in (sentences, fallback):
        good = [c for c in candidates if check_claims([c], evidence).passed]
        if good:
            return split_claims(section, good, check_claims(good, evidence).rendered)
    return []


def assemble(sentences: Sequence[Json]) -> list[Json]:
    """Sentences in the usual section order.

    A sentence already used in an earlier section is left out, unless that would
    leave its section empty.
    """
    kept: list[Json] = []
    seen: set[str] = set()
    for section in ORDER:
        mine = [s for s in sentences if s["section"] == section]
        new = [s for s in mine if s["text"] not in seen]
        seen.update(s["text"] for s in mine)
        kept += new or mine
    return kept


def as_text(report: Sequence[Json]) -> str:
    """One paragraph per section, such as "Who: ..."."""
    paragraphs: dict[str, list[str]] = {}
    for s in report:
        paragraphs.setdefault(s["section"], []).append(s["text"])
    return "\n".join(
        f"{section.capitalize()}: {' '.join(texts)}"
        for section, texts in paragraphs.items()
    )
