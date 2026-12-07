"""Cases, the append-only audit log and Postgres-backed tools.

These live in the `app` schema, so rebuilding the dataset with `make data` keeps them.
"""

import asyncio
import json
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from aml_agents.data import db
from aml_agents.graph.nodes import Gather
from aml_agents.graph.state import CaseState, Json
from aml_agents.tools import network, screening, txn
from aml_agents.tools.base import Connection, EvidenceLog, connect, get_alert

SCHEMA = """
CREATE SCHEMA IF NOT EXISTS app;
CREATE TABLE IF NOT EXISTS app.cases (
  case_id text PRIMARY KEY,
  alert_id text NOT NULL,
  status text NOT NULL CHECK (status IN
    ('running', 'in_review', 'closed', 'escalated', 'error', 'timeout')),
  qa_flag boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS app.audit_log (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  case_id text NOT NULL,
  at timestamptz NOT NULL DEFAULT now(),
  event text NOT NULL,
  detail jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_log_case ON app.audit_log (case_id, id);
"""
SEARCH_PATH = "-c search_path=app,public"


def agent_kwargs() -> dict[str, Any]:
    return {
        "user": db.AGENT_ROLE,
        "password": db.agent_password(),
        "options": SEARCH_PATH,
    }


def setup(dsn: str) -> None:
    """Create the tables. The agents may add to the audit log but never change it."""
    with connect(dsn, options=SEARCH_PATH) as conn:
        conn.execute("SET default_transaction_read_only = off")
        conn.execute(SCHEMA)
        PostgresSaver(conn).setup()
        role = sql.Identifier(db.AGENT_ROLE)
        for grant in (
            "GRANT USAGE ON SCHEMA app TO {}",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO {}",
            "REVOKE UPDATE, DELETE ON app.audit_log FROM {}",
            "REVOKE DELETE ON app.cases FROM {}",
        ):
            conn.execute(sql.SQL(grant).format(role))


class Store:
    """Case status and audit entries, written as the agent role."""

    def __init__(self, pool: ConnectionPool[Connection]) -> None:
        self.pool = pool

    def create_case(self, case_id: str, alert_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO app.cases (case_id, alert_id, status) "
                "VALUES (%s, %s, 'running')",
                (case_id, alert_id),
            )

    def set_status(self, case_id: str, status: str, qa_flag: bool = False) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE app.cases SET status = %s, qa_flag = %s, updated_at = now() "
                "WHERE case_id = %s",
                (status, qa_flag, case_id),
            )

    def audit(self, case_id: str, event: str, detail: Json) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO app.audit_log (case_id, event, detail) "
                "VALUES (%s, %s, %s)",
                (case_id, event, json.dumps(detail, default=str)),
            )

    def finalized(self, state: CaseState) -> None:
        case_id = state["case_id"]
        detail = {k: v for k, v in state.items() if k != "case_id"}
        self.audit(case_id, "finalized", detail)
        self.set_status(case_id, state["outcome"], state["qa_flag"])


class PostgresTools:
    """The `Tools` the graph uses outside tests."""

    def __init__(self, pool: ConnectionPool[Connection]) -> None:
        self.pool = pool
        with pool.connection() as conn:
            self.index = screening.ScreeningIndex.load(conn)

    def alert(self, alert_id: str) -> Json:
        with self.pool.connection() as conn:
            a = get_alert(conn, alert_id)
        return {
            "rule": a.rule,
            "window_start": a.window_start.date().isoformat(),
            "window_end": a.window_end.date().isoformat(),
        }

    async def gather(self, group: Gather, alert_id: str, log: EvidenceLog) -> None:
        await asyncio.to_thread(self._gather, group, alert_id, log)

    def _gather(self, group: Gather, alert_id: str, log: EvidenceLog) -> None:
        with self.pool.connection() as conn:
            alert = get_alert(conn, alert_id)
            match group:
                case "case_facts":
                    txn.case_facts(conn, alert, log)
                case "txn":
                    txn.run_all(conn, alert, log)
                case "network":
                    network.run_all(conn, alert, log)
                case "screening":
                    screening.run_all(conn, alert, self.index, log)


def open_pool(dsn: str, size: int = 8) -> ConnectionPool[Connection]:
    pool: ConnectionPool[Connection] = ConnectionPool(
        dsn,
        min_size=1,
        max_size=size,
        kwargs={**agent_kwargs(), "row_factory": dict_row, "autocommit": True},
        open=True,
    )
    return pool
