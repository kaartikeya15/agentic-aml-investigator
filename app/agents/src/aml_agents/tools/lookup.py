"""Lookups about another account, for an investigator's follow-up questions (`ask`).

Each takes an account the model names, so the account is checked first.
"""

from collections import deque
from dataclasses import replace
from typing import Any, Literal

from pydantic import Field

from aml_agents.schemas import Evidence, Strict
from aml_agents.tools import network
from aml_agents.tools.base import Alert, Connection, EvidenceLog
from aml_agents.tools.txn import LEGS

LookupName = Literal["payments_with", "account_activity", "path_to"]
MAX_LISTED = 10
RANKS = ("biggest", "second_biggest", "third_biggest")


class Lookup(Strict):
    tool: LookupName
    account: str = Field(max_length=40)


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
        "customer_paid_count": len(sent),
        "customer_paid_usd": round(sum(r["usd"] for r in sent), 2),
        "customer_received_count": len(received),
        "customer_received_usd": round(sum(r["usd"] for r in received), 2),
        "first_date": rows[0]["ts"].date() if rows else None,
        "last_date": rows[-1]["ts"].date() if rows else None,
        "payments": [
            {
                "date": r["ts"].date(),
                "direction": "customer paid" if r["sent"] else "customer received",
                "amount_usd": r["usd"],
                "format": r["payment_format"],
            }
            for r in rows[:MAX_LISTED]
        ],
    }
    ref = {"table": "transactions", "query": {**alert.params, "other": account}}
    return log.add("txn", "payments_with", ref, value)


def _activity(conn: Connection, alert: Alert, account: str) -> dict[str, Any]:
    """What an account did in the alert period, with the customer kept apart.

    So "did it pay anyone else?" has its own number and needs no arithmetic.
    """
    row = conn.execute(
        LEGS
        + """
        SELECT
          coalesce(sum(usd) FILTER (WHERE inbound AND other = %(customer)s), 0)::float
            AS received_from_customer_usd,
          coalesce(sum(usd) FILTER (WHERE NOT inbound AND other = %(customer)s), 0)
            ::float AS paid_to_customer_usd,
          coalesce(sum(usd) FILTER (WHERE inbound AND other <> %(customer)s), 0)::float
            AS received_from_other_accounts_usd,
          count(DISTINCT other) FILTER (WHERE inbound AND other <> %(customer)s)
            AS other_accounts_that_paid_it_count,
          coalesce(sum(usd) FILTER (WHERE NOT inbound AND other <> %(customer)s), 0)
            ::float AS paid_to_other_accounts_usd,
          count(DISTINCT other) FILTER (WHERE NOT inbound AND other <> %(customer)s)
            AS other_accounts_it_paid_count
        FROM legs""",
        {**alert.params, "account": account, "customer": alert.account_id},
    ).fetchone()
    assert row is not None
    return {"account": account, **row}


def account_activity(
    conn: Connection, alert: Alert, account: str, log: EvidenceLog
) -> Evidence:
    other = replace(alert, account_id=account)
    value = {"period": "the alert period", **_activity(conn, alert, account)}
    ref = {"table": "transactions", "query": other.params}
    return log.add("txn", "account_activity", ref, value)


def who_paid_whom(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    """The facts most follow-up questions rest on, gathered before the model answers.

    Left to look them up, a model sometimes answered without doing so, or looked up an
    account the customer had not paid in the alert period.
    """
    rows = conn.execute(
        """
        SELECT CASE WHEN src = %(account)s THEN dst ELSE src END AS other,
          src = %(account)s AS paid, ts >= %(start)s AS during, sum(usd)::float AS usd
        FROM transactions
        WHERE (src = %(account)s OR dst = %(account)s) AND src <> dst AND ts < %(end)s
        GROUP BY 1, 2, 3 ORDER BY usd DESC, other""",
        alert.params,
    ).fetchall()

    def totals(during: bool) -> dict[str, Any]:
        paid = [r["usd"] for r in rows if r["paid"] and r["during"] == during]
        received = [r["usd"] for r in rows if not r["paid"] and r["during"] == during]
        return {
            "customer_paid_usd": round(sum(paid), 2),
            "accounts_customer_paid_count": len(paid),
            "customer_received_usd": round(sum(received), 2),
            "accounts_that_paid_customer_count": len(received),
        }

    def biggest(paid: bool, role: str, nobody: str) -> dict[str, Any]:
        """One entry per rank, with the rank in its name so it can't be misread."""
        found = [r["other"] for r in rows if r["paid"] == paid and r["during"]]
        ranked: dict[str, Any] = {}
        for i, rank in enumerate(RANKS):
            name = f"{rank}_{role}_in_alert_period"
            if i < len(found):
                ranked[name] = _activity(conn, alert, found[i])
            else:
                ranked[name] = f"nobody: {nobody}" if i == 0 else "there is none"
        return ranked

    return log.add(
        "txn",
        "who_paid_whom",
        {"table": "transactions", "query": alert.params},
        {
            "in_alert_period": totals(during=True),
            "before_alert": totals(during=False),
            **biggest(False, "sender", "no account paid the customer"),
            **biggest(True, "recipient", "the customer paid no account"),
        },
    )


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
