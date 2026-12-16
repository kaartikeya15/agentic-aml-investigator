"""The API end to end, against the local database and a fake model server (spec 12).

Skipped when Postgres or the data isn't there.
"""

from collections.abc import AsyncIterator

import httpx
import psycopg
import pytest

from aml_agents.api.app import create_app
from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT
from aml_agents.graph.build import build_graph
from aml_agents.graph.nodes import Nodes
from aml_agents.risk import RiskModel
from aml_agents.runner import Runner, open_checkpointer, recorder
from aml_agents.store import Store, open_pool, setup
from tests.fakes import FakeServer, FakeTools, decide

RISK = RiskModel.load(REPO_ROOT / "data/config/risk.v3.json")
SETTINGS = {
    "auto_close_below": 0.0,
    "qa_sample_share": 0.0,
}
TIMEOUTS = {"batch": 30.0, "interactive": 30.0}


@pytest.fixture
async def services() -> AsyncIterator[tuple[httpx.AsyncClient, Runner]]:
    try:
        psycopg.connect(db.admin_dsn(), connect_timeout=2).close()
    except psycopg.OperationalError:
        pytest.skip("no local database: run make db-up data")
    setup(db.admin_dsn())
    pool = open_pool(db.admin_dsn(), size=4)
    store = Store(pool)
    llm = FakeServer(decision=decide("escalate")).llm()
    llm.on_record = recorder(store)
    nodes = Nodes(llm, FakeTools(), RISK, SETTINGS, store.finalized)
    try:
        async with open_checkpointer(db.admin_dsn()) as saver:
            runner = Runner(build_graph(nodes, saver), store, TIMEOUTS, nodes)
            app = create_app()
            app.state.runner = runner  # the lifespan isn't run here
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                yield client, runner
    finally:
        pool.close()
        with psycopg.connect(db.admin_dsn()) as admin:
            for case_id in TEST_CASES:
                for table in ("cases", "audit_log"):
                    admin.execute(
                        f"DELETE FROM app.{table} WHERE case_id = %s", (case_id,)
                    )
                for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                    admin.execute(
                        f"DELETE FROM app.{table} WHERE thread_id = %s", (case_id,)
                    )
            TEST_CASES.clear()


TEST_CASES: list[str] = []


async def test_run_watch_ask_and_review_a_case(
    services: tuple[httpx.AsyncClient, Runner],
) -> None:
    client, runner = services
    page = (await client.get("/alerts", params={"rule": "R2", "page_size": 3})).json()
    assert page["total"] > 0 and len(page["items"]) == 3
    alert_id = page["items"][-1]["alert_id"]

    queued = await client.post(f"/cases/{alert_id}/run")
    assert queued.status_code == 202
    case_id = queued.json()["case_id"]
    TEST_CASES.append(case_id)
    again = await client.post(f"/cases/{alert_id}/run")
    assert again.json()["case_id"] == case_id  # no second case for a double click
    assert (await client.post("/cases/Anothing/run")).status_code == 404
    assert (
        await client.post(f"/cases/{case_id}/ask", json={"question": "Why?"})
    ).status_code == 409

    job = runner.store.claim()  # what the worker does
    assert job == {"case_id": case_id, "alert_id": alert_id, "priority": "interactive"}
    await runner.run(case_id, alert_id, "interactive")
    case = (await client.get(f"/cases/{case_id}")).json()
    assert (case["status"], case["waiting_for"]) == ("in_review", ["human_review"])
    assert case["decision"]["action"] == "escalate"
    who = next(s for s in case["report"] if s["section"] == "who")
    assert who["written_by"] == "code" and who["evidence_ids"]
    assert all(f["text"] for f in case["findings"])

    stream = (await client.get(f"/cases/{case_id}/events")).text
    assert "event: step" in stream and '"node": "decision"' in stream
    assert stream.rstrip().endswith('{"status": "in_review"}')

    answer = await client.post(f"/cases/{case_id}/ask", json={"question": "How much?"})
    assert answer.json()["answer"][0]["text"] == "Received $500.00."

    no_reason = {"action": "override", "reviewer": "me"}
    assert (
        await client.post(f"/cases/{case_id}/review", json=no_reason)
    ).status_code == 422
    approve = {"action": "approve", "reviewer": "me"}
    reviewed = (await client.post(f"/cases/{case_id}/review", json=approve)).json()
    assert (reviewed["status"], reviewed["outcome"]) == ("escalated", "escalated")
    assert len(reviewed["answers"]) == 1
    again = await client.post(f"/cases/{case_id}/review", json=approve)
    assert again.status_code == 409

    audit = (await client.get(f"/cases/{case_id}/audit")).json()
    events = [e["event"] for e in audit]
    assert {
        "queued",
        "running",
        "step",
        "llm_call",
        "ask",
        "review",
        "finalized",
    } <= set(events)
    assert all("messages" not in e["detail"] for e in audit)


async def test_batch_queues_alerts_without_a_case(
    services: tuple[httpx.AsyncClient, Runner],
) -> None:
    client, _ = services
    both = {"alert_ids": ["A1"], "count": 2}
    assert (await client.post("/batch/runs", json=both)).status_code == 422
    queued = (await client.post("/batch/runs", json={"count": 2, "rule": "R1"})).json()
    TEST_CASES.extend(q["case_id"] for q in queued)
    assert len(queued) == 2 and all(q["status"] == "queued" for q in queued)
    page = (await client.get("/alerts", params={"status": "queued"})).json()
    assert {q["alert_id"] for q in queued} <= {a["alert_id"] for a in page["items"]}
