"""Cases, the queue, the append-only audit log and Postgres-backed tools.

These live in the `app` schema, so rebuilding the dataset with `make data` keeps them.
The queue is the cases table itself: the worker claims the oldest `queued` case, with
interactive ones first, using `FOR UPDATE SKIP LOCKED` (spec 12).
"""

import asyncio
import json
import secrets
from typing import Any, Literal

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from aml_agents.data import db
from aml_agents.graph.nodes import Gather
from aml_agents.graph.state import CaseState, Json
from aml_agents.tools import lookup as lookups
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
ALTER TABLE app.cases ADD COLUMN IF NOT EXISTS priority text NOT NULL DEFAULT 'batch';
ALTER TABLE app.cases DROP CONSTRAINT IF EXISTS cases_status_check;
ALTER TABLE app.cases ADD CONSTRAINT cases_status_check CHECK (status IN
  ('queued', 'running', 'in_review', 'closed', 'escalated', 'error', 'timeout'));
CREATE INDEX IF NOT EXISTS cases_alert ON app.cases (alert_id, created_at);
CREATE INDEX IF NOT EXISTS cases_queue ON app.cases (created_at)
  WHERE status = 'queued';
ALTER TABLE app.cases ADD COLUMN IF NOT EXISTS run_mode text NOT NULL DEFAULT 'live';
CREATE TABLE IF NOT EXISTS app.model_pace (
  id int PRIMARY KEY CHECK (id = 1),
  next_slot timestamptz NOT NULL
);
INSERT INTO app.model_pace VALUES (1, now()) ON CONFLICT DO NOTHING;
"""
CLAIM = """
UPDATE app.cases SET status = 'running', updated_at = now()
WHERE case_id = (
  SELECT case_id FROM app.cases WHERE status = 'queued'
  ORDER BY priority = 'interactive' DESC, created_at, case_id
  LIMIT 1 FOR UPDATE SKIP LOCKED
)
RETURNING case_id, alert_id, priority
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

    def answers(self, case_id: str) -> list[Json]:
        """Earlier follow-up answers, oldest first."""
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT detail FROM app.audit_log WHERE case_id = %s AND event = 'ask' "
                "ORDER BY id",
                (case_id,),
            ).fetchall()
        return [r["detail"] for r in rows]

    def create_case(
        self,
        alert_id: str,
        priority: str = "batch",
        status: Literal["queued", "running"] = "running",
        run_mode: Literal["eval", "live"] = "live",
    ) -> str:
        case_id = f"C{alert_id[1:]}-{secrets.token_hex(3)}"
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO app.cases (case_id, alert_id, status, priority, run_mode) "
                "VALUES (%s, %s, %s, %s, %s)",
                (case_id, alert_id, status, priority, run_mode),
            )
        self.audit(case_id, status, {"alert_id": alert_id, "priority": priority})
        return case_id

    def claim(self) -> Json | None:
        """The next queued case, now marked running, or None."""
        with self.pool.connection() as conn:
            job = conn.execute(CLAIM).fetchone()
        if job:
            self.audit(job["case_id"], "running", {})
        return job

    def requeue_running(self) -> list[str]:
        """Cases a stopped worker left running. They resume from their checkpoint."""
        with self.pool.connection() as conn:
            rows = conn.execute(
                "UPDATE app.cases SET status = 'queued', updated_at = now() "
                # An evaluation runs its own cases, perhaps right now.
                "WHERE status = 'running' AND run_mode = 'live' RETURNING case_id"
            ).fetchall()
        return [r["case_id"] for r in rows]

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


class PostgresSlots:
    """The model provider's request limit, shared by every process (`llm.Pace`)."""

    def __init__(self, pool: ConnectionPool[Connection]) -> None:
        self.pool = pool

    def reserve(self, gap_s: float) -> float:
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE app.model_pace SET next_slot = greatest(next_slot, "
                "clock_timestamp()) + make_interval(secs => %(gap)s) "
                "RETURNING extract(epoch FROM next_slot - clock_timestamp())::float "
                "- %(gap)s AS delay",
                {"gap": gap_s},
            ).fetchone()
        assert row is not None
        return float(row["delay"])

    def hold(self, seconds: float) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE app.model_pace SET next_slot = greatest(next_slot, "
                "clock_timestamp() + make_interval(secs => %s))",
                (seconds,),
            )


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

    async def lookup(
        self, tool: lookups.LookupName, account: str, alert_id: str, log: EvidenceLog
    ) -> str | None:
        return await asyncio.to_thread(self._lookup, tool, account, alert_id, log)

    def _lookup(
        self, tool: lookups.LookupName, account: str, alert_id: str, log: EvidenceLog
    ) -> str | None:
        with self.pool.connection() as conn:
            alert = get_alert(conn, alert_id)
            try:
                lookups.check_account(conn, alert, account)
            except lookups.UnknownAccount as error:
                return str(error)
            lookups.LOOKUPS[tool](conn, alert, account, log)
        return None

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
                case "question":
                    lookups.who_paid_whom(conn, alert, log)


def open_pool(dsn: str, size: int = 8) -> ConnectionPool[Connection]:
    pool: ConnectionPool[Connection] = ConnectionPool(
        dsn,
        min_size=1,
        max_size=size,
        kwargs={**agent_kwargs(), "row_factory": dict_row, "autocommit": True},
        open=True,
    )
    return pool
