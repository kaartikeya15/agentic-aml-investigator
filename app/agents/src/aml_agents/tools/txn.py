"""Transaction and KYC tools for `txn_analyst`. Windows are [start, end)."""

from collections import deque
from collections.abc import Iterable
from datetime import datetime
from statistics import median
from typing import Any

from aml_agents.schemas import Evidence
from aml_agents.tools.base import Alert, Connection, EvidenceLog

MANY = 10  # `r3_fan_in_out.min_counterparties` in data/config/rules.yaml

# Both sides of the account's transactions, without transfers to itself.
LEGS = """
WITH legs AS (
  SELECT txn_id, ts, usd, payment_format, true AS inbound, src AS other
  FROM transactions
  WHERE dst = %(account)s AND src <> dst AND ts >= %(start)s AND ts < %(end)s
  UNION ALL
  SELECT txn_id, ts, usd, payment_format, false, dst
  FROM transactions
  WHERE src = %(account)s AND src <> dst AND ts >= %(start)s AND ts < %(end)s
)
"""


def _one(conn: Connection, query: str, params: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row


def _ref(alert: Alert, table: str = "transactions", **extra: Any) -> dict[str, Any]:
    return {"table": table, "query": alert.params, **extra}


def _share(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def window_aggregates(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    """Totals, counts and counterparties in each direction, and the payment mix."""
    value = _one(
        conn,
        LEGS
        + """
        SELECT coalesce(sum(usd) FILTER (WHERE inbound), 0)::float AS inbound_usd,
          coalesce(sum(usd) FILTER (WHERE NOT inbound), 0)::float AS outbound_usd,
          count(*) FILTER (WHERE inbound) AS inbound_count,
          count(*) FILTER (WHERE NOT inbound) AS outbound_count,
          count(DISTINCT other) FILTER (WHERE inbound) AS sender_count,
          count(DISTINCT other) FILTER (WHERE NOT inbound) AS recipient_count,
          max(usd) FILTER (WHERE inbound)::float AS largest_received_usd,
          max(usd) FILTER (WHERE NOT inbound)::float AS largest_sent_usd,
          round(avg((payment_format = 'ACH')::int), 4)::float AS ach_share,
          round(avg((payment_format = 'Cash')::int), 4)::float AS cash_share,
          min(ts)::date AS first_date, max(ts)::date AS last_date
        FROM legs""",
        alert.params,
    )
    value["counterparty_pattern"] = counterparty_pattern(
        value["sender_count"], value["recipient_count"]
    )
    value["money_pattern"] = money_pattern(value["inbound_usd"], value["outbound_usd"])
    value["alert_start_date"] = alert.window_start.date()
    value["alert_end_date"] = alert.window_end.date()
    return log.add("txn", "window_aggregates", _ref(alert), value)


def cash_structuring(
    conn: Connection, alert: Alert, log: EvidenceLog, low: int = 8000, high: int = 10000
) -> Evidence:
    """Cash deposits just below the reporting threshold."""
    rows = conn.execute(
        LEGS
        + """
        SELECT txn_id, ts, usd::float AS amount_usd FROM legs
        WHERE inbound AND payment_format = 'Cash' AND usd >= %(low)s AND usd < %(high)s
        ORDER BY ts, txn_id""",
        {**alert.params, "low": low, "high": high},
    ).fetchall()
    return log.add(
        "txn",
        "cash_structuring",
        _ref(alert, ids=[r["txn_id"] for r in rows]),
        {
            "near_threshold_count": len(rows),
            "near_threshold_total_usd": round(sum(r["amount_usd"] for r in rows), 2),
            "threshold_usd": high,
            "deposits": [
                {"date": r["ts"].date(), "amount_usd": r["amount_usd"]}
                for r in rows[:10]
            ],
        },
    )


def hold_hours(legs: Iterable[tuple[datetime, float, bool]]) -> float | None:
    """Median hours money stayed, matching money out to the earliest money in."""
    waiting: deque[list[Any]] = deque()
    held: list[float] = []
    for ts, usd, inbound in legs:
        if inbound:
            waiting.append([ts, usd])
            continue
        while usd > 0 and waiting:
            arrived, left = waiting[0]
            held.append((ts - arrived).total_seconds() / 3600)
            if left > usd:
                waiting[0][1] = left - usd
                usd = 0
            else:
                usd -= left
                waiting.popleft()
    return round(median(held), 1) if held else None


def counterparty_pattern(senders: int, recipients: int) -> str:
    """Words for how many accounts are on each side. "Many" is rule R3's threshold."""
    if senders >= MANY and recipients >= MANY:
        return "many senders and many recipients"
    if senders >= MANY:
        return "many senders and few or no recipients: fan-in, not fan-out"
    if recipients >= MANY:
        return "few or no senders and many recipients: fan-out, not fan-in"
    return "few senders and few recipients: neither fan-in nor fan-out"


def money_pattern(inbound: float, outbound: float) -> str:
    """Words for all money in against all money out, whatever the payment type."""
    if not inbound or not outbound:
        return "money only went out" if outbound else "money only came in"
    if outbound > 1.3 * inbound:
        return "much more money went out than came in"
    if outbound >= 0.7 * inbound:
        return "about as much money went out as came in"
    return "much more money came in than went out"


def relay_pattern(inbound: float, outbound: float) -> str:
    """Words for how ACH money in compares with ACH money out."""
    if not inbound and not outbound:
        return "no ACH payments"
    if not inbound:
        return "ACH money only went out"
    if not outbound:
        return "ACH money only came in"
    if outbound > 1.3 * inbound:
        return "more ACH money went out than came in, so it was not just relayed"
    if outbound >= 0.7 * inbound:
        return "about as much ACH money went out as came in, as in a relay account"
    return "most ACH money stayed in the account"


def volume_pattern(ratio: float | None) -> str:
    if ratio is None:
        return "nothing declared to compare with"
    if ratio <= 1.5:
        return "in line with the declared volume"
    if ratio <= 3:
        return "somewhat above the declared volume, as is common"
    if ratio <= 10:
        return "well above the declared volume"
    return "far above the declared volume"


def pass_through(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    """How much ACH money left again, and how quickly (rule R2 looks at ACH)."""
    rows = conn.execute(
        LEGS
        + """
        SELECT ts, usd::float AS usd, inbound FROM legs WHERE payment_format = 'ACH'
        ORDER BY ts, inbound DESC, txn_id""",
        alert.params,
    ).fetchall()
    inbound = sum(r["usd"] for r in rows if r["inbound"])
    outbound = sum(r["usd"] for r in rows if not r["inbound"])
    share = _share(outbound, inbound)
    return log.add(
        "txn",
        "pass_through",
        _ref(alert),
        {
            "ach_inbound_usd": round(inbound, 2),
            "ach_outbound_usd": round(outbound, 2),
            # Far above 1 it says nothing about relaying, and reads like an error.
            "ach_outbound_to_inbound_share": share if share and share <= 2 else None,
            "relay_pattern": relay_pattern(inbound, outbound),
            "median_hold_hours": hold_hours(
                (r["ts"], r["usd"], r["inbound"]) for r in rows
            ),
        },
    )


def round_amounts(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    """Payments in whole hundreds of the currency they were paid in."""
    value = _one(
        conn,
        """
        SELECT count(*) AS payment_count,
          count(*) FILTER (WHERE mod(amount_paid, 100) = 0) AS round_count
        FROM transactions
        WHERE (src = %(account)s OR dst = %(account)s) AND src <> dst
          AND ts >= %(start)s AND ts < %(end)s""",
        alert.params,
    )
    value["round_share"] = _share(value["round_count"], value["payment_count"])
    return log.add("txn", "round_amounts", _ref(alert), value)


def kyc_profile(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    """What the customer does. Who they are is left to `screening.identity`.

    The declared volume is only reported by `expected_vs_actual`, already scaled to the
    window. Shown raw, models compare it with the wrong totals.
    """
    row = _one(
        conn,
        """
        SELECT customer_id, customer_type, occupation_or_industry,
          onboarded AS onboarded_date, risk_rating
        FROM customers JOIN accounts USING (customer_id)
        WHERE account_id = %(account)s""",
        alert.params,
    )
    ref = {"table": "customers", "ids": [row["customer_id"]]}
    return log.add("kyc", "kyc_profile", ref, row)


def expected_vs_actual(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    """Volume in the window against the declared monthly volume, prorated."""
    row = _one(
        conn,
        LEGS
        + """
        SELECT coalesce(sum(usd), 0)::float AS actual_usd,
          (SELECT declared_monthly_usd::float FROM customers
           JOIN accounts USING (customer_id) WHERE account_id = %(account)s) AS declared
        FROM legs""",
        alert.params,
    )
    days = (alert.window_end - alert.window_start).days
    expected = round(row["declared"] * days / 30, 2)
    ratio = _share(row["actual_usd"], expected)
    return log.add(
        "kyc",
        "expected_vs_actual",
        _ref(alert, "transactions, customers"),
        {
            "window_days": days,
            "expected_in_window_usd": expected,
            "actual_usd": row["actual_usd"],
            "actual_to_expected_ratio": ratio,
            "volume_pattern": volume_pattern(ratio),
        },
    )


def case_facts(conn: Connection, alert: Alert, log: EvidenceLog) -> None:
    """The facts every agent gets. `intake` collects them."""
    window_aggregates(conn, alert, log)
    kyc_profile(conn, alert, log)


def run_all(conn: Connection, alert: Alert, log: EvidenceLog) -> None:
    for tool in (cash_structuring, pass_through, round_amounts, expected_vs_actual):
        tool(conn, alert, log)
