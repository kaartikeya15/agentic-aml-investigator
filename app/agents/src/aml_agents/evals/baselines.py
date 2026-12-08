"""`make baselines`: what simple, LLM-free systems achieve on `eval` (spec 13).

Every cutoff is chosen on `pool` for 0.95 recall, then applied to `eval` unchanged. News
features use the true flags, as if screening were perfect, so these are a bit generous.
"""

import json
from typing import Any

import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold, cross_val_predict

from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT
from aml_agents.evals.metrics import (
    Outcome,
    precision,
    recall,
    threshold_for_recall,
    workload_reduction,
)
from aml_agents.risk import RiskModel, risk_features
from aml_agents.tools import network, txn
from aml_agents.tools.base import EvidenceLog, connect, get_alert

TARGET_RECALL = 0.95
ALERTS = """
SELECT l.alert_id, a.account_id, l.split, l.true_positive, l.weight,
  s.sanctions_genuine, s.media_true_hit,
  (SELECT string_agg(DISTINCT b.rule, '+' ORDER BY b.rule) FROM alerts b
   WHERE b.account_id = a.account_id) AS rules_fired
FROM truth.alert_labels l JOIN alerts a USING (alert_id)
JOIN truth.customer_signals s USING (account_id)
WHERE l.split IN ('pool', 'eval') ORDER BY l.alert_id
"""
Array = NDArray[np.float64]
Json = dict[str, Any]


def load() -> list[Json]:
    """Every pool and eval alert with its risk features."""
    with connect(db.admin_dsn()) as admin:
        rows = admin.execute(ALERTS).fetchall()
    with connect(
        db.admin_dsn(), user=db.AGENT_ROLE, password=db.agent_password()
    ) as conn:
        for r in rows:
            alert, log = get_alert(conn, r["alert_id"]), EvidenceLog()
            txn.case_facts(conn, alert, log)
            txn.run_all(conn, alert, log)
            network.run_all(conn, alert, log)
            r["features"] = risk_features(
                log.items, alert.rule, r["sanctions_genuine"], r["media_true_hit"]
            )
    return rows


def rule_scores(pool: list[Json], rows: list[Json]) -> Array:
    """How often the account's combination of rules was right in `pool`."""
    overall = float(np.mean([r["true_positive"] for r in pool]))
    seen: dict[str, list[bool]] = {}
    for r in pool:
        seen.setdefault(r["rules_fired"], []).append(r["true_positive"])
    # Rare combinations are pulled towards the overall rate.
    rates = {k: (sum(v) + 20 * overall) / (len(v) + 20) for k, v in seen.items()}
    return np.array([rates.get(r["rules_fired"], overall) for r in rows])


def report(name: str, rows: list[Json], flagged: NDArray[np.bool_]) -> Json:
    outcomes = [
        Outcome(r["alert_id"], r["true_positive"], r["weight"], bool(f))
        for r, f in zip(rows, flagged, strict=True)
    ]
    measured = {
        "recall": recall(outcomes),
        "workload_reduction": workload_reduction(outcomes),
        "precision": precision(outcomes),
    }
    print(f"{name:24}", "  ".join(f"{k} {v}" for k, v in measured.items()))
    return {"name": name, **{k: vars(v) for k, v in measured.items()}}


def main() -> None:
    rows = load()
    pool = [r for r in rows if r["split"] == "pool"]
    held = [r for r in rows if r["split"] == "eval"]
    y = np.array([r["true_positive"] for r in pool], dtype=np.float64)
    names = list(rows[0]["features"])

    def matrix(part: list[Json]) -> Array:
        return np.array([[r["features"][n] for n in names] for r in part])

    boosted = HistGradientBoostingClassifier(
        random_state=0, max_iter=150, learning_rate=0.05
    )
    groups = np.array([r["account_id"] for r in pool])
    # Out-of-fold scores, so the cutoff isn't set on alerts the model has memorized.
    boosted_pool = cross_val_predict(
        boosted,
        matrix(pool),
        y,
        groups=groups,
        cv=GroupKFold(5),
        method="predict_proba",
    )[:, 1]
    boosted.fit(matrix(pool), y)
    risk = RiskModel.load(REPO_ROOT / "data/config/risk.v1.json")
    scores: dict[str, tuple[Array, Array]] = {
        "rule score": (rule_scores(pool, pool), rule_scores(pool, held)),
        "risk score": (
            np.array([risk.score(r["features"]) for r in pool]),
            np.array([risk.score(r["features"]) for r in held]),
        ),
        "boosted trees": (boosted_pool, boosted.predict_proba(matrix(held))[:, 1]),
    }
    results = [report("always escalate", held, np.ones(len(held), dtype=np.bool_))]
    for name, (on_pool, on_eval) in scores.items():
        cutoff = threshold_for_recall(on_pool, y, TARGET_RECALL)
        results.append({**report(name, held, on_eval >= cutoff), "cutoff": cutoff})
    out = REPO_ROOT / "results" / "eval" / "baselines.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
