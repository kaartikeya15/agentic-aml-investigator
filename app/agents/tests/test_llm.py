"""Staying under the provider's limit, and reading its key (contract 01)."""

import time
from typing import Literal

import pytest

from aml_agents.llm import CallContext, LLMFailure, Pace, build_messages
from aml_agents.runner import models_config
from aml_agents.schemas import Decision
from tests.fakes import FakeServer


async def test_requests_are_spaced_out() -> None:
    pace = Pace(per_minute=1200)  # one every 50 ms
    started = time.monotonic()
    for _ in range(4):
        await pace.wait()
    assert time.monotonic() - started >= 0.14


async def test_a_rate_limit_holds_back_every_request() -> None:
    pace = Pace(per_minute=None)
    await pace.hold(0.1)
    started = time.monotonic()
    await pace.wait()
    assert time.monotonic() - started >= 0.09


async def test_a_backup_model_takes_over_in_live_cases_only() -> None:
    role = {"base_url": "http://fake/v1", "model": "first", "backups": ["second"]}
    server = FakeServer()
    server.refusing = {"first"}
    llm = server.llm(roles={"reasoner": role})

    async def decide(run_mode: Literal["eval", "live"]) -> str:
        ctx = CallContext("C1", run_mode=run_mode)
        messages = build_messages("decision", {}, {})
        await llm.call(ctx, "decision", "reasoner", messages, Decision, 100)
        model: str = server.records[-1]["model"]  # the audit log names the one used
        return model

    assert await decide("live") == "second"
    with pytest.raises(LLMFailure, match="RateLimitError"):
        await decide("eval")


def test_the_key_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", "secret")
    monkeypatch.setenv("AML_MODEL", "other/model")
    roles = models_config()["roles"].values()
    assert {(r["api_key"], r["model"]) for r in roles} == {("secret", "other/model")}
    monkeypatch.delenv("NVIDIA_API_KEY")
    with pytest.raises(RuntimeError, match="NVIDIA_API_KEY is not set"):
        models_config()
