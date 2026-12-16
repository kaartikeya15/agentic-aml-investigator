"""Counterparty-network tools for `network_analyst`.

They look at everything up to the alert's end, because layering often starts before the
window that triggered the rule. Very busy accounts (hubs) are not expanded: almost
everyone is connected through them, so paths across them mean little.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from aml_agents.schemas import Evidence
from aml_agents.tools.base import Alert, Connection, EvidenceLog

HUB_PAYMENTS = 200  # an account with more payments than this, one way, is a hub
SUBJECT_PAYMENTS = 5000
MAX_FRONTIER = 3000
# Following the money: the next payment has a similar amount and comes soon after.
MAX_GAP = timedelta(days=4)
MIN_KEPT, MAX_KEPT = 0.8, 1.25
MAX_STEPS = 8  # in each direction
MAX_MATCHES = 20  # more than this and a payment can't be followed with any confidence
MAX_STARTS = 500
TOP_LISTED = 3  # per list: every node that judges the case reads them
Direction = Literal["out", "in"]


@dataclass(frozen=True, order=True)
class Payment:
    ts: datetime
    txn_id: int
    src: str
    dst: str
    usd: float


@dataclass
class Neighbourhood:
    """Payments up to 2 steps downstream and 2 upstream of an account."""

    subject: str
    payments: set[Payment]
    hubs: set[str]
    truncated: bool


def _payments(
    conn: Connection, accounts: list[str], end: datetime, direction: Direction, cap: int
) -> dict[str, list[Payment]]:
    """Up to `cap` + 1 payments per account, so the caller can tell it was exceeded."""
    side = "src" if direction == "out" else "dst"
    rows = conn.execute(
        f"""
        SELECT a.id, t.ts, t.txn_id, t.src, t.dst, t.usd::float AS usd
        FROM unnest(%s::text[]) AS a(id)
        CROSS JOIN LATERAL (
          SELECT * FROM transactions
          WHERE {side} = a.id AND ts < %s AND src <> dst
          ORDER BY ts DESC, txn_id DESC LIMIT %s
        ) t""",
        (accounts, end, cap + 1),
    ).fetchall()
    out: dict[str, list[Payment]] = defaultdict(list)
    for r in rows:
        out[r.pop("id")].append(Payment(**r))
    return out


def neighbourhood(conn: Connection, alert: Alert) -> Neighbourhood:
    near = Neighbourhood(alert.account_id, set(), set(), False)
    directions: tuple[Direction, ...] = ("out", "in")
    for direction in directions:
        seen = {alert.account_id}
        frontier = [alert.account_id]
        for step in range(2):
            cap = SUBJECT_PAYMENTS if step == 0 else HUB_PAYMENTS
            reached: set[str] = set()
            found = _payments(conn, frontier, alert.window_end, direction, cap)
            for account, payments in found.items():
                if len(payments) > cap:
                    if step == 0:
                        near.truncated = True
                        payments = payments[:cap]
                    else:
                        near.hubs.add(account)
                        continue
                near.payments.update(payments)
                reached |= {p.dst if direction == "out" else p.src for p in payments}
            frontier = sorted(reached - seen)
            seen |= reached
            if len(frontier) > MAX_FRONTIER:
                near.truncated = True
                frontier = frontier[:MAX_FRONTIER]
    return near


def _follow(
    conn: Connection,
    frontier: list[Payment],
    end: datetime,
    direction: Direction,
    only_ach: bool,
) -> list[tuple[Payment, Payment]]:
    """Pairs of (payment, a payment that could be the same money moving on)."""
    if direction == "out":
        match = "t.src = f.account AND t.ts >= f.ts AND t.ts <= f.ts + %(gap)s"
    else:
        match = "t.dst = f.account AND t.ts <= f.ts AND t.ts >= f.ts - %(gap)s"
    rows = conn.execute(
        f"""
        SELECT f.n, t.ts, t.txn_id, t.src, t.dst, t.usd::float AS usd
        FROM unnest(%(accounts)s::text[], %(times)s::timestamp[], %(low)s::numeric[],
          %(high)s::numeric[]) WITH ORDINALITY AS f(account, ts, low, high, n)
        CROSS JOIN LATERAL (
          SELECT * FROM transactions t
          WHERE {match} AND t.ts < %(end)s AND t.src <> t.dst
            AND t.usd BETWEEN f.low AND f.high
            {"AND t.payment_format = 'ACH'" if only_ach else ""}
          LIMIT %(cap)s
        ) t ORDER BY f.n, t.ts, t.txn_id""",
        {
            "accounts": [p.dst if direction == "out" else p.src for p in frontier],
            "times": [p.ts for p in frontier],
            "low": [p.usd * MIN_KEPT for p in frontier],
            "high": [p.usd * MAX_KEPT for p in frontier],
            "gap": MAX_GAP,
            "end": end,
            "cap": MAX_MATCHES + 1,
        },
    ).fetchall()
    found: dict[int, list[Payment]] = defaultdict(list)
    for r in rows:
        found[r.pop("n")].append(Payment(**r))
    return [
        (frontier[n - 1], p)
        for n, payments in found.items()
        if len(payments) <= MAX_MATCHES
        for p in payments
    ]


def trails(
    conn: Connection,
    alert: Alert,
    starts: list[Payment],
    direction: Direction,
    only_ach: bool = False,
) -> list[list[Payment]]:
    """Every trail of similar payments from `starts`, one per payment reached.

    Each trail begins at the subject's own payment. No account appears twice, except
    that a trail may end back at the subject.
    """
    found = {p: [p] for p in starts}
    frontier = list(starts)
    for _ in range(MAX_STEPS - 1):
        if not frontier:
            break
        following = []
        for previous, p in _follow(
            conn, frontier, alert.window_end, direction, only_ach
        ):
            if p in found:
                continue
            trail = found[previous]
            reached = p.dst if direction == "out" else p.src
            visited = {x.dst if direction == "out" else x.src for x in trail}
            if reached in visited:
                continue
            found[p] = [*trail, p]
            if reached != alert.account_id:
                following.append(p)
        frontier = following[:MAX_FRONTIER]
    return list(found.values())


def _could_be_same_money(inbound: Payment, outbound: Payment) -> bool:
    return (
        timedelta(0) <= outbound.ts - inbound.ts <= MAX_GAP
        and MIN_KEPT * inbound.usd <= outbound.usd <= MAX_KEPT * inbound.usd
    )


def cycles(
    subject: str, forward: list[list[Payment]], backward: list[list[Payment]]
) -> list[list[Payment]]:
    """Loops through the subject, wherever in the loop it sits, in time order.

    Two-payment loops (A pays B, B pays A) are ordinary business and are left out.
    """
    routes: dict[frozenset[str], list[Payment]] = {}

    def keep(loop: list[Payment]) -> None:
        accounts = frozenset(p.src for p in loop)
        if len(loop) >= 3 and len(accounts) == len(loop):
            routes.setdefault(accounts, loop)

    # The subject started the loop: a forward trail comes back to it.
    for trail in forward:
        if trail[-1].dst == subject:
            keep(trail)
    # The subject is in the middle: a trail into it started where a trail out ends.
    by_origin: dict[str, list[list[Payment]]] = defaultdict(list)
    for trail in backward:
        by_origin[trail[-1].src].append(trail)
    for trail in forward:
        for into in by_origin.get(trail[-1].dst, []):
            if _could_be_same_money(into[0], trail[0]):
                keep([*reversed(into), *trail])
    return sorted(routes.values(), key=lambda c: (len(c), c))


def longest_chain(
    forward: list[list[Payment]], backward: list[list[Payment]]
) -> list[Payment]:
    """The longest run of similar payments that passes through the subject."""
    best_into: dict[Payment, list[Payment]] = {}
    for trail in backward:
        if len(trail) > len(best_into.get(trail[0], [])):
            best_into[trail[0]] = trail
    best_out: dict[Payment, list[Payment]] = {}
    for trail in forward:
        if len(trail) > len(best_out.get(trail[0], [])):
            best_out[trail[0]] = trail
    best: list[Payment] = []
    for first_in, into in best_into.items():
        for first_out, out in best_out.items():
            longer = len(into) + len(out) > len(best)
            if longer and _could_be_same_money(first_in, first_out):
                best = [*reversed(into), *out]
    return best


def common_endpoints(
    near: Neighbourhood, direction: Direction
) -> list[tuple[str, int]]:
    """Accounts linked to the subject through 2 or more different intermediaries.

    Downstream, this is money split up and collected again (scatter-gather).
    """
    links: dict[str, set[str]] = defaultdict(set)
    for p in near.payments:
        a, b = (p.src, p.dst) if direction == "out" else (p.dst, p.src)
        links[a].add(b)
    middle = links[near.subject]
    via: dict[str, int] = defaultdict(int)
    for m in middle:
        for end in links[m] - {near.subject}:
            via[end] += 1
    found = [(a, n) for a, n in via.items() if n >= 2]
    return sorted(found, key=lambda x: (-x[1], x[0]))


def _ref(alert: Alert) -> dict[str, object]:
    query = {"account": alert.account_id, "end": alert.window_end}
    return {"table": "transactions", "query": query}


def counterparty_graph(alert: Alert, near: Neighbourhood, log: EvidenceLog) -> Evidence:
    """Who paid the customer and whom the customer paid, in the alert period and before.

    Separate lists whose names say who paid whom and when: given one mixed list, a
    model took the biggest sender, then an account last paid before the alert, for the
    biggest recipient.
    """
    during: dict[Direction, dict[str, float]] = {"in": {}, "out": {}}
    before: dict[Direction, dict[str, float]] = {"in": {}, "out": {}}
    for p in near.payments:
        if near.subject not in (p.src, p.dst):
            continue
        direction: Direction = "in" if p.dst == near.subject else "out"
        other = p.src if direction == "in" else p.dst
        totals = (during if p.ts >= alert.window_start else before)[direction]
        totals[other] = totals.get(other, 0.0) + p.usd
    senders, recipients = during["in"], during["out"]
    return log.add(
        "graph",
        "counterparty_graph",
        _ref(alert),
        {
            "flow_in_alert_period": _flow(len(senders), len(recipients)),
            "senders_in_alert_period_count": len(senders),
            "recipients_in_alert_period_count": len(recipients),
            "both_sender_and_recipient_count": len(senders.keys() & recipients.keys()),
            "accounts_in_neighbourhood_count": len(
                {a for p in near.payments for a in (p.src, p.dst)}
            ),
            "hubs_not_expanded_count": len(near.hubs),
            "truncated": near.truncated,
            "top_senders_in_alert_period": _top(senders, "paid_to_customer_usd"),
            "top_recipients_in_alert_period": _top(
                recipients, "received_from_customer_usd"
            ),
            "top_senders_before_alert": _top(before["in"], "paid_to_customer_usd"),
            "top_recipients_before_alert": _top(
                before["out"], "received_from_customer_usd"
            ),
        },
    )


def _flow(senders: int, recipients: int) -> str:
    if senders and recipients:
        return "the customer both received and sent money"
    if senders:
        return "the customer only received money, so nobody was paid by the customer"
    if recipients:
        return "the customer only sent money, so nobody paid the customer"
    return "the customer neither received nor sent money"


def _top(totals: dict[str, float], field: str) -> list[dict[str, object]]:
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"account": a, field: round(usd, 2)} for a, usd in ranked[:TOP_LISTED]]


def _describe(payments: list[Payment]) -> dict[str, object]:
    return {
        "payment_count": len(payments),
        "route": " -> ".join([payments[0].src, *(p.dst for p in payments)]),
        "first_usd": payments[0].usd,
        "last_usd": payments[-1].usd,
        "start_date": payments[0].ts.date(),
        "end_date": payments[-1].ts.date(),
    }


def follow_money(
    conn: Connection, alert: Alert, near: Neighbourhood, log: EvidenceLog
) -> Evidence:
    """Loops and chains of similar payments through the subject."""
    own = sorted(near.payments, reverse=True)
    sent = [p for p in own if p.src == near.subject][:MAX_STARTS]
    received = [p for p in own if p.dst == near.subject][:MAX_STARTS]
    forward = trails(conn, alert, sent, "out")
    backward = trails(conn, alert, received, "in")
    loops = cycles(near.subject, forward, backward)
    chain = longest_chain(forward, backward)
    return log.add(
        "graph",
        "follow_money",
        {**_ref(alert), "ids": [p.txn_id for c in [*loops[:3], chain] for p in c]},
        {
            "cycle_count": len(loops),
            "cycles": [_describe(c) for c in loops[:3]],
            "longest_chain_payment_count": len(chain),
            "chain_pattern": "unusually long" if len(chain) >= 4 else "ordinary",
            "longest_chain": _describe(chain) if chain else None,
        },
    )


def find_common_endpoints(
    alert: Alert, near: Neighbourhood, log: EvidenceLog
) -> Evidence:
    down, up = common_endpoints(near, "out"), common_endpoints(near, "in")

    def top(found: list[tuple[str, int]]) -> list[dict[str, object]]:
        return [{"account": a, "intermediary_count": n} for a, n in found[:3]]

    return log.add(
        "graph",
        "find_common_endpoints",
        _ref(alert),
        {
            "shared_destination_count": len(down),
            "shared_destinations": top(down),
            "shared_origin_count": len(up),
            "shared_origins": top(up),
        },
    )


def run_all(conn: Connection, alert: Alert, log: EvidenceLog) -> None:
    near = neighbourhood(conn, alert)
    counterparty_graph(alert, near, log)
    follow_money(conn, alert, near, log)
    find_common_endpoints(alert, near, log)
    from aml_agents.tools.ach import ach_network  # it builds on this module

    ach_network(conn, alert, log)
