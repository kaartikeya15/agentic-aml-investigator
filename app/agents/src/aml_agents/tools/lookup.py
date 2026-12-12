"""Lookups about another account, for an investigator's follow-up questions (`ask`).

Each takes an account the model names, so the account is checked first.
"""

from collections import deque
from dataclasses import replace
from typing import Any, Literal

from aml_agents.schemas import Evidence
from aml_agents.tools import network
from aml_agents.tools.base import Alert, Connection, EvidenceLog
from aml_agents.tools.txn import window_aggregates

LookupName = Literal["payments_with", "account_activity", "path_to"]
MAX_LISTED = 10


class UnknownAccount(Exception):
    pass


def check_account(conn: Connection, alert: Alert, account: str) -> None:
    if account == alert.account_id:
        raise UnknownAccount(f"{account} is the customer's own account")
    row = conn.execute(
        "SELECT 1 FROM accounts WHERE account_id = %s", (account,)
    ).fetchone()
    if row is None:
        raise UnknownAccount(f"there is no account {account}")


def payments_with(
    conn: Connection, alert: Alert, account: str, log: EvidenceLog
) -> Evidence:
    """Every payment between the customer and `account` up to the alert's end."""
    rows = conn.execute(
        """
        SELECT ts, usd::float AS usd, payment_format, src = %(account)s AS sent
        FROM transactions
        WHERE ((src = %(account)s AND dst = %(other)s)
            OR (src = %(other)s AND dst = %(account)s)) AND ts < %(end)s
        ORDER BY ts, txn_id""",
        {**alert.params, "other": account},
    ).fetchall()
    sent = [r for r in rows if r["sent"]]
    received = [r for r in rows if not r["sent"]]
    value: dict[str, Any] = {
        "account": account,
        "sent_to_count": len(sent),
        "sent_to_usd": round(sum(r["usd"] for r in sent), 2),
        "received_from_count": len(received),
        "received_from_usd": round(sum(r["usd"] for r in received), 2),
        "first_date": rows[0]["ts"].date() if rows else None,
        "last_date": rows[-1]["ts"].date() if rows else None,
        "payments": [
            {
                "date": r["ts"].date(),
                "direction": "sent to" if r["sent"] else "received from",
                "amount_usd": r["usd"],
                "format": r["payment_format"],
            }
            for r in rows[:MAX_LISTED]
        ],
    }
    ref = {"table": "transactions", "query": {**alert.params, "other": account}}
    return log.add("txn", "payments_with", ref, value)


def account_activity(
    conn: Connection, alert: Alert, account: str, log: EvidenceLog
) -> Evidence:
    """The same totals as `window_aggregates`, for another account in the window."""
    other = replace(alert, account_id=account)
    scratch = EvidenceLog()
    totals = window_aggregates(conn, other, scratch).value
    ref = {"table": "transactions", "query": other.params}
    return log.add("txn", "account_activity", ref, {"account": account, **totals})


def path_to(conn: Connection, alert: Alert, account: str, log: EvidenceLog) -> Evidence:
    """The shortest chain of payments between the customer and `account`.

    Searches the same neighbourhood as `counterparty_graph`: two steps each way.
    """
    near = network.neighbourhood(conn, alert)
    sends: dict[str, set[str]] = {}
    for p in near.payments:
        sends.setdefault(p.src, set()).add(p.dst)
    route = _shortest(sends, alert.account_id, account)
    direction = "from the customer"
    if route is None:
        route = _shortest(sends, account, alert.account_id)
        direction = "to the customer"
    value: dict[str, Any] = {
        "account": account,
        "found": route is not None,
        "money_flows": direction if route else None,
        "step_count": len(route) - 1 if route else None,
        "route": " -> ".join(route) if route else None,
        "searched": "up to two payments away in each direction, skipping very busy "
        "accounts",
    }
    return log.add("graph", "path_to", network._ref(alert), value)


def _shortest(sends: dict[str, set[str]], start: str, goal: str) -> list[str] | None:
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        here = queue.popleft()
        if here == goal:
            route: list[str] = []
            at: str | None = here
            while at is not None:
                route.append(at)
                at = previous[at]
            return route[::-1]
        for nxt in sorted(sends.get(here, ())):
            if nxt not in previous:
                previous[nxt] = here
                queue.append(nxt)
    return None


LOOKUPS = {
    "payments_with": payments_with,
    "account_activity": account_activity,
    "path_to": path_to,
}
