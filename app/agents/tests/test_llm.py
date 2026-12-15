"""Staying under the provider's limit, and reading its key (contract 01)."""

import time

import pytest

from aml_agents.llm import Pace
from aml_agents.runner import models_config


async def test_requests_are_spaced_out() -> None:
    pace = Pace(per_minute=1200)  # one every 50 ms
    started = time.monotonic()
    for _ in range(4):
        await pace.wait()
    assert time.monotonic() - started >= 0.14


def test_the_key_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", "secret")
    monkeypatch.setenv("AML_MODEL", "other/model")
    roles = models_config()["roles"].values()
    assert {(r["api_key"], r["model"]) for r in roles} == {("secret", "other/model")}
    monkeypatch.delenv("NVIDIA_API_KEY")
    with pytest.raises(RuntimeError, match="NVIDIA_API_KEY is not set"):
        models_config()
