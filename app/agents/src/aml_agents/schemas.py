"""Evidence, findings and claims (spec 11)."""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Source = Literal["txn", "kyc", "graph", "identity", "sanctions", "media", "history"]
# Ids are numbered per source, so parallel analysts can't hand out the same one.
ID_PREFIX: dict[Source, str] = {
    "txn": "T",
    "kyc": "K",
    "graph": "G",
    "identity": "I",
    "sanctions": "S",
    "media": "M",
    "history": "H",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Evidence(Strict):
    """A fact computed by a tool. Claims refer to fields of `value`."""

    evidence_id: str
    source: Source
    tool: str
    ref: dict[str, Any]
    value: dict[str, Any]


PLACEHOLDER_ID = re.compile(r"\{\{\s*([A-Z]+\d+)\.")
# Sent to the server, which then can't generate a digit outside a placeholder. Only
# plain letters and punctuation are allowed, or a model may switch to another script's
# numerals. A model that wants to write a digit may instead leave a gap, produce spaces
# until it runs out of tokens, or run words together. So words are separated by single
# spaces, can't start with a comma or full stop, and are limited in number and length.
# Not validated here: the citation check does that, with clearer messages.
MAX_WORDS = 90
MAX_WORD_PARTS = 25
_PLACEHOLDER = r"\{\{[A-Z][0-9]{1,2}(\.[a-z_]+|\.[0-9]{1,2}){1,4}\}\}"
_WORD = (
    rf"([A-Za-z'(/&-]|{_PLACEHOLDER})"
    rf"([A-Za-z,.;:'()/&-]|{_PLACEHOLDER}){{0,{MAX_WORD_PARTS - 1}}}"
)
TEMPLATE_PATTERN = f"^{_WORD}( {_WORD}){{0,{MAX_WORDS - 1}}}$"


class Claim(Strict):
    """A sentence whose numbers are placeholders such as {{T1.inbound_usd}}."""

    template: str = Field(json_schema_extra={"pattern": TEMPLATE_PATTERN})
    evidence_ids: list[str] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _placeholders_are_citations(cls, data: Any) -> Any:
        """Evidence used in the template counts as cited, listed or not."""
        if not isinstance(data, dict):
            return data
        ids, template = data.get("evidence_ids"), data.get("template")
        if not isinstance(ids, list) or not isinstance(template, str):
            return data
        used = PLACEHOLDER_ID.findall(template)
        return {**data, "evidence_ids": list(dict.fromkeys([*ids, *used]))}


class Finding(Claim):
    severity: Literal["low", "medium", "high"]


class CitationIssue(Strict):
    claim: int
    problem: str


class CitationReport(Strict):
    issues: list[CitationIssue]
    rendered: list[str]

    @property
    def passed(self) -> bool:
        return not self.issues


Typology = Literal[
    "structuring",
    "pass-through",
    "fan-in",
    "fan-out",
    "cycle",
    "scatter-gather",
    "gather-scatter",
    "bipartite",
    "stack",
    "profile-mismatch",
    "other",
    "none",
]
Verdict = Literal["same", "different", "unclear"]


class AnalystReport(Strict):
    findings: list[Finding] = Field(min_length=1, max_length=3)


class NewsReading(Strict):
    """What one news item says about its subject. Code compares it with the customer."""

    index: int = Field(ge=0)
    city_in_item: str | None
    age_in_item: int | None
    activity_in_item: str | None
    same_name: bool
    same_activity: bool


class ScreeningResult(Strict):
    items: list[NewsReading]


class Decision(Strict):
    rationale: list[Claim] = Field(min_length=1, max_length=4)
    typology: Typology
    action: Literal["close", "escalate"]


class SarDraft(Strict):
    """The writer's part of a SAR. Code writes who, when, where and how (`sar.py`)."""

    what: Claim
    why: Claim

    def claims(self) -> list[Claim]:
        return [self.what, self.why]


class Review(Strict):
    """What the investigator decided in `human_review`."""

    action: Literal["approve", "edit", "override"]
    reviewer: str = Field(min_length=1)
    reason: str = ""
    edited_text: str | None = None

    @model_validator(mode="after")
    def _complete(self) -> "Review":
        if self.action == "override" and not self.reason.strip():
            raise ValueError("an override needs a reason")
        if self.action == "edit" and not (self.edited_text or "").strip():
            raise ValueError("an edit needs the edited text")
        return self
