"""Evaluation runs that stop, continue, and wait out the provider (spec 13)."""

from pathlib import Path
from typing import Any

import pytest

from aml_agents.evals.run import Progress, run_all

SETUP = {"model": "m", "code": "1"}


def result(alert_id: str, error: str | None = None) -> dict[str, Any]:
    errors = {"decision": error} if error else {}
    return {"alert_id": alert_id, "action": "close", "node_errors": errors}


async def yes() -> bool:
    return True


async def test_a_stopped_run_continues_where_it_left_off(tmp_path: Path) -> None:
    path, ran = tmp_path / "r.jsonl", []

    async def run(alert_id: str) -> dict[str, Any]:
        if alert_id == "c" and not stopped:
            stopped.append(True)
            raise RuntimeError("stopped")
        ran.append(alert_id)
        return result(alert_id)

    stopped: list[bool] = []
    with pytest.raises(RuntimeError, match="stopped"):
        await run_all(["a", "b", "c", "d"], Progress(path, SETUP), run, yes, 1)
    with path.open("a") as f:
        f.write('{"alert_id": "half a li')  # the machine died while writing
    again = Progress(path, SETUP)
    assert set(again.done) == {"a", "b"}
    await run_all(["a", "b", "c", "d"], again, run, yes, 1)
    assert ran == ["a", "b", "c", "d"]
    assert set(Progress(path, SETUP).done) == {"a", "b", "c", "d"}


async def test_refused_alerts_are_run_again_and_never_saved(tmp_path: Path) -> None:
    tries: dict[str, int] = {}
    checks = [False, False, True]

    async def run(alert_id: str) -> dict[str, Any]:
        tries[alert_id] = tries.get(alert_id, 0) + 1
        first = tries[alert_id] == 1
        return result(alert_id, "decision: RateLimitError" if first else None)

    async def available() -> bool:
        return checks.pop(0) if checks else True

    progress = Progress(tmp_path / "r.jsonl", SETUP)
    await run_all(["a", "b", "c"], progress, run, available, 2, retry_every_s=0)
    assert set(progress.done) == {"a", "b", "c"}
    assert all(not r["node_errors"] for r in progress.done.values())


async def test_a_bad_answer_is_the_systems_mistake_and_counts(tmp_path: Path) -> None:
    async def run(alert_id: str) -> dict[str, Any]:
        return result(alert_id, "decision: no valid answer: action missing")

    progress = Progress(tmp_path / "r.jsonl", SETUP)
    await run_all(["a"], progress, run, yes, 1)
    assert progress.done["a"]["node_errors"]


def test_a_run_never_mixes_two_setups(tmp_path: Path) -> None:
    Progress(tmp_path / "r.jsonl", SETUP)
    with pytest.raises(SystemExit, match="code"):
        Progress(tmp_path / "r.jsonl", {**SETUP, "code": "2"})
