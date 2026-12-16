"""The investigator API (spec 12): `make api`, with `make worker` alongside.

Starting a case only queues it: the worker runs the graph, and `/events` streams its
progress from the audit log. Reviews and follow-up questions are answered here.
"""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from aml_agents.api.models import (
    AlertPage,
    AlertRow,
    Answer,
    AskRequest,
    AuditEntry,
    BatchRequest,
    CaseStatus,
    CaseView,
    DecisionView,
    FindingView,
    Queued,
    Sentence,
)
from aml_agents.citations import check_claims
from aml_agents.runner import Runner, open_runner
from aml_agents.sar import split_claims
from aml_agents.schemas import Claim, Evidence, Review

Json = dict[str, Any]
RunnerFactory = Callable[[], AbstractAsyncContextManager[Runner]]
# What the progress stream sends. LLM calls are left out: they are large.
PROGRESS_EVENTS = (
    "queued",
    "running",
    "step",
    "review",
    "finalized",
    "error",
    "timeout",
    "question",
    "ask",
)
ACTIVE = ("queued", "running")
POLL_S = 1.0

ALERTS = """
SELECT a.alert_id, a.account_id, a.rule, a.window_start, a.window_end,
  c.case_id, c.status, coalesce(c.qa_flag, false) AS qa_flag, c.updated_at
FROM alerts a
LEFT JOIN LATERAL (
  SELECT case_id, status, qa_flag, updated_at FROM app.cases
  WHERE alert_id = a.alert_id AND run_mode = 'live'
  ORDER BY created_at DESC LIMIT 1
) c ON true
WHERE (%(rule)s::text IS NULL OR a.rule = %(rule)s)
  AND (%(status)s::text IS NULL OR c.status = %(status)s
       OR (%(status)s = 'new' AND c.case_id IS NULL))
  AND (NOT %(qa)s OR c.qa_flag)
"""


