"""Citation check: every claim cites real evidence and code writes every number.

Pure code (spec 11). `check_claims` reports problems in words the writer model can act
on, and renders the claims that pass.
"""

import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any

from aml_agents.schemas import CitationIssue, CitationReport, Claim, Evidence

PLACEHOLDER = re.compile(r"\{\{\s*([A-Z]+\d+)\.(\w+(?:\.\w+)*)\s*\}\}")
# "one" is left out: it is rarely a quantity ("one of", "no one").
NUMBER_WORDS = re.compile(
    r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen"
    r"|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty"
    r"|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|dozens?|twice"
    r"|half|double|triple)\b",
    re.IGNORECASE,
)
NUMBER_VALUES = dict(
    two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10, eleven=11,
    twelve=12, thirteen=13, fourteen=14, fifteen=15, sixteen=16, seventeen=17,
    eighteen=18, nineteen=19, twenty=20,
)  # fmt: skip
WRITTEN_NUMBER = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")
GAP = re.compile(r"\s[.,;:)]|\s$")
# Longer than any English word, even with punctuation attached.
RUN_TOGETHER = re.compile(r"[A-Za-z,.;:'()/&$-]{26,}")


# The opposite of what code counted: "fan-out" for many senders and few recipients.
FAN = re.compile(r"\bfan(?:ning|ned|s)?[ -]?(in|out)\b", re.IGNORECASE)
NEGATION = re.compile(r"\b(no|not|nor|neither|never|without|rather)\b|n't", re.I)
OTHER_ACCOUNT = ("account_activity", "payments_with", "path_to")


class UnknownField(Exception):
    pass


def lookup(value: dict[str, Any], path: str) -> Any:
    """Follow a dotted path such as `cycles.0.total_usd` to a single value."""
    current: Any = value
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif (
            isinstance(current, list) and part.isdecimal() and int(part) < len(current)
        ):
            current = current[int(part)]
        else:
            raise UnknownField(f"has no field {path}; leave that fact out")
    if current is None:
        raise UnknownField(f"has no value for {path}; leave that fact out")
    if isinstance(current, dict | list):
        raise UnknownField(f"field {path} is not a single value")
    return current


def format_value(field: str, value: Any) -> str:
    """Format by the field's suffix: _usd, _share, _hours, _ratio."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int | float):
        if field.endswith("_usd"):
            return f"${value:,.2f}"
        if field.endswith("_share"):
            return f"{value:.0%}"
        if field.endswith("_ratio"):
            return f"{value:,.1f}"
        return f"{value:,}" if isinstance(value, int) else f"{value:,.1f}"
    return str(value)


def placeholders(evidence: Evidence) -> dict[str, str]:
    """Every value a claim can use, keyed by its placeholder, as it will be rendered.

    Empty values are left out, so the model can't refer to them.
    """
    found: dict[str, str] = {}

    def walk(path: str, value: Any) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                walk(f"{path}.{key}", inner)
        elif isinstance(value, list):
            for i, inner in enumerate(value):
                walk(f"{path}.{i}", inner)
        elif value is not None:
            name = path.rsplit(".", 1)[-1]
            found["{{" + path + "}}"] = format_value(name, value)

    walk(evidence.evidence_id, evidence.value)
    return found


def check_claim(claim: Claim, evidence: dict[str, Evidence]) -> tuple[list[str], str]:
    """Problems with one claim, and its rendered text."""
    problems = [
        f"cites {i}, which does not exist"
        for i in claim.evidence_ids
        if i not in evidence
    ]
    if not claim.evidence_ids:
        problems.append("cites no evidence")

    def render(match: re.Match[str]) -> str:
        evidence_id, path = match.groups()
        if evidence_id not in claim.evidence_ids:
            problems.append(f"uses {evidence_id} without listing it in evidence_ids")
        if evidence_id not in evidence:
            if evidence_id not in claim.evidence_ids:
                problems.append(f"uses {evidence_id}, which does not exist")
            return match.group(0)
        try:
            found = lookup(evidence[evidence_id].value, path)
        except UnknownField as error:
            problems.append(f"{evidence_id} {error}")
            return match.group(0)
        return format_value(path.rsplit(".", 1)[-1], found)

    text = PLACEHOLDER.sub(render, claim.template)
    prose = PLACEHOLDER.sub(" ", claim.template)
    if "{{" in prose or "}}" in prose:
        problems.append("has a malformed placeholder; write {{ID.field}}")
    elif any(c.isnumeric() for c in prose):
        numbers = [n.strip(",.") for n in WRITTEN_NUMBER.findall(prose)]
        problems.append(
            "writes a number directly; use a placeholder instead"
            + _suggest(numbers, claim, evidence)
        )
    if GAP.search(claim.template):
        problems.append("leaves a gap where a value should be; use a placeholder")
    if RUN_TOGETHER.search(prose):
        problems.append("runs words together; separate them with spaces")
    if word := NUMBER_WORDS.search(prose):
        value = str(NUMBER_VALUES.get(word.group(0).lower(), ""))
        problems.append(
            f'writes "{word.group(0)}"; use a placeholder for quantities'
            + _suggest([value], claim, evidence)
        )
    if problem := _wrong_fan(prose, claim, evidence):
        problems.append(problem)
    return problems, text


def _suggest(numbers: list[str], claim: Claim, evidence: dict[str, Evidence]) -> str:
    """The placeholders that hold a number the model wrote out. Told only to use "a
    placeholder", it tends to write the same number again."""
    wanted = {n for n in numbers if n}
    cited = [evidence[i] for i in claim.evidence_ids if i in evidence]
    same = [p for e in cited for p, v in placeholders(e).items() if v in wanted]
    return f", such as {' or '.join(same[:3])}" if same else ""


def _wrong_fan(prose: str, claim: Claim, evidence: dict[str, Evidence]) -> str | None:
    """A claim that the customer's payments fan the opposite way to the counts."""
    said = {m.lower() for m in FAN.findall(prose)}
    if len(said) != 1 or NEGATION.search(prose):
        return None
    if any(
        evidence[i].tool in OTHER_ACCOUNT for i in claim.evidence_ids if i in evidence
    ):
        return None  # may describe the other account
    way = said.pop()
    for e in evidence.values():
        pattern = str(e.value.get("counterparty_pattern", ""))
        if e.tool == "window_aggregates" and f"not fan-{way}" in pattern:
            return f"has the direction wrong: {e.evidence_id} shows {pattern}"
    return None


def check_claims(
    claims: Sequence[Claim], evidence: Iterable[Evidence]
) -> CitationReport:
    by_id = {e.evidence_id: e for e in evidence}
    issues: list[CitationIssue] = []
    rendered: list[str] = []
    for i, claim in enumerate(claims):
        problems, text = check_claim(claim, by_id)
        issues += [CitationIssue(claim=i, problem=p) for p in problems]
        rendered.append(text)
    return CitationReport(issues=issues, rendered=rendered)


def unused(claims: Sequence[Claim], found: dict[str, str]) -> list[str]:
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
