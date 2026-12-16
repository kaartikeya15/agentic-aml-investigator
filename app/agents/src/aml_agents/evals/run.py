"""`make eval`: run a split through the agents, over as many sittings as it takes.

Each finished alert is one line in `results/eval/<name>.jsonl`, written at once, so a
run can be stopped at any time and continues where it left off. When the model provider
refuses requests, the run waits and tries again every few minutes. An alert whose calls
were refused is run again later: a provider's limits are not the system's mistakes.

A run belongs to one setup (model, prompts, risk score, code). Continuing it with
another is refused, because the result would describe neither.
"""

import argparse
import asyncio
import hashlib
import json
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import psycopg

from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT, load_yaml
from aml_agents.dev_run import run_one, truth_and_calls
from aml_agents.evals.metrics import Outcome, precision, recall, workload_reduction
from aml_agents.llm import PROMPT_VERSIONS
from aml_agents.risk import RiskModel
from aml_agents.runner import CONFIG, Runner, models_config, open_runner

RESULTS = REPO_ROOT / "results" / "eval"
SOURCE = Path(__file__).parents[1]
# How the provider's refusals appear in `node_errors`, against a model's bad answers.
REFUSED = ("RateLimitError", "InternalServerError", "APIConnectionError", "APITimeout")
RETRY_EVERY_S = 300.0
Json = dict[str, Any]
log = logging.getLogger("aml_agents.eval")


def setup_of(model: str, risk_version: str) -> Json:
    """What a result depends on. The code hash covers tools, prompts and the graph."""
    files = sorted([*SOURCE.rglob("*.py"), *SOURCE.rglob("*.md"), *CONFIG.glob("*")])
    skipped = {"api", "evals", "data"}
    digest = hashlib.sha256()
    for f in files:
        if not skipped & set(f.relative_to(SOURCE.parents[1]).parts):
            digest.update(f.name.encode() + f.read_bytes())
    return {
        "model": model,
        "risk_model": risk_version,
        "prompts": PROMPT_VERSIONS,
        "code": digest.hexdigest()[:12],
    }


class Progress:
    """The results file: a first line with the setup, then one line per alert."""

    def __init__(self, path: Path, setup: Json) -> None:
        self.path = path
        self.done: dict[str, Json] = {}
        if path.exists():
            lines = path.read_text().splitlines()
            saved = json.loads(lines[0])["setup"]
            if saved != setup:
                changed = [k for k in setup if saved.get(k) != setup[k]]
                raise SystemExit(
                    f"{path.name} was started with another setup ({', '.join(changed)} "
                    "changed). Give this run a new NAME, or go back to that setup."
                )
            for line in lines[1:]:
                try:
                    result = json.loads(line)
                except json.JSONDecodeError:  # cut off while being written
                    # Without it the next result would land on the same line.
                    path.write_text("\n".join(lines[: lines.index(line)]) + "\n")
                    break
                self.done[result["alert_id"]] = result
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._append({"setup": setup})

    def _append(self, line: Json) -> None:
        with self.path.open("a") as f:
            f.write(json.dumps(line) + "\n")

    def add(self, result: Json) -> None:
        self._append(result)
        self.done[result["alert_id"]] = result


def refused(result: Json) -> bool:
    """Whether the provider, not the system, kept a step from finishing."""
    return any(r in why for why in result["node_errors"].values() for r in REFUSED)


async def run_all(
    alert_ids: Sequence[str],
    progress: Progress,
    run: Callable[[str], Awaitable[Json]],
    available: Callable[[], Awaitable[bool]],
    concurrency: int,
    retry_every_s: float = RETRY_EVERY_S,
) -> None:
    """Run what isn't done yet. Waits out a provider that refuses requests."""
    todo = [a for a in alert_ids if a not in progress.done]
    open_for_work = asyncio.Event()
    open_for_work.set()

    async def wait_until_back() -> None:
        if not open_for_work.is_set():  # another worker is already checking
            await open_for_work.wait()
            return
        open_for_work.clear()
        while not await available():
            await asyncio.sleep(retry_every_s)
        log.info("the provider answers")
        open_for_work.set()

    async def worker() -> None:
        while todo:
            alert_id = todo.pop(0)
            await open_for_work.wait()
            result = await run(alert_id)
            if refused(result):
                todo.append(alert_id)
                await wait_until_back()
                continue
            progress.add(result)
            n, total = len(progress.done), len(alert_ids)
            log.info("%d/%d %s %s", n, total, alert_id, result["action"])

    if todo:
        await wait_until_back()  # returns at once if the provider answers
    await asyncio.gather(*(worker() for _ in range(concurrency)))


