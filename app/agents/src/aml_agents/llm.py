"""LLM client: prompt layout, structured output, retries and records (contract 01)."""

import asyncio
import hashlib
import json
import random
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx2 as httpx
from openai import APIConnectionError, APIError, APIStatusError, AsyncOpenAI
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam
from pydantic import BaseModel, ValidationError

PROMPTS = Path(__file__).parent / "prompts"
PROMPT_VERSIONS = {
    "shared": 5,
    "txn_analyst": 2,
    "network_analyst": 2,
    "screening": 2,
    "decision": 3,
    "sar_writer": 3,
    "ask": 2,
    "judge": 1,
}
RETRIES = 2  # unless configured
MAX_WAIT_S = 60.0
MAX_BUSY_WAIT_S = 8.0  # a busy server may accept the same request seconds later
REFUSALS_IN_A_ROW = 15
Role = Literal["fast", "reasoner", "writer", "judge"]
Priority = Literal["interactive", "batch"]
Record = dict[str, Any]
Sink = Callable[[Record], None]


class LLMFailure(Exception):
    """No usable answer after every retry."""


@cache
def prompt(name: str) -> tuple[str, str]:
    """Text of the current prompt version, and an id such as `decision.v1@3f2a…`."""
    version = f"{name}.v{PROMPT_VERSIONS[name]}"
    text = (PROMPTS / f"{version}.md").read_text()
    return text, f"{version}@{hashlib.sha256(text.encode()).hexdigest()[:12]}"


def canonical(data: Any) -> str:
    """JSON that is byte-identical for equal data, so prefixes can be cached."""
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def build_messages(
    node: str, case_bundle: dict[str, Any], node_input: dict[str, Any]
) -> list[ChatCompletionMessageParam]:
    """Shared prefix, then case prefix, then the node's own part (contract §3)."""
    return [
        {"role": "system", "content": prompt("shared")[0]},
        {
            "role": "user",
            "content": f"# Case facts\n\n{canonical(case_bundle)}\n\n"
            f"{prompt(node)[0]}\n# Input\n\n{canonical(node_input)}",
        },
    ]


@dataclass(frozen=True)
class CallContext:
    case_id: str
    priority: Priority = "batch"
    run_mode: Literal["eval", "live"] = "live"


class Slots(Protocol):
    """Hands out sending times. The provider counts requests per key, not per process,
    so the real one is in Postgres, shared by the API, the worker and evaluations."""

    def reserve(self, gap_s: float) -> float:
        """Take the next free slot, and return how many seconds away it is."""
        ...

    def hold(self, seconds: float) -> None:
        """Hand out no slot for this long."""
        ...


class LocalSlots:
    """For one process: tests, or a server without a shared limit."""

    def __init__(self) -> None:
        self.next_slot = 0.0

    def reserve(self, gap_s: float) -> float:
        now = time.monotonic()
        slot = max(now, self.next_slot)
        self.next_slot = slot + gap_s
        return slot - now

    def hold(self, seconds: float) -> None:
        self.next_slot = max(self.next_slot, time.monotonic() + seconds)


class Pace:
    """Spaces out requests, retries included, to stay under the provider's limit.

    A busy provider refuses some requests at random, so one refusal only delays that
    request. Many in a row mean a real limit: then everything waits, because sending on
    would keep it tripped.
    """

    def __init__(self, per_minute: float | None, slots: Slots | None = None) -> None:
        self.gap = 60 / per_minute if per_minute else 0.0
        self.slots = slots or LocalSlots()
        self.in_a_row = 0

    def accepted(self) -> None:
        self.in_a_row = 0

    async def refused(self) -> None:
        self.in_a_row += 1
        if self.in_a_row >= REFUSALS_IN_A_ROW:
            self.in_a_row = 0
            await self.hold(MAX_WAIT_S)

    async def wait(self) -> None:
        delay = await asyncio.to_thread(self.slots.reserve, self.gap)
        if delay > 0:
            await asyncio.sleep(delay)

    async def hold(self, seconds: float) -> None:
        await asyncio.to_thread(self.slots.hold, seconds)


