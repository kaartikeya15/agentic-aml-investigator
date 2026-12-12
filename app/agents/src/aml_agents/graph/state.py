"""Graph state. Values are plain JSON types, so checkpoints don't depend on our code."""

from operator import add
from typing import Annotated, Any, TypedDict

Json = dict[str, Any]


def merge(left: dict[str, str], right: dict[str, str]) -> dict[str, str]:
    return {**left, **right}


class CaseState(TypedDict, total=False):
    case_id: str
    alert_id: str
    priority: str
    run_mode: str
    alert: Json
    typology_hypotheses: list[str]
    # The analysts write these at the same time, so they need reducers.
    evidence: Annotated[list[Json], add]
    findings: Annotated[list[Json], add]
    flags: Annotated[list[str], add]
    node_errors: Annotated[dict[str, str], merge]
    risk_score: float
    risk_version: str
    decision: Json | None
    draft: Json | None
    citation_reports: Annotated[list[Json], add]
    # Sentences with their evidence, so a reader can check each one.
    report: list[Json] | None
    report_text: str | None
    auto_closed: bool
    qa_flag: bool
    human_action: Json | None
    outcome: str