def report(cases: list[Json], calls: list[Json], cutoff: float) -> Json:
    """The system and its two parts, measured on the same alerts."""

    def measure(flagged: Callable[[Json], bool]) -> Json:
        outcomes = [
            Outcome(c["alert_id"], c["true_positive"], c["weight"], flagged(c))
            for c in cases
        ]
        real = [o for o in outcomes if o.true_positive]
        return {
            "caught": f"{sum(o.flagged for o in real)} of {len(real)}",
            "recall": asdict(recall(outcomes)),
            "workload_reduction": asdict(workload_reduction(outcomes)),
            "precision": asdict(precision(outcomes)),
        }

    first = [c for c in calls if c["attempt"] == 1]
    repaired = sum(c["attempt"] == 2 for c in calls)
    drafts = [c for c in cases if c["action"] == "escalate"]
    passed = sum(bool(c["sar_ok"]) for c in drafts)
    return {
        "alerts": len(cases),
        "cutoff": cutoff,
        # Closed without a person only if the AI and the risk score agree.
        "ai_and_score": measure(
            lambda c: c["action"] != "close" or c["risk_score"] >= cutoff
        ),
        "ai_alone": measure(lambda c: c["action"] != "close"),
        "score_alone": measure(lambda c: c["risk_score"] >= cutoff),
        "no_recommendation": sum(c["action"] is None for c in cases),
        "reports_that_passed_the_citation_check": f"{passed} of {len(drafts)}",
        "answers_accepted_first_time": round(1 - repaired / max(len(first), 1), 3),
        "sanctions_wrong": sum(c["sanctions_said"] != c["sanctions"] for c in cases),
        "news_wrong": sum(c["news_said"] != c["news"] for c in cases),
        "flags": dict(Counter(f for c in cases for f in c["flags"])),
        "calls_per_alert": round(len(calls) / max(len(cases), 1), 1),
        "input_tokens_per_alert": round(
            sum(c.get("prompt_tokens") or 0 for c in calls) / max(len(cases), 1)
        ),
    }


def show(summary: Json) -> None:
    print(f"\n{summary['alerts']} alerts, cutoff {summary['cutoff']}")
    for name in ("ai_and_score", "ai_alone", "score_alone"):
        m = summary[name]
        parts = [
            f"{k} {m[k]['value']:.3f} ({m[k]['low']:.3f}-{m[k]['high']:.3f})"
            for k in ("recall", "workload_reduction", "precision")
        ]
        print(f"  {name:13} caught {m['caught']:10}", "  ".join(parts))
    for k, v in summary.items():
        if not isinstance(v, dict) and k not in ("alerts", "cutoff"):
            print(f"  {k.replace('_', ' ')}: {v}")


async def provider_answers(runner: Runner) -> bool:
    client, model = runner.nodes.llm.clients["reasoner"], models_config()["roles"]
    try:
        await client.chat.completions.create(
            model=model["reasoner"]["model"],
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=1,
        )
    except Exception as error:
        log.info("still refused: %s", type(error).__name__)
        return False
    return True


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="label for this run; the same name continues it")
    parser.add_argument("--split", choices=("eval", "dev"), default="eval")
    parser.add_argument("--alerts", type=Path, help="a JSON list of alerts instead")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--report", action="store_true", help="only report so far")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    log.setLevel(logging.INFO)

    manifest = json.loads((REPO_ROOT / "data/manifests/splits.json").read_text())
    ids: list[str] = manifest[args.split]
    if args.alerts:
        ids = json.loads(args.alerts.read_text())
        if set(ids) & set(manifest["eval"]):
            raise SystemExit("Those include eval alerts: use --split eval for them")
    version = load_yaml(CONFIG / "graph.yaml")["risk_model"]
    setup = setup_of(models_config()["roles"]["reasoner"]["model"], version)
    progress = Progress(RESULTS / f"{args.name}.jsonl", setup)
    log.info("%d of %d alerts already done", len(progress.done), len(ids))
    if not args.report:
        async with open_runner() as runner:
            await run_all(
                ids,
                progress,
                lambda alert_id: run_one(runner, alert_id),
                lambda: provider_answers(runner),
                args.concurrency,
            )
    cases = [progress.done[a] for a in ids if a in progress.done]
    if not cases:
        return
    truth, calls = truth_and_calls(cases)
    with psycopg.connect(db.admin_dsn()) as conn:
        rows = conn.execute(
            "SELECT alert_id, weight FROM truth.alert_labels WHERE alert_id = ANY(%s)",
            ([c["alert_id"] for c in cases],),
        ).fetchall()
    weights = {alert_id: float(weight) for alert_id, weight in rows}
    for c in cases:
        t = truth[c["alert_id"]]
        c |= {"true_positive": t["true_positive"], "true_typology": t["true_typology"]}
        c |= {"sanctions": t["sanctions_genuine"], "news": t["media_true_hit"]}
        c["weight"] = weights[c["alert_id"]]
    risk = RiskModel.load(REPO_ROOT / f"data/config/risk.{version}.json")
    summary = report(cases, calls, risk.cutoffs["0.95"])
    out = RESULTS / f"{args.name}.summary.json"
    out.write_text(json.dumps({"setup": setup, **summary}, indent=1) + "\n")
    show(summary)


if __name__ == "__main__":
    asyncio.run(main())
