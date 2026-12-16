"""`make grade`: a page for grading reports by hand, and how far the judge agrees.

`grade NAME` writes one HTML file with 30 reports and their evidence. It works offline,
keeps the marks in the browser and saves them as a JSON file. `grade NAME --grades FILE`
compares those marks with the judge's. The judge's own marks are never on the page, so
they can't influence the person grading.
"""

import argparse
import asyncio
import hashlib
import html
import json
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import spearmanr  # type: ignore[import-untyped]

from aml_agents.citations import format_value
from aml_agents.evals.judge import MARKS, written_by_model
from aml_agents.evals.run import RESULTS
from aml_agents.graph.nodes import confirmed_only, evidence_of
from aml_agents.runner import open_runner
from aml_agents.schemas import Evidence

TEMPLATE = Path(__file__).with_name("grade.html")
ESCALATED, CLOSED = 20, 10
Json = dict[str, Any]


def sample(cases: list[Json]) -> list[Json]:
    """A fixed pick, so everyone who grades a run gets the same reports."""

    def order(c: Json) -> str:
        return hashlib.sha256(f"grade{c['alert_id']}".encode()).hexdigest()

    ranked = sorted(cases, key=order)
    escalated = [c for c in ranked if c["action"] == "escalate"][:ESCALATED]
    closed = [c for c in ranked if c["action"] == "close"][:CLOSED]
    return sorted([*escalated, *closed], key=order)


def as_html(name: str, value: Any) -> str:
    if isinstance(value, dict):
        rows = "".join(
            f"<tr><td>{html.escape(k.replace('_', ' '))}</td>"
            f"<td>{as_html(k, v)}</td></tr>"
            for k, v in value.items()
            if v is not None
        )
        return f"<table>{rows}</table>"
    if isinstance(value, list):
        return "".join(as_html(name, v) for v in value) or "none"
    return html.escape(format_value(name, value))


def agreement(mine: dict[str, Json], judge: dict[str, Json]) -> Json:
    """How the judge's marks compare with a person's on the same reports."""
    pairs = [(m["sentences"], judge[a]["sentences"]) for a, m in mine.items()]
    person = np.array([ok for m, _ in pairs for ok in m], dtype=bool)
    model = np.array(
        [s["supported"] for _, j in pairs for s in sorted(j, key=lambda s: s["index"])],
        dtype=bool,
    )
    wrong = ~person
    result: Json = {
        "reports": len(mine),
        "sentences": len(person),
        "same_verdict": round(float(np.mean(person == model)), 3),
        "wrong_sentences_i_found": int(wrong.sum()),
        "of_those_the_judge_found": int((wrong & ~model).sum()),
        "judge_called_wrong_but_i_did_not": int((person & ~model).sum()),
    }
    ids = list(mine)
    mine_mean = [sum(mine[a][m] for m in MARKS) for a in ids]
    judge_mean = [sum(judge[a][m] for m in MARKS) for a in ids]
    if len(set(mine_mean)) > 1 and len(set(judge_mean)) > 1:
        rho = spearmanr(mine_mean, judge_mean).statistic
        result["spearman_of_marks"] = round(float(rho), 3)
    return result


async def write_page(name: str) -> Path:
    lines = (RESULTS / f"{name}.jsonl").read_text().splitlines()[1:]
    reports = []
    async with open_runner() as runner:
        for case in sample([c for c in map(json.loads, lines) if c["report_text"]]):
            state = await runner.state(case["case_id"])
            sentences = written_by_model(state.get("report") or [])
            if not sentences:
                continue
            evidence: list[Evidence] = confirmed_only(evidence_of(state))
            reports.append(
                {
                    "alert_id": case["alert_id"],
                    "action": case["action"],
                    "sentences": sentences,
                    "evidence": [
                        {
                            "title": f"{e.evidence_id} {e.tool.replace('_', ' ')}",
                            "html": as_html(e.tool, e.value),
                        }
                        for e in evidence
                        if e.source != "identity"
                    ],
                }
            )
    data = json.dumps({"name": name, "reports": reports}).replace("</", "<\\/")
    out = RESULTS / f"{name}.grading.html"
    out.write_text(TEMPLATE.read_text().replace("__DATA__", data))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="the evaluation run whose reports to grade")
    parser.add_argument("--grades", type=Path, help="the JSON file the page saved")
    args = parser.parse_args()
    if args.grades is None:
        print(f"open {asyncio.run(write_page(args.name))}")
        return
    mine = json.loads(args.grades.read_text())["grades"]
    lines = (RESULTS / f"{args.name}.judged.jsonl").read_text().splitlines()[1:]
    judge = {j["alert_id"]: j["verdict"] for j in map(json.loads, lines)}
    both = {a: m for a, m in mine.items() if judge.get(a)}
    print(json.dumps(agreement(both, judge), indent=1))


if __name__ == "__main__":
    main()
