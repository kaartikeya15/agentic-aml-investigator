"""How the customer's ACH money moves, and how busy the accounts around it are.

Laundering in this data is mostly ACH (spec 10), and its schemes show up one step away:
the customer looks ordinary, but the account paying it also pays many others. The other
network tools mix every payment type, which hides this.
"""

from collections import Counter
from datetime import datetime, timedelta
from statistics import mean, pstdev
from typing import Any

from aml_agents.schemas import Evidence
from aml_agents.tools.base import Alert, Connection, EvidenceLog
from aml_agents.tools.network import (
    MAX_GAP,
    MAX_KEPT,
    MIN_KEPT,
    Direction,
    Payment,
    trails,
)

MAX_OWN = 2000  # the latest ACH payments of the customer, each way
MAX_STARTS = 60
MAX_NEIGHBOURS = 200
EXACT = 0.02  # a relay of "the same" amount: within 2%


def _own(conn: Connection, alert: Alert, direction: Direction) -> list[Payment]:
    side = "src" if direction == "out" else "dst"
    rows = conn.execute(
        f"""
        SELECT ts, txn_id, src, dst, usd::float AS usd FROM transactions
        WHERE {side} = %(account)s AND payment_format = 'ACH' AND src <> dst
          AND ts < %(end)s
        ORDER BY ts DESC, txn_id DESC LIMIT {MAX_OWN}""",
        alert.params,
    ).fetchall()
    return [Payment(**r) for r in reversed(rows)]


def _busiest(
    conn: Connection, accounts: list[str], end: datetime, direction: Direction
) -> int:
    """The most accounts any one of `accounts` paid, or was paid by, through ACH."""
    side, other = ("src", "dst") if direction == "out" else ("dst", "src")
    row = conn.execute(
        f"""
        SELECT coalesce(max(n), 0) AS n FROM (
          SELECT count(DISTINCT {other}) AS n FROM transactions
          WHERE {side} = ANY(%s) AND payment_format = 'ACH' AND src <> dst AND ts < %s
          GROUP BY {side}) counts""",
        (accounts[:MAX_NEIGHBOURS], end),
    ).fetchone()
    assert row is not None
    return int(row["n"])


def relays(received: list[Payment], sent: list[Payment]) -> tuple[int, int]:
    """Payments in that a similar payment out followed within days: all, and exact."""
    similar = exact = 0
    for i in received:
        for o in sent:
            if not timedelta(0) <= o.ts - i.ts <= MAX_GAP:
                continue
            if MIN_KEPT * i.usd <= o.usd <= MAX_KEPT * i.usd:
                similar += 1
                exact += abs(o.usd - i.usd) < EXACT * i.usd
    return similar, exact


def _once(window: list[str], history: list[str]) -> int:
    """Accounts seen in the window that appear only once in the whole history."""
    times = Counter(history)
    return sum(1 for a in set(window) if times[a] == 1)


def _spread(amounts: list[float]) -> float:
    """0 when every amount is the same; larger the more they differ."""
    return round(pstdev(amounts) / mean(amounts), 3) if len(amounts) > 1 else 0.0


def _days(payments: list[Payment]) -> float | None:
    if not payments:
        return None
    return round((payments[-1].ts - payments[0].ts) / timedelta(days=1), 2)


def ach_network(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    received, sent = _own(conn, alert, "in"), _own(conn, alert, "out")
    new_in = [p for p in received if p.ts >= alert.window_start]
    new_out = [p for p in sent if p.ts >= alert.window_start]
    senders = sorted({p.src for p in new_in})
    recipients = sorted({p.dst for p in new_out})
    end = alert.window_end
    similar, exact = relays(received[-400:], sent[-400:])
    before = trails(conn, alert, new_in[:MAX_STARTS], "in", only_ach=True)
    after = trails(conn, alert, new_out[:MAX_STARTS], "out", only_ach=True)
    value: dict[str, Any] = {
        "ach_sender_count": len(senders),
        "ach_recipient_count": len(recipients),
        "ach_received_usd": round(sum(p.usd for p in new_in), 2),
        "ach_sent_usd": round(sum(p.usd for p in new_out), 2),
        "one_time_sender_count": _once(
            [p.src for p in new_in], [p.src for p in received]
        ),
        "one_time_recipient_count": _once(
            [p.dst for p in new_out], [p.dst for p in sent]
        ),
        "similar_amount_passed_on_count": similar,
        "same_amount_passed_on_count": exact,
        "most_accounts_one_sender_pays_count": _busiest(conn, senders, end, "out"),
        "most_accounts_paying_one_sender_count": _busiest(conn, senders, end, "in"),
        "most_accounts_paying_one_recipient_count": _busiest(
            conn, recipients, end, "in"
        ),
        "most_accounts_one_recipient_pays_count": _busiest(
            conn, recipients, end, "out"
        ),
        "chain_steps_before_count": max(map(len, before), default=0),
        "chain_steps_after_count": max(map(len, after), default=0),
        "received_amount_spread": _spread([p.usd for p in new_in]),
        "sent_amount_spread": _spread([p.usd for p in new_out]),
        "days_receiving": _days(new_in),
        "days_sending": _days(new_out),
    }
    ref = {"table": "transactions", "query": {**alert.params, "format": "ACH"}}
    return log.add("graph", "ach_network", ref, value)
