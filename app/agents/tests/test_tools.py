"""Tool logic on small inputs, and the risk score (spec 11)."""

import math
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from aml_agents.data.common import REPO_ROOT, load_yaml
from aml_agents.risk import TOPICS, RiskModel, risk_features
from aml_agents.schemas import NewsReading
from aml_agents.tools.ach import relays
from aml_agents.tools.base import Alert, EvidenceLog
from aml_agents.tools.network import (
    Neighbourhood,
    Payment,
    common_endpoints,
    counterparty_graph,
    cycles,
    longest_chain,
)
from aml_agents.tools.screening import (
    ScreeningIndex,
    media_search,
    news_verdict,
    normalize,
    sanctions_match,
    sanctions_verdict,
)
from aml_agents.tools.txn import (
    MANY,
    counterparty_pattern,
    hold_hours,
    money_pattern,
    relay_pattern,
    volume_pattern,
)

T0 = datetime(2022, 9, 1)


def pay(hour: int, src: str, dst: str, usd: float = 100.0) -> Payment:
    return Payment(T0 + timedelta(hours=hour), hour, src, dst, usd)


def test_hold_time_matches_money_out_to_the_earliest_money_in() -> None:
    def leg(hour: int, usd: float, inbound: bool) -> tuple[datetime, float, bool]:
        return T0 + timedelta(hours=hour), usd, inbound

    legs = [leg(0, 100, True), leg(4, 100, True), leg(10, 150, False)]
    assert hold_hours(legs) == 8.0  # 10 hours for the first 100, 6 for the next 50
    assert hold_hours([leg(0, 5, False)]) is None


def test_cycle_found_when_subject_started_it() -> None:
    loop = [pay(0, "s", "a"), pay(1, "a", "b"), pay(2, "b", "s")]
    forward = [loop[:1], loop[:2], loop]
    assert cycles("s", forward, []) == [loop]


def test_cycle_found_when_subject_is_in_the_middle() -> None:
    loop = [pay(0, "x", "a"), pay(1, "a", "s"), pay(2, "s", "b"), pay(3, "b", "x")]
    backward = [[loop[1]], [loop[1], loop[0]]]
    forward = [[loop[2]], [loop[2], loop[3]]]
    assert cycles("s", forward, backward) == [loop]
    assert longest_chain(forward, backward) == loop


def test_money_that_left_before_it_arrived_is_not_a_cycle() -> None:
    into, out = [pay(9, "a", "s"), pay(8, "x", "a")], [pay(2, "s", "x")]
    assert cycles("s", [out], [into]) == []


def test_paying_each_other_is_not_a_cycle() -> None:
    there, back = pay(0, "s", "a"), pay(1, "a", "s")
    assert cycles("s", [[there], [there, back]], [[back]]) == []


def test_relays_count_similar_and_same_amounts_passed_on() -> None:
    received = [pay(0, "a", "s", 100), pay(1, "b", "s", 500)]
    sent = [pay(5, "s", "c", 99), pay(6, "s", "d", 85), pay(200, "s", "e", 500)]
    assert relays(received, sent) == (2, 1)  # the last one comes too late


def test_common_endpoint_needs_two_intermediaries() -> None:
    split = {pay(0, "s", "a"), pay(1, "s", "b"), pay(2, "a", "z"), pay(3, "b", "z")}
    single = {pay(4, "a", "y")}
    near = Neighbourhood("s", split | single, set(), False)
    assert common_endpoints(near, "out") == [("z", 2)]
    assert common_endpoints(near, "in") == []


def test_fan_direction_uses_the_alert_rules_threshold() -> None:
    rules = load_yaml(REPO_ROOT / "data/config/rules.yaml")
    assert rules["r3_fan_in_out"]["min_counterparties"] == MANY
    assert "fan-in, not fan-out" in counterparty_pattern(11, 1)
    assert "fan-out, not fan-in" in counterparty_pattern(0, 10)
    assert "neither" in counterparty_pattern(9, 9)


def test_money_pattern_never_calls_different_amounts_the_same() -> None:
    assert money_pattern(617_853, 2_649_862) == "much more money went out than came in"
    assert "about as much" in money_pattern(100, 95)
    assert money_pattern(100, 0) == "money only came in"


def counterparties(payments: set[Payment]) -> dict[str, Any]:
    """The evidence for customer "s", with an alert period starting at hour 10."""
    start = T0 + timedelta(hours=10)
    alert = Alert("A1", "s", "R3", start, T0 + timedelta(hours=99))
    near = Neighbourhood("s", payments, set(), False)
    return counterparty_graph(alert, near, EvidenceLog()).value


def test_payments_before_the_alert_do_not_count_as_alert_recipients() -> None:
    value = counterparties({pay(1, "s", "old", 900), pay(11, "a", "s", 50)})
    assert "only received money" in value["flow_in_alert_period"]
    assert value["recipients_in_alert_period_count"] == 0
    assert value["top_recipients_in_alert_period"] == []
    assert value["top_recipients_before_alert"] == [
        {"account": "old", "received_from_customer_usd": 900.0}
    ]
    assert value["top_senders_in_alert_period"] == [
        {"account": "a", "paid_to_customer_usd": 50.0}
    ]


