"""`make judge`: a second model checks the reports of an evaluation run (spec 13).

The citation check proves that every number is real. It can't tell whether a sentence
says the right thing about it, such as who paid whom. Here a model that didn't write the
report checks each AI-written sentence against the evidence, and marks the whole. Like
`make eval`, it saves every result at once and continues where it stopped.
"""

import argparse
import asyncio
import json
import logging
from collections.abc import Sequence
from statistics import mean
from typing import Any

from pydantic import Field

from aml_agents.evals.metrics import wilson
from aml_agents.evals.run import RESULTS, Progress, provider_answers, run_all
from aml_agents.graph.nodes import citable, confirmed_only, evidence_of
from aml_agents.llm import CallContext, LLMFailure, canonical, prompt
from aml_agents.runner import Runner, models_config, open_runner
from aml_agents.schemas import Strict

MARKS = ("clarity", "neutrality", "usefulness")
MAX_TOKENS = 6000  # the judge may think before it answers
Json = dict[str, Any]


class Judged(Strict):
    index: int = Field(ge=0)
    supported: bool
    problem: str | None


class Verdict(Strict):
    sentences: list[Judged]
    clarity: int = Field(ge=1, le=5)
    neutrality: int = Field(ge=1, le=5)
    usefulness: int = Field(ge=1, le=5)


def written_by_model(report: Sequence[Json]) -> list[str]:
    return [s["text"] for s in report if s["written_by"] == "model"]


async def judge_case(runner: Runner, case: Json) -> Json:
    """The verdict on one case, or why there is none."""
    state = await runner.state(case["case_id"])
    sentences = written_by_model(state.get("report") or [])
    base = {"alert_id": case["alert_id"], "case_id": case["case_id"]}
    base |= {"action": case["action"], "node_errors": {}}
    if not sentences:
        return {**base, "verdict": None, "texts": []}
    evidence = [e for e in confirmed_only(evidence_of(state)) if e.source != "identity"]

    def complete(v: Verdict) -> list[str]:
        if sorted(s.index for s in v.sentences) != list(range(len(sentences))):
            return [f"sentences needs one entry per index, 0 to {len(sentences) - 1}"]
        return []

    user = {
        "evidence": citable(evidence),
        "recommended_action": case["action"],
        "sentences": [{"index": i, "text": t} for i, t in enumerate(sentences)],
    }
    try:
        verdict, problems = await runner.nodes.llm.call(
            CallContext(case["case_id"], "batch", "eval"),
            "judge",
            "judge",
            [
                {"role": "system", "content": prompt("judge")[0]},
                {"role": "user", "content": canonical(user)},
            ],
            Verdict,
            MAX_TOKENS,
            complete,
        )
    except LLMFailure as error:
        return {**base, "node_errors": {"judge": str(error)}, "verdict": None}
    if problems:
        return {**base, "verdict": None, "texts": sentences}
    return {**base, "verdict": verdict.model_dump(), "texts": sentences}


def summarize(judged: Sequence[Json]) -> Json:
    done = [j for j in judged if j["verdict"]]
    marks = [s for j in done for s in j["verdict"]["sentences"]]
    if not done:
        return {"reports": 0, "without_a_verdict": len(judged)}
    supported = wilson(sum(s["supported"] for s in marks), len(marks))
    clean = sum(all(s["supported"] for s in j["verdict"]["sentences"]) for j in done)
    return {
        "reports": len(done),
        "without_a_verdict": len(judged) - len(done),
        "sentences": len(marks),
        "sentences_supported": str(supported),
        "reports_without_a_wrong_sentence": str(wilson(clean, len(done))),
        **{m: round(mean(j["verdict"][m] for j in done), 2) for m in MARKS},
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="the evaluation run whose reports to judge")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    logging.getLogger("aml_agents.eval").setLevel(logging.INFO)

    lines = (RESULTS / f"{args.name}.jsonl").read_text().splitlines()[1:]
    cases = {c["alert_id"]: c for c in map(json.loads, lines)}
    ids = list(cases)[: args.limit]
    setup = {
        "judge": models_config()["roles"]["judge"]["model"],
        "prompt": prompt("judge")[1],
    }
    progress = Progress(RESULTS / f"{args.name}.judged.jsonl", setup)
    async with open_runner() as runner:
        await run_all(
            ids,
            progress,
            lambda alert_id: judge_case(runner, cases[alert_id]),
            lambda: provider_answers(runner, "judge"),
            args.concurrency,
        )
    judged = [progress.done[a] for a in ids]
    groups = {"all": judged}
    for action in ("escalate", "close"):
        groups[action] = [j for j in judged if j["action"] == action]
    summary = {g: summarize(js) for g, js in groups.items() if js}
    out = RESULTS / f"{args.name}.judged.summary.json"
    out.write_text(json.dumps({"setup": setup, **summary}, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