def create_app(open_services: RunnerFactory = open_runner) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_services() as runner:
            app.state.runner = runner
            yield

    app = FastAPI(title="AML Investigator", version="0.1.0", lifespan=lifespan)
    origins = os.environ.get("AML_WEB_ORIGINS", "http://localhost:3000").split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def runner(request: Request) -> Runner:
        found: Runner = request.app.state.runner
        return found

    def query(r: Runner, sql: str, params: Any = None) -> list[Json]:
        with r.store.pool.connection() as conn:
            return conn.execute(sql, params).fetchall()

    async def rows(r: Runner, sql: str, params: Any = None) -> list[Json]:
        return await asyncio.to_thread(query, r, sql, params)

    async def case_row(r: Runner, case_id: str) -> Json:
        found = await rows(r, "SELECT * FROM app.cases WHERE case_id = %s", (case_id,))
        if not found:
            raise HTTPException(404, f"no case {case_id}")
        return found[0]

    async def enqueue(r: Runner, alert_id: str, priority: str) -> Queued:
        active = await rows(
            r,
            "SELECT case_id, status FROM app.cases WHERE alert_id = %s "
            "AND run_mode = 'live' AND status IN ('queued', 'running') "
            "ORDER BY created_at DESC LIMIT 1",
            (alert_id,),
        )
        if active:  # pressing "run" twice doesn't start two cases
            return Queued(alert_id=alert_id, **active[0])
        case_id = await asyncio.to_thread(
            r.store.create_case, alert_id, priority, "queued"
        )
        return Queued(case_id=case_id, alert_id=alert_id, status="queued")

    @app.get("/alerts")
    async def list_alerts(
        request: Request,
        rule: str | None = None,
        status: Annotated[CaseStatus | None, Query()] = None,
        new: bool = Query(False, description="Only alerts that were never run"),
        qa: bool = Query(False, description="Only cases sampled for QA"),
        page: int = Query(1, ge=1),
        page_size: int = Query(50, ge=1, le=200),
    ) -> AlertPage:
        """The alert queue, most recently worked on first."""
        r = runner(request)
        params = {"rule": rule, "status": "new" if new else status, "qa": qa}
        found = await rows(
            r,
            ALERTS + " ORDER BY c.updated_at DESC NULLS LAST, a.alert_id "
            "LIMIT %(limit)s OFFSET %(offset)s",
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
        total = await rows(r, f"SELECT count(*) AS n FROM ({ALERTS}) q", params)
        items = [AlertRow(**row) for row in found]
        return AlertPage(
            items=items, total=total[0]["n"], page=page, page_size=page_size
        )

    @app.post("/cases/{alert_id}/run", status_code=202)
    async def run_case(request: Request, alert_id: str) -> Queued:
        """Queue an investigation, ahead of batch work."""
        r = runner(request)
        exists = await rows(r, "SELECT 1 FROM alerts WHERE alert_id = %s", (alert_id,))
        if not exists:
            raise HTTPException(404, f"no alert {alert_id}")
        return await enqueue(r, alert_id, "interactive")

    @app.post("/batch/runs", status_code=202)
    async def run_batch(request: Request, body: BatchRequest) -> list[Queued]:
        """Queue many alerts at batch priority."""
        r = runner(request)
        if (body.alert_ids is None) == (body.count is None):
            raise HTTPException(422, "give either alert_ids or count")
        if body.alert_ids is not None:
            found = await rows(
                r,
                "SELECT alert_id FROM alerts WHERE alert_id = ANY(%s)",
                (body.alert_ids,),
            )
            missing = set(body.alert_ids) - {row["alert_id"] for row in found}
            if missing:
                raise HTTPException(404, f"no alerts {sorted(missing)}")
            ids = list(dict.fromkeys(body.alert_ids))
        else:
            found = await rows(
                r,
                "SELECT alert_id FROM alerts a WHERE (%s::text IS NULL OR rule = %s) "
                "AND NOT EXISTS (SELECT 1 FROM app.cases c "
                "WHERE c.alert_id = a.alert_id AND c.run_mode = 'live') "
                "ORDER BY alert_id LIMIT %s",
                (body.rule, body.rule, body.count),
            )
            ids = [row["alert_id"] for row in found]
        return [await enqueue(r, alert_id, "batch") for alert_id in ids]

    @app.get("/cases/{case_id}")
    async def get_case(request: Request, case_id: str) -> CaseView:
        """Everything about a case: evidence, findings, decision, report, answers."""
        r = runner(request)
        return await load_case(r, case_id)

    async def load_case(r: Runner, case_id: str) -> CaseView:
        row = await case_row(r, case_id)
        state: Json = dict(await r.state(case_id))
        answers = await rows(
            r,
            "SELECT detail FROM app.audit_log WHERE case_id = %s AND event = 'ask' "
            "ORDER BY id",
            (case_id,),
        )
        return case_view(row, state, await r.waiting_for(case_id), answers)

    @app.get("/cases/{case_id}/events")
    async def case_events(
        request: Request,
        case_id: str,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        """Server-sent events: one per finished step, until the case stops running.

        Reconnecting with `Last-Event-ID` continues where the stream left off.
        """
        r = runner(request)
        await case_row(r, case_id)
        start = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
        return StreamingResponse(
            progress(r, case_id, start),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def progress(r: Runner, case_id: str, after: int) -> AsyncIterator[str]:
        idle = 0.0
        while True:
            new = await rows(
                r,
                "SELECT id, at, event, detail FROM app.audit_log "
                "WHERE case_id = %s AND id > %s AND event = ANY(%s) ORDER BY id",
                (case_id, after, list(PROGRESS_EVENTS)),
            )
            for entry in new:
                after = entry["id"]
                data = json.dumps(AuditEntry(**entry).model_dump(mode="json"))
                yield f"id: {after}\nevent: {entry['event']}\ndata: {data}\n\n"
            status = (await case_row(r, case_id))["status"]
            if not new and status not in ACTIVE:
                yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
                return
            idle = 0.0 if new else idle + POLL_S
            if idle >= 15:  # keeps proxies from closing a quiet stream
                yield ": still running\n\n"
                idle = 0.0
            await asyncio.sleep(POLL_S)

    @app.post("/cases/{case_id}/review")
    async def review_case(request: Request, case_id: str, body: Review) -> CaseView:
        """Approve, edit or override the recommendation. An override needs a reason."""
        r = runner(request)
        await case_row(r, case_id)
        try:
            await r.review(case_id, body)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return await load_case(r, case_id)

    @app.post("/cases/{case_id}/ask")
    async def ask(request: Request, case_id: str, body: AskRequest) -> Answer:
        """Answer a follow-up question with cited sentences. The case doesn't change."""
        r = runner(request)
        row = await case_row(r, case_id)
        if row["status"] in ACTIVE:
            raise HTTPException(409, "the case is still running")
        try:
            answer = await r.ask(case_id, body.question)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return Answer(**answer)

    @app.get("/cases/{case_id}/audit")
    async def audit(request: Request, case_id: str) -> list[AuditEntry]:
        """The case's history, oldest first. Prompts sent to the model are left out."""
        r = runner(request)
        await case_row(r, case_id)
        found = await rows(
            r,
            "SELECT id, at, event, detail - 'messages' AS detail FROM app.audit_log "
            "WHERE case_id = %s ORDER BY id",
            (case_id,),
        )
        return [AuditEntry(**entry) for entry in found]

    return app


def case_view(
    row: Json, state: Json, waiting_for: list[str], answers: list[Json]
) -> CaseView:
    evidence = [Evidence(**e) for e in state.get("evidence", [])]
    findings = []
    for f in state.get("findings", []):
        claim = Claim(template=f["template"], evidence_ids=f["evidence_ids"])
        text = check_claims([claim], evidence).rendered[0]
        findings.append(
            FindingView(
                node=f["node"],
                severity=f["severity"],
                text=text,
                evidence_ids=claim.evidence_ids,
            )
        )
    decision = state.get("decision")
    decision_view = None
    if decision:
        claims = [Claim(**c) for c in decision["rationale"]]
        rationale = split_claims("decision", claims, decision["rendered"])
        decision_view = DecisionView(
            action=decision["action"],
            decided_by=decision["decided_by"],
            model_action=decision["model_action"],
            typology=decision["typology"],
            rationale=[Sentence(**s) for s in rationale],
        )
    report = state.get("report")
    return CaseView(
        case_id=row["case_id"],
        alert_id=row["alert_id"],
        status=row["status"],
        priority=row["priority"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        waiting_for=waiting_for,
        alert=state.get("alert"),
        typology_hypotheses=state.get("typology_hypotheses", []),
        evidence=evidence,
        findings=findings,
        flags=state.get("flags", []),
        node_errors=state.get("node_errors", {}),
        risk_score=state.get("risk_score"),
        risk_version=state.get("risk_version"),
        decision=decision_view,
        report=[Sentence(**s) for s in report] if report else None,
        report_text=state.get("report_text"),
        citation_reports=state.get("citation_reports", []),
        auto_closed=state.get("auto_closed"),
        qa_flag=row["qa_flag"],
        human_action=state.get("human_action"),
        outcome=state.get("outcome"),
        answers=[Answer(**a["detail"]) for a in answers],
    )


app = create_app()
