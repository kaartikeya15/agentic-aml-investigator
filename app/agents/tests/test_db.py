"""Checks against the built database. Skipped when Postgres or the data isn't there."""

import psycopg
import pytest

from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT
from aml_agents.graph.build import build_graph
from aml_agents.graph.nodes import Nodes
from aml_agents.risk import RiskModel
from aml_agents.runner import Runner, open_checkpointer, recorder
from aml_agents.schemas import Review
from aml_agents.store import PostgresSlots, Store, open_pool, setup
from aml_agents.tools import lookup, network, screening, txn
from aml_agents.tools.base import EvidenceLog, connect, get_alert
from tests.fakes import FakeServer, FakeTools, decide


@pytest.fixture
def agent() -> psycopg.Connection:
    try:
        conn = psycopg.connect(
            db.admin_dsn(),
            user=db.AGENT_ROLE,
            password=db.agent_password(),
            connect_timeout=2,
        )
    except psycopg.OperationalError:
        pytest.skip("no local database: run make db-up data")
    return conn


def test_agent_reads_alerts_but_never_labels(agent: psycopg.Connection) -> None:
    with agent:
        row = agent.execute("SELECT count(*) FROM alerts").fetchone()
        assert row is not None and row[0] > 0
        for table in ("alert_labels", "laundering_transactions", "customer_signals"):
            with (
                pytest.raises(psycopg.errors.InsufficientPrivilege),
                agent.transaction(),
            ):
                agent.execute(f"SELECT * FROM truth.{table} LIMIT 1")


def test_processes_share_one_request_limit(agent: psycopg.Connection) -> None:
    setup(db.admin_dsn())
    one, two = open_pool(db.admin_dsn(), size=1), open_pool(db.admin_dsn(), size=1)
    try:
        first = PostgresSlots(one).reserve(0.5)
        second = PostgresSlots(two).reserve(0.5)  # as if from another process
        assert second - first == pytest.approx(0.5, abs=0.1)
        PostgresSlots(one).hold(2)
        assert PostgresSlots(two).reserve(0) > 1.5
    finally:
        with agent:
            agent.execute("UPDATE app.model_pace SET next_slot = now()")
        one.close()
        two.close()


def test_evaluation_cases_are_never_handed_to_the_worker(
    agent: psycopg.Connection,
) -> None:
    setup(db.admin_dsn())
    pool = open_pool(db.admin_dsn(), size=1)
    case_id = Store(pool).create_case("Atest", "batch", "running", "eval")
    try:
        assert case_id not in Store(pool).requeue_running()
    finally:
        pool.close()
        with psycopg.connect(db.admin_dsn()) as admin:
            for table in ("cases", "audit_log"):
                admin.execute(f"DELETE FROM app.{table} WHERE case_id = %s", (case_id,))


def test_no_label_columns_in_public(agent: psycopg.Connection) -> None:
    with agent:
        columns = agent.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public'"
        ).fetchall()
    hidden = {"is_laundering", "involved", "true_positive", "split", "kyc_mismatch"}
    assert hidden.isdisjoint(name for (name,) in columns)


def test_every_tool_runs_as_the_agent_role(agent: psycopg.Connection) -> None:
    with agent:
        ids = agent.execute("SELECT min(alert_id) FROM alerts GROUP BY rule").fetchall()
    password = db.agent_password()
    with connect(db.admin_dsn(), user=db.AGENT_ROLE, password=password) as conn:
        index = screening.ScreeningIndex.load(conn)
        for (alert_id,) in ids:
            alert, log = get_alert(conn, alert_id), EvidenceLog()
            txn.case_facts(conn, alert, log)
            txn.run_all(conn, alert, log)
            network.run_all(conn, alert, log)
            screening.run_all(conn, alert, index, log)
            found = [e.evidence_id for e in log.items]
            assert " ".join(found) == "T1 K1 T2 T3 T4 K2 G1 G2 G3 G4 I1 S1 M1"
            # The facts for follow-up questions must agree with the case's own.
            facts = lookup.who_paid_whom(conn, alert, log).value
            totals, window = log.items[0].value, facts["in_alert_period"]
            assert window["customer_paid_usd"] == pytest.approx(totals["outbound_usd"])
            assert window["accounts_customer_paid_count"] == totals["recipient_count"]
            assert window["accounts_that_paid_customer_count"] == totals["sender_count"]
            recipient = facts["biggest_recipient_in_alert_period"]
            assert isinstance(recipient, str) == (totals["recipient_count"] == 0)


async def test_a_case_survives_a_restart_and_is_audited(
    agent: psycopg.Connection,
) -> None:
    setup(db.admin_dsn())
    risk = RiskModel.load(REPO_ROOT / "data/config/risk.v3.json")
    settings = {"auto_close_below": 0.0, "qa_sample_share": 0.0}
    pool = open_pool(db.admin_dsn(), size=2)
    store = Store(pool)
    case_id = ""
    try:
        for step in ("start", "review"):  # everything is rebuilt in between
            server = FakeServer(decision=decide("escalate"))
            llm = server.llm()
            llm.on_record = recorder(store)
            nodes = Nodes(llm, FakeTools(), risk, settings, store.finalized)
            async with open_checkpointer(db.admin_dsn()) as saver:
                graph = build_graph(nodes, saver)
                runner = Runner(graph, store, {"batch": 30}, nodes)
                if step == "start":
                    case_id = await runner.start("Atest")
                else:
                    review = Review(action="approve", reviewer="test")
                    state = await runner.review(case_id, review)
                    assert state["outcome"] == "escalated"
                    with pytest.raises(ValueError, match="not waiting"):
                        await runner.review(case_id, review)
        with agent:
            events = agent.execute(
                "SELECT event FROM app.audit_log WHERE case_id = %s ORDER BY id",
                (case_id,),
            ).fetchall()
            names = [e for (e,) in events if e != "step"]
            expected = ["running", *["llm_call"] * 4, "review", "finalized"]
            assert names == expected
            for change in (
                "DELETE FROM app.audit_log",
                "UPDATE app.audit_log SET event=''",
            ):
                with (
                    pytest.raises(psycopg.errors.InsufficientPrivilege),
                    agent.transaction(),
                ):
                    agent.execute(change)
    finally:
        pool.close()
        with psycopg.connect(db.admin_dsn()) as admin:
            for table in ("cases", "audit_log"):
                admin.execute(f"DELETE FROM app.{table} WHERE case_id = %s", (case_id,))
            for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                admin.execute(
                    f"DELETE FROM app.{table} WHERE thread_id = %s", (case_id,)
                )
