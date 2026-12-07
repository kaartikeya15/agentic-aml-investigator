"""Shared pieces for tools: the case being investigated and evidence numbering."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import DictRow, dict_row

from aml_agents.schemas import ID_PREFIX, Evidence, Source

Connection = psycopg.Connection[DictRow]


@dataclass(frozen=True)
class Alert:
    alert_id: str
    account_id: str
    rule: str
    window_start: datetime
    window_end: datetime

    @property
    def params(self) -> dict[str, Any]:
        return {
            "account": self.account_id,
            "start": self.window_start,
            "end": self.window_end,
        }


@dataclass
class EvidenceLog:
    """Hands out evidence ids in order: T1, T2, ... for transactions, and so on."""

    items: list[Evidence] = field(default_factory=list)

    def add(
        self, source: Source, tool: str, ref: dict[str, Any], value: dict[str, Any]
    ) -> Evidence:
        n = sum(e.source == source for e in self.items) + 1
        evidence = Evidence(
            evidence_id=f"{ID_PREFIX[source]}{n}",
            source=source,
            tool=tool,
            ref=ref,
            value=value,
        )
        self.items.append(evidence)
        return evidence


def connect(dsn: str, **kwargs: Any) -> Connection:
    """A read-only connection. Use the `aml_agent` role, which can't see labels."""
    conn = psycopg.connect(dsn, row_factory=dict_row, autocommit=True, **kwargs)
    conn.execute("SET default_transaction_read_only = on")
    return conn


def get_alert(conn: Connection, alert_id: str) -> Alert:
    row = conn.execute(
        "SELECT alert_id, account_id, rule, window_start, window_end FROM alerts "
        "WHERE alert_id = %s",
        (alert_id,),
    ).fetchone()
    if row is None:
        raise KeyError(alert_id)
    return Alert(**row)