class LLM:
    def __init__(
        self,
        config: dict[str, Any],
        on_record: Sink,
        transport: httpx.AsyncBaseTransport | None = None,
        slots: Slots | None = None,
    ) -> None:
        self.config = config
        self.on_record = on_record
        self.pace = Pace(config.get("requests_per_minute"), slots)
        http = httpx.AsyncClient(transport=transport, timeout=config["timeout_s"])
        self.clients = {
            role: AsyncOpenAI(
                base_url=c["base_url"],
                timeout=c.get("timeout_s", config["timeout_s"]),
                api_key=c.get("api_key", "unused"),
                max_retries=0,  # `_with_retries` does it, at our own pace
                http_client=http,
            )
            for role, c in config["roles"].items()
        }

    async def call[T: BaseModel](
        self,
        ctx: CallContext,
        node: str,
        role: Role,
        messages: Sequence[ChatCompletionMessageParam],
        schema: type[T],
        max_tokens: int,
        validate: Callable[[T], list[str]] = lambda _: [],
        temperature: float = 0.0,
    ) -> tuple[T, list[str]]:
        """An answer that fits `schema`, and any problems `validate` still finds.

        A bad answer gets one repair attempt, with the problems spelled out. Raises
        LLMFailure if the server stays unreachable or no answer fits the schema.
        """
        conversation = list(messages)
        best: tuple[T, list[str]] | None = None
        for attempt in (1, 2):
            text = await self._send(
                ctx, node, role, conversation, schema, max_tokens, temperature, attempt
            )
            try:
                answer = schema.model_validate_json(text)
            except ValidationError as error:
                problems = [
                    f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['msg']}"
                    for e in error.errors()[:8]
                ]
            else:
                problems = validate(answer)
                if not problems:
                    return answer, []
                if best is None or len(problems) < len(best[1]):
                    best = answer, problems
            conversation += [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": "That answer has problems:\n- "
                    + "\n- ".join(problems)
                    + "\nSend the complete corrected JSON object.",
                },
            ]
        if best is None:
            raise LLMFailure(f"{node}: no valid answer: {'; '.join(problems)}")
        return best

    async def _with_retries[R](
        self, models: Sequence[str], send: Callable[[str], Awaitable[R]]
    ) -> R:
        """Retry what may pass: limits, server errors, timeouts.

        With backup models, attempts go round them, without waiting in between.
        When all have refused, waits 2, 4, 8 ... s before the next round.
        """
        retries = self.config.get("max_retries", RETRIES)
        for attempt in range(retries + 1):
            await self.pace.wait()
            try:
                answer = await send(models[attempt % len(models)])
                self.pace.accepted()
                return answer
            except (APIConnectionError, APIStatusError) as error:
                status = getattr(error, "status_code", None)
                passing = status is None or status in (408, 409, 429) or status >= 500
                # A model that is gone (404, 410) is no reason to fail with a backup.
                passing = passing or (len(models) > 1 and status in (404, 410))
                if not passing or attempt == retries:
                    raise
                if status == 429:
                    await self.pace.refused()
                rounds, left = divmod(attempt + 1, len(models))
                if left:
                    continue
                wait = self.config.get("backoff_s", 2.0) * 2 ** (rounds - 1)
                wait = min(wait, MAX_BUSY_WAIT_S if status == 429 else MAX_WAIT_S)
                await asyncio.sleep(wait * random.uniform(0.75, 1.25))
        raise AssertionError("unreachable: the last attempt returns or raises")

    async def _send(
        self,
        ctx: CallContext,
        node: str,
        role: Role,
        messages: list[ChatCompletionMessageParam],
        schema: type[BaseModel],
        max_tokens: int,
        temperature: float,
        attempt: int,
    ) -> str:
        settings = self.config["roles"][role]
        models = [settings["model"]]
        # Evaluations measure one model, so only live cases may switch.
        if ctx.run_mode == "live":
            models += settings.get("backups", [])
        body = dict(self.config.get("extra_body") or {})
        trace = hashlib.sha256(ctx.case_id.encode()).hexdigest()[:32]
        record: Record = {
            "case_id": ctx.case_id,
            "node": node,
            "role": role,
            "model": models[0],
            "run_mode": ctx.run_mode,
            "priority": ctx.priority,
            "attempt": attempt,
            "prompts": [prompt("shared")[1], prompt(node)[1]],
            "params": {
                "max_tokens": max_tokens,
                "temperature": temperature,
                "seed": self.config["seed"],
                "extra_body": body,
                "schema": schema.__name__,
            },
            "messages": list(messages),
            "started_at": time.time(),
        }
        started = time.perf_counter()

        async def send(model: str) -> ChatCompletion:
            nonlocal started
            record["model"] = model
            started = time.perf_counter()  # latency leaves out the waiting
            return await self.clients[role].chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                seed=self.config["seed"],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema.__name__,
                        "strict": True,
                        "schema": schema.model_json_schema(),
                    },
                },
                extra_body=body,
                extra_headers={
                    "X-Priority": ctx.priority,
                    "X-Agent-Node": node,
                    "X-Case-Id": ctx.case_id,
                    "X-Run-Mode": ctx.run_mode,
                    "traceparent": f"00-{trace}-{secrets.token_hex(8)}-01",
                },
            )

        try:
            response = await self._with_retries(models, send)
        except APIError as error:
            record |= {"error": f"{type(error).__name__}: {error}", "output": None}
            record["latency_s"] = round(time.perf_counter() - started, 3)
            self.on_record(record)
            raise LLMFailure(f"{node}: {type(error).__name__}") from error
        text = response.choices[0].message.content or ""
        usage = response.usage
        cached = usage.prompt_tokens_details if usage else None
        record |= {
            "output": text,
            "finish_reason": response.choices[0].finish_reason,
            "latency_s": round(time.perf_counter() - started, 3),
            "prompt_tokens": usage.prompt_tokens if usage else None,
            "completion_tokens": usage.completion_tokens if usage else None,
            "cached_tokens": cached.cached_tokens if cached else None,
        }
        self.on_record(record)
        return text
