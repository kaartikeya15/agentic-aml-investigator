"""Evidence, findings and claims (spec 11)."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Source = Literal["txn", "kyc", "graph", "sanctions", "media"]
# Ids are numbered per source, so parallel analysts can't hand out the same one.
ID_PREFIX: dict[Source, str] = {
    "txn": "T",
    "kyc": "K",
    "graph": "G",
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
