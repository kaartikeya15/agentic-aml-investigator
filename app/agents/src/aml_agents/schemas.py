"""Evidence, findings and claims (spec 11)."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Source = Literal["txn", "kyc", "graph", "identity", "sanctions", "media"]
# Ids are numbered per source, so parallel analysts can't hand out the same one.
ID_PREFIX: dict[Source, str] = {
    "txn": "T",
    "kyc": "K",
    "graph": "G",
    "identity": "I",
    "sanctions": "S",
    "media": "M",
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


class Claim(Strict):
    """A sentence whose numbers are placeholders such as {{T1.inbound_usd}}."""

    template: str
    evidence_ids: list[str] = Field(min_length=1)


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
    findings: list[Finding] = Field(min_length=1, max_length=4)


class MatchVerdict(Strict):
    """Is a sanctions candidate or news item about our customer?

    The details are compared field by field first, so the verdict follows from them.
    """

    index: int = Field(ge=0)
    agrees_on: list[Literal["dob", "age", "country", "city", "occupation_or_industry"]]
    differs_on: list[Literal["dob", "age", "country", "city", "occupation_or_industry"]]
    verdict: Verdict


class ScreeningResult(Strict):
    sanctions: list[MatchVerdict]
    media: list[MatchVerdict]


class Decision(Strict):
    rationale: list[Claim] = Field(min_length=1, max_length=5)
    typology: Typology
    action: Literal["close", "escalate"]


class SarDraft(Strict):
    """The six questions a SAR narrative answers, read in this order."""

    who: Claim
    what: Claim
    when: Claim
    where: Claim
    why: Claim
    how: Claim

    def claims(self) -> list[Claim]:
        return [self.who, self.what, self.when, self.where, self.why, self.how]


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