def test_an_account_can_be_sender_and_recipient() -> None:
    value = counterparties(
        {
            pay(1, "s", "early", 900),
            pay(11, "s", "both", 20),
            pay(12, "both", "s", 30),
            pay(13, "both", "elsewhere", 999),
        }
    )
    assert value["top_recipients_in_alert_period"] == [
        {"account": "both", "received_from_customer_usd": 20.0}
    ]
    assert value["both_sender_and_recipient_count"] == 1
    assert "both received and sent" in value["flow_in_alert_period"]


INDEX = ScreeningIndex(
    listed=[
        {
            "sdn_id": 1,
            "name": "Testy Öğüt Doe",
            "program": "X",
            "dob": date(1970, 1, 1),
            "country": "Spain",
        }
    ],
    listed_names=[normalize("Testy Öğüt Doe")],
    media=[
        {
            "media_id": 1,
            "published": date(2022, 1, 1),
            "headline": "Fraud charges filed against Ann Lee",
            "body": "Ann Lee (40, lawyer) was charged in Leeds.",
        }
    ],
    media_text=[normalize("Fraud charges filed against Ann Lee Ann Lee 40 lawyer")],
)


def person(name: str, **changes: Any) -> dict[str, Any]:
    base = {
        "name": name,
        "customer_type": "individual",
        "dob": date(1970, 1, 1),
        "nationality": "France",
    }
    return {**base, **changes}


def test_sanctions_candidates_report_what_agrees() -> None:
    log = EvidenceLog()
    hit = sanctions_match(person("Testi Ogut Doe"), INDEX, log)
    assert hit.evidence_id == "S1"
    candidate = hit.value["candidates"][0]
    assert (candidate["dob_match"], candidate["country_match"]) == (True, False)
    for who in (person("Someone Else"), person("Testy Doe", customer_type="business")):
        assert sanctions_match(who, INDEX, log).value["candidate_count"] == 0


def test_media_matches_whole_names_only() -> None:
    log = EvidenceLog()
    assert media_search(person("Ann Lee"), INDEX, log).value["item_count"] == 1
    for other in ("Joann Lee", "Bob Lee"):
        assert media_search(person(other), INDEX, log).value["item_count"] == 0


def test_risk_model_matches_code_and_reacts_to_evidence() -> None:
    model = RiskModel.load(REPO_ROOT / "data/config/risk.v3.json")
    log = EvidenceLog()
    calm = risk_features(log.items, "R2", False, False)
    news = risk_features(log.items, "R2", False, True)
    assert 0 < model.score(calm) < model.score(news) < 1
    assert not {"country", "nationality", "age"} & set(model.features)
    # Every feature belongs to a topic, or its effect would go unexplained.
    assert {f for fs in TOPICS.values() for f in fs} == set(model.features)
    raised, _ = model.topics(news)
    assert "confirmed adverse news" in raised
    # The contributions add up to the score exactly.
    z = model.intercept + sum(model.contributions(news).values())
    assert model.score(news) == pytest.approx(1 / (1 + math.exp(-z)))
    with pytest.raises(ValueError, match="version"):
        model.score({"log_volume": 1.0})


def test_patterns_put_thresholds_into_words() -> None:
    assert "relay account" in relay_pattern(100, 90)
    assert "stayed" in relay_pattern(100, 10)
    assert "not just relayed" in relay_pattern(100, 5000)
    assert "only came in" in relay_pattern(100, 0)
    assert "common" in volume_pattern(2.5)
    assert volume_pattern(40).startswith("far above")


@pytest.mark.parametrize(
    ("dob", "country", "verdict"),
    [
        (True, True, "same"),
        (False, True, "different"),
        (True, False, "unclear"),
        (None, True, "unclear"),
    ],
)
def test_sanctions_verdict(dob: bool | None, country: bool, verdict: str) -> None:
    candidate = {"dob_match": dob, "country_match": country}
    assert sanctions_verdict(candidate) == verdict


@pytest.mark.parametrize(
    ("changes", "verdict"),
    [
        ({}, "same"),
        ({"city_in_item": "Paris"}, "different"),
        ({"age_in_item": 37}, "same"),  # an article from three years ago
        ({"age_in_item": 55}, "different"),
        ({"same_activity": False}, "different"),
        ({"activity_in_item": None, "same_activity": False}, "same"),
        ({"same_name": False}, "different"),
        ({"city_in_item": None}, "unclear"),
    ],
)
def test_news_verdict(changes: dict[str, Any], verdict: str) -> None:
    reading = {
        "index": 0,
        "city_in_item": "new york",
        "age_in_item": 40,
        "activity_in_item": "lawyer",
        "same_name": True,
        "same_activity": True,
        **changes,
    }
    who = {"city": "New York", "age": 40}
    assert news_verdict(who, NewsReading(**reading)) == verdict
