"""Checks against the built database. Skipped when Postgres or the data isn't there."""

import psycopg
import pytest

from aml_agents.data import db
from aml_agents.tools import network, screening, txn
from aml_agents.tools.base import EvidenceLog, connect, get_alert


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
            txn.run_all(conn, alert, log)
            network.run_all(conn, alert, log)
            screening.run_all(conn, alert, index, log)
            found = [e.evidence_id for e in log.items]
            assert " ".join(found) == "T1 T2 T3 T4 K1 K2 G1 G2 G3 S1 M1"
