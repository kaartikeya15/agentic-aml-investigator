"""`make dev`: run the `dev` alerts through the graph and compare with the labels.

For iterating on prompts and comparing models. The real harness is spec 13.
"""

import argparse
import asyncio
import json
import time
from collections import Counter, defaultdict
from statistics import mean, median
from typing import Any

import psycopg

from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT
from aml_agents.runner import Runner, open_runner

TRUTH = """
SELECT l.alert_id, l.true_positive, l.true_typology, s.sanctions_genuine,
  s.media_true_hit
FROM truth.alert_labels l JOIN alerts a USING (alert_id)
JOIN truth.customer_signals s USING (account_id) WHERE l.alert_id = ANY(%s)
"""
Json = dict[str, Any]


def truth_and_calls(results: list[Json]) -> tuple[dict[str, Json], list[Json]]:
    with psycopg.connect(db.admin_dsn()) as conn:
        rows = conn.execute(TRUTH, ([r["alert_id"] for r in results],)).fetchall()
        calls = conn.execute(
            "SELECT detail - 'messages' FROM app.audit_log "
            "WHERE event = 'llm_call' AND case_id = ANY(%s) ORDER BY id",
            ([r["case_id"] for r in results],),
        ).fetchall()
    names = ("true_positive", "true_typology", "sanctions_genuine", "media_true_hit")
    truth = {r[0]: dict(zip(names, r[1:], strict=True)) for r in rows}
    return truth, [c for (c,) in calls]


def summarize(results: list[Json], calls: list[Json], wall_s: float) -> Json:
    done = [r for r in results if r["action"]]
    count = Counter((r["true_positive"], r["action"]) for r in done)
    caught, missed = count[True, "escalate"], count[True, "close"]
    alarms, closed = count[False, "escalate"], count[False, "close"]
    by_node: dict[str, list[Json]] = defaultdict(list)
    for c in calls:
        by_node[c["node"]].append(c)
    nodes = {
        node: {
            "calls": len(cs),
            "repairs": sum(c["attempt"] == 2 for c in cs),
            "cut_off": sum(c.get("finish_reason") == "length" for c in cs),
            "median_s": round(median(c["latency_s"] for c in cs), 1),
            "prompt_tokens": round(mean(c.get("prompt_tokens") or 0 for c in cs)),
            "cached_tokens": round(mean(c.get("cached_tokens") or 0 for c in cs)),
            "output_tokens": round(mean(c.get("completion_tokens") or 0 for c in cs)),
        }
        for node, cs in sorted(by_node.items())
    }
    return {
        "cases": len(results),
        "no_recommendation": len(results) - len(done),
        "recall": round(caught / max(caught + missed, 1), 3),
        "closed_share_of_false_positives": round(closed / max(closed + alarms, 1), 3),
        "confusion": {
            "caught": caught,
            "missed": missed,
            "false_alarms": alarms,
            "closed_correctly": closed,
        },
        "sanctions_wrong": sum(r["sanctions_said"] != r["sanctions"] for r in results),
        "news_wrong": sum(r["news_said"] != r["news"] for r in results),
        "cases_with_node_errors": sum(bool(r["node_errors"]) for r in results),
        "flags": dict(Counter(f for r in results for f in r["flags"])),
        "sar_passed_citations": sum(bool(r["sar_ok"]) for r in results),
        "seconds_per_case": round(wall_s / len(results), 1),
        "nodes": nodes,
    }


async def run_one(runner: Runner, alert_id: str) -> Json:
    case_id = await runner.start(alert_id, run_mode="eval")
    s = await runner.state(case_id)
    decision = s.get("decision") or {}
    screened: Json = next(
        (e["value"] for e in s["evidence"] if e["tool"] == "screening_outcome"), {}
    )
    return {
        "alert_id": alert_id,
        "case_id": case_id,
        "action": decision.get("action"),
        "model_action": decision.get("model_action"),
        "decided_by": decision.get("decided_by"),
        "typology": decision.get("typology"),
        "rationale": decision.get("rendered"),
        "report_text": s.get("report_text"),
        "sar_ok": decision.get("action") == "escalate" and s.get("report_text"),
        "risk_score": s.get("risk_score"),
        "auto_closed": bool(s.get("auto_closed")),
        "sanctions_said": screened.get("sanctions_same_person", False),
        "news_said": screened.get("adverse_news_about_customer", False),
        "flags": s.get("flags", []),
        "node_errors": s.get("node_errors", {}),
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="label for this run, such as the model's name")
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--only", nargs="*", help="run just these alerts, in dev or not"
    )
    parser.add_argument("--concurrency", type=int, default=1)
    args = parser.parse_args()

    manifest = json.loads((REPO_ROOT / "data/manifests/splits.json").read_text())
    ids: list[str] = args.only or manifest["dev"]
    if set(ids) & set(manifest["eval"]):
        raise SystemExit(
            "Those include eval alerts, which are not for trying things out"
        )
    ids = ids[: args.limit]
    gate = asyncio.Semaphore(args.concurrency)
    started = time.perf_counter()
    async with open_runner() as runner:

        async def limited(alert_id: str) -> Json:
            async with gate:
                result = await run_one(runner, alert_id)
                print(alert_id, result["action"], result["flags"], flush=True)
                return result

        results = await asyncio.gather(*map(limited, ids))
    wall_s = time.perf_counter() - started
    truth, calls = truth_and_calls(results)
    for r in results:
        t = truth[r["alert_id"]]
        r |= {"true_positive": t["true_positive"], "true_typology": t["true_typology"]}
        r |= {"sanctions": t["sanctions_genuine"], "news": t["media_true_hit"]}
    summary = summarize(results, calls, wall_s)
    out = REPO_ROOT / "results" / "dev" / f"{args.name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "cases": results}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
