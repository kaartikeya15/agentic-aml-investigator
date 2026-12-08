"""Tool logic on small inputs, and the risk score (spec 11)."""

from datetime import date, datetime, timedelta
from typing import Any

import pytest

from aml_agents.data.common import REPO_ROOT
from aml_agents.risk import RiskModel, risk_features
from aml_agents.schemas import NewsReading
from aml_agents.tools.base import EvidenceLog
from aml_agents.tools.network import (
    Neighbourhood,
    Payment,
    common_endpoints,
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
from aml_agents.tools.txn import hold_hours, relay_pattern, volume_pattern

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


def test_common_endpoint_needs_two_intermediaries() -> None:
    split = {pay(0, "s", "a"), pay(1, "s", "b"), pay(2, "a", "z"), pay(3, "b", "z")}
    single = {pay(4, "a", "y")}
    near = Neighbourhood("s", split | single, set(), False)
    assert common_endpoints(near, "out") == [("z", 2)]
    assert common_endpoints(near, "in") == []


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
    model = RiskModel.load(REPO_ROOT / "data/config/risk.v2.json")
    log = EvidenceLog()
    calm = risk_features(log.items, "R2", False, False)
    log.add("graph", "follow_money", {}, {"cycle_count": 1})
    loop = risk_features(log.items, "R2", False, False)
    listed = risk_features(log.items, "R2", True, False)
    scores = [model.score(f) for f in (calm, loop, listed)]
    assert scores == sorted(scores) and 0 < scores[0] < scores[2] < 1
    assert not {"country", "nationality", "age"} & model.weights.keys()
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
