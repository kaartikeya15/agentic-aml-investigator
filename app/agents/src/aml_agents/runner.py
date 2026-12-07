"""Run and resume cases with time budgets, and wire the real dependencies together."""

import asyncio
import json
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.conninfo import make_conninfo

from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT, load_yaml
from aml_agents.graph.build import Graph, build_graph
from aml_agents.graph.nodes import Nodes
from aml_agents.graph.state import CaseState
from aml_agents.llm import LLM, Priority, Record
from aml_agents.risk import RiskModel
from aml_agents.schemas import Review
from aml_agents.store import PostgresTools, Store, agent_kwargs, open_pool, setup

RECURSION_LIMIT = 25
CONFIG = REPO_ROOT / "app" / "agents" / "config"
TRACES = REPO_ROOT / "data" / "traces"
RunMode = Literal["eval", "bench", "live"]


@dataclass
class Runner:
    graph: Graph
    store: Store
    timeouts: dict[str, float]

    def _config(self, case_id: str) -> RunnableConfig:
        return {
            "configurable": {"thread_id": case_id},
            "recursion_limit": RECURSION_LIMIT,
        }

    async def start(
        self, alert_id: str, priority: Priority = "batch", run_mode: RunMode = "live"
    ) -> str:
        """Run a new case until it needs a person or is finished. Returns its id."""
        case_id = f"C{alert_id[1:]}-{secrets.token_hex(3)}"
        await asyncio.to_thread(self.store.create_case, case_id, alert_id)
        first: CaseState = {
            "case_id": case_id,
            "alert_id": alert_id,
            "priority": priority,
            "run_mode": run_mode,
        }
        try:
            async with asyncio.timeout(self.timeouts[priority]):
                await self.graph.ainvoke(first, self._config(case_id))
        except TimeoutError:
            await self._failed(case_id, "timeout", "case time budget used up")
        except Exception as error:
            await self._failed(case_id, "error", f"{type(error).__name__}: {error}")
            raise
        else:
            snapshot = await self.graph.aget_state(self._config(case_id))
            if snapshot.next:
                await asyncio.to_thread(self.store.set_status, case_id, "in_review")
        return case_id

    async def _failed(self, case_id: str, status: str, why: str) -> None:
        await asyncio.to_thread(self.store.audit, case_id, status, {"reason": why})
        await asyncio.to_thread(self.store.set_status, case_id, status)

    async def review(self, case_id: str, review: Review) -> CaseState:
        """Resume a case that is waiting in `human_review`."""
        snapshot = await self.graph.aget_state(self._config(case_id))
        if snapshot.next != ("human_review",):
            raise ValueError(f"{case_id} is not waiting for review")
        answer: Command[Any] = Command(resume=review.model_dump())
        await self.graph.ainvoke(answer, self._config(case_id))
        return await self.state(case_id)

    async def state(self, case_id: str) -> CaseState:
        snapshot = await self.graph.aget_state(self._config(case_id))
        return cast(CaseState, snapshot.values)


def recorder(store: Store) -> Any:
    """Every LLM call goes to the audit log, and in bench mode to a trace file too."""

    def record(r: Record) -> None:
        store.audit(r["case_id"], "llm_call", r)
        if r["run_mode"] == "bench":
            TRACES.mkdir(parents=True, exist_ok=True)
            with (TRACES / "requests.jsonl").open("a") as f:
                f.write(json.dumps(r, default=str) + "\n")

    return record


@asynccontextmanager
async def open_runner() -> AsyncIterator[Runner]:
    dsn = db.admin_dsn()
    await asyncio.to_thread(setup, dsn)
    config = load_yaml(CONFIG / "graph.yaml")
    risk_path = REPO_ROOT / "data" / "config" / f"risk.{config['risk_model']}.json"
    pool = open_pool(dsn)
    try:
        store = Store(pool)
        nodes = Nodes(
            LLM(load_yaml(CONFIG / "models.yaml"), recorder(store)),
            PostgresTools(pool),
            RiskModel.load(risk_path),
            config,
            store.finalized,
        )
        async with open_checkpointer(dsn) as saver:
            yield Runner(build_graph(nodes, saver), store, config["case_timeout_s"])
    finally:
        pool.close()


@asynccontextmanager
async def open_checkpointer(dsn: str) -> AsyncIterator[AsyncPostgresSaver]:
    async with AsyncPostgresSaver.from_conn_string(
        make_conninfo(dsn, **agent_kwargs())
    ) as saver:
        yield saver
