"""Checks against the built database. Skipped when Postgres or the data isn't there."""

import psycopg
import pytest

from aml_agents.data import db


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
