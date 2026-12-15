"""Run and resume cases with time budgets, and wire the real dependencies together."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.conninfo import make_conninfo

from aml_agents.ask import answer_question
from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT, Config, load_yaml
from aml_agents.graph.build import Graph, build_graph
from aml_agents.graph.nodes import Nodes
from aml_agents.graph.state import CaseState, Json
from aml_agents.llm import LLM, Priority, Record
from aml_agents.risk import RiskModel
from aml_agents.schemas import Evidence, Review
from aml_agents.store import PostgresTools, Store, agent_kwargs, open_pool, setup

RECURSION_LIMIT = 25
CONFIG = REPO_ROOT / "app" / "agents" / "config"
TRACES = REPO_ROOT / "data" / "traces"
RunMode = Literal["eval", "bench", "live"]


def models_config() -> Config:
    """`models.yaml`. `AML_LLM_URL` points every role at one other server (Docker)."""
    config = load_yaml(CONFIG / "models.yaml")
    if url := os.environ.get("AML_LLM_URL"):
        for role in config["roles"].values():
            role["base_url"] = url
    return config


@dataclass
class Runner:
    graph: Graph
    store: Store
    timeouts: dict[str, float]
    nodes: Nodes

    def _config(self, case_id: str) -> RunnableConfig:
        return {
            "configurable": {"thread_id": case_id},
            "recursion_limit": RECURSION_LIMIT,
        }

    async def start(
        self, alert_id: str, priority: Priority = "batch", run_mode: RunMode = "live"
    ) -> str:
        """Run a new case until it needs a person or is finished. Returns its id."""
        case_id = await asyncio.to_thread(self.store.create_case, alert_id, priority)
        await self.run(case_id, alert_id, priority, run_mode)
        return case_id

    async def run(
        self,
        case_id: str,
        alert_id: str,
        priority: Priority = "batch",
        run_mode: RunMode = "live",
    ) -> None:
        """Run a created case. One that was interrupted resumes from its checkpoint."""
        first: CaseState = {
            "case_id": case_id,
            "alert_id": alert_id,
            "priority": priority,
            "run_mode": run_mode,
        }
        snapshot = await self.graph.aget_state(self._config(case_id))
        try:
            async with asyncio.timeout(self.timeouts[priority]):
                await self._drive(None if snapshot.values else first, case_id)
        except TimeoutError:
            await self._failed(case_id, "timeout", "case time budget used up")
        except Exception as error:
            await self._failed(case_id, "error", f"{type(error).__name__}: {error}")
            raise
        else:
            snapshot = await self.graph.aget_state(self._config(case_id))
            if snapshot.next:
                await asyncio.to_thread(self.store.set_status, case_id, "in_review")

    async def _drive(self, payload: Any, case_id: str) -> None:
        """Run the graph, writing a `step` to the audit log as each node finishes.

        The API streams these to the screen as progress.
        """
        async for update in self.graph.astream(
            payload, self._config(case_id), stream_mode="updates"
        ):
            for node in update:
                if not node.startswith("__"):
                    detail = {"node": node}
                    await asyncio.to_thread(self.store.audit, case_id, "step", detail)

    async def _failed(self, case_id: str, status: str, why: str) -> None:
        await asyncio.to_thread(self.store.audit, case_id, status, {"reason": why})
        await asyncio.to_thread(self.store.set_status, case_id, status)

    async def review(self, case_id: str, review: Review) -> CaseState:
        """Resume a case that is waiting in `human_review`."""
        snapshot = await self.graph.aget_state(self._config(case_id))
        if snapshot.next != ("human_review",):
            raise ValueError(f"{case_id} is not waiting for review")
        await asyncio.to_thread(
            self.store.audit, case_id, "review", review.model_dump()
        )
        answer: Command[Any] = Command(resume=review.model_dump())
        await self._drive(answer, case_id)
        return await self.state(case_id)

    async def waiting_for(self, case_id: str) -> list[str]:
        """The nodes the case is paused before, such as `human_review`."""
        snapshot = await self.graph.aget_state(self._config(case_id))
        return list(snapshot.next)

    async def ask(self, case_id: str, question: str) -> Json:
        """Answer a follow-up question. It never changes the case."""
        state = await self.state(case_id)
        if not state.get("evidence"):
            raise ValueError(f"{case_id} has no evidence yet")
        await asyncio.to_thread(
            self.store.audit, case_id, "question", {"question": question}
        )
        answers = await asyncio.to_thread(self.store.answers, case_id)
        earlier = [Evidence(**e) for a in answers for e in a["evidence"]]
        answer = await answer_question(
            self.nodes.llm, self.nodes.tools, state, question, earlier
        )
        await asyncio.to_thread(self.store.audit, case_id, "ask", answer)
        return answer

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
            LLM(models_config(), recorder(store)),
            PostgresTools(pool),
            RiskModel.load(risk_path),
            config,
            store.finalized,
        )
        async with open_checkpointer(dsn) as saver:
            yield Runner(
                build_graph(nodes, saver), store, config["case_timeout_s"], nodes
            )
    finally:
        pool.close()


@asynccontextmanager
async def open_checkpointer(dsn: str) -> AsyncIterator[AsyncPostgresSaver]:
    async with AsyncPostgresSaver.from_conn_string(
        make_conninfo(dsn, **agent_kwargs())
    ) as saver:
        yield saver
