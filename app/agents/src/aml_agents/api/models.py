"""Request and response shapes of the API (spec 12).

The screen's TypeScript client is generated from the OpenAPI schema these produce, so
every field is typed.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from aml_agents.schemas import Evidence

CaseStatus = Literal[
    "queued", "running", "in_review", "closed", "escalated", "error", "timeout"
]


class AlertRow(BaseModel):
    alert_id: str
    account_id: str
    rule: str
    window_start: datetime
    window_end: datetime
    case_id: str | None = Field(description="The latest case for this alert, if any")
    status: CaseStatus | None
    qa_flag: bool
    updated_at: datetime | None


class AlertPage(BaseModel):
    items: list[AlertRow]
    total: int
    page: int
    page_size: int


class Queued(BaseModel):
    case_id: str
    alert_id: str
    status: CaseStatus


class BatchRequest(BaseModel):
    """Either a list of alerts, or how many alerts without a case to take."""

    alert_ids: list[str] | None = Field(default=None, max_length=500)
    count: int | None = Field(default=None, ge=1, le=500)
    rule: str | None = None


class Sentence(BaseModel):
    """One sentence of a report or answer, with the evidence it rests on."""

    section: str
    text: str
    evidence_ids: list[str]
    written_by: Literal["code", "model"]


class FindingView(BaseModel):
    node: str
    severity: Literal["low", "medium", "high"]
    text: str
    evidence_ids: list[str]


class DecisionView(BaseModel):
    action: Literal["close", "escalate"] | None
    decided_by: Literal["policy", "model"]
    model_action: Literal["close", "escalate"] | None
    typology: str
    rationale: list[Sentence]


class CitationIssueView(BaseModel):
    section: str
    problem: str


class CitationReportView(BaseModel):
    passed: bool
    issues: list[CitationIssueView]


class ReviewView(BaseModel):
    action: Literal["approve", "edit", "override"]
    reviewer: str
    reason: str
    edited_text: str | None


class LookupView(BaseModel):
    tool: str
    account: str
    problem: str | None


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Answer(BaseModel):
    question: str
    answer: list[Sentence]
    answered: bool
    problem: str | None
    lookups: list[LookupView]
    evidence: list[Evidence]


class CaseView(BaseModel):
    case_id: str
    alert_id: str
    status: CaseStatus
    priority: Literal["interactive", "batch"]
    created_at: datetime
    updated_at: datetime
    waiting_for: list[str] = Field(description="Nodes the case is paused before")
    alert: dict[str, Any] | None
    typology_hypotheses: list[str]
    evidence: list[Evidence]
    findings: list[FindingView]
    flags: list[str]
    node_errors: dict[str, str]
    risk_score: float | None
    risk_version: str | None
    decision: DecisionView | None
    report: list[Sentence] | None
    report_text: str | None
    citation_reports: list[CitationReportView]
    auto_closed: bool | None
    qa_flag: bool
    human_action: ReviewView | None
    outcome: Literal["closed", "escalated"] | None
    answers: list[Answer] = Field(description="Follow-up questions, oldest first")


class AuditEntry(BaseModel):
    id: int
    at: datetime
    event: str
    detail: dict[str, Any]
