"""Fit the risk score on the `pool` split (`make risk`). Never uses dev or eval labels.

Same-entity judgments come from the LLM at run time. Here the true signal flags stand in
for them, so the fit assumes `screening` judges perfectly.
"""

import argparse
import json
from typing import Any

import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold, cross_val_predict

from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT
from aml_agents.evals.metrics import threshold_for_recall
from aml_agents.risk import RiskModel, risk_features
from aml_agents.tools import network, txn
from aml_agents.tools.base import EvidenceLog, connect, get_alert

POOL = """
SELECT l.alert_id, a.account_id, l.true_positive, s.sanctions_genuine, s.media_true_hit
FROM truth.alert_labels l JOIN alerts a USING (alert_id)
JOIN truth.customer_signals s USING (account_id)
WHERE l.split = 'pool' ORDER BY l.alert_id
"""
Array = NDArray[np.float64]


def closable(y: Array, scores: Array, recall: float) -> float:
    """Share of alerts below the highest threshold that keeps `recall`."""
    positives = np.sort(scores[y == 1])
    threshold = positives[int(np.floor((1 - recall) * len(positives)))]
    return float(np.mean(scores < threshold))


def new_model() -> HistGradientBoostingClassifier:
    """Small on purpose: larger models scored no better in cross-validation."""
    return HistGradientBoostingClassifier(
        random_state=0,
        max_iter=150,
        learning_rate=0.05,
        max_leaf_nodes=12,
        l2_regularization=1,
    )


def out_of_fold(x: Array, y: Array, groups: NDArray[Any]) -> Array:
    """Each alert scored by a model that never saw its account."""
    scores: Array = cross_val_predict(
        new_model(), x, y, groups=groups, cv=GroupKFold(5), method="predict_proba"
    )[:, 1]
    return scores


def export_tree(nodes: NDArray[Any], names: list[str], i: int = 0) -> dict[str, Any]:
    """One fitted tree as nested dicts, with each inner node's average value."""
    node = nodes[i]
    if node["is_leaf"]:
        return {"value": float(node["value"]), "count": int(node["count"])}
    yes = export_tree(nodes, names, int(node["left"]))
    no = export_tree(nodes, names, int(node["right"]))
    count = yes["count"] + no["count"]
    value = (yes["value"] * yes["count"] + no["value"] * no["count"]) / count
    return {
        "value": value,
        "count": count,
        "feature": names[node["feature_idx"]],
        "at_most": float(node["num_threshold"]),
        "yes": yes,
        "no": no,
    }


def tidy(tree: dict[str, Any]) -> dict[str, Any]:
    kept = {k: v for k, v in tree.items() if k != "count"}
    kept["value"] = round(kept["value"], 6)
    if "feature" in kept:
        kept |= {"yes": tidy(kept["yes"]), "no": tidy(kept["no"])}
    return kept


def load_pool() -> list[dict[str, Any]]:
    with connect(db.admin_dsn()) as admin:
        rows = admin.execute(POOL).fetchall()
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="v3")
    version = parser.parse_args().version
    rows = load_pool()
    names = list(rows[0]["features"])
    x = np.array([[r["features"][n] for n in names] for r in rows])
    y = np.array([r["true_positive"] for r in rows], dtype=np.float64)
    scores = out_of_fold(x, y, np.array([r["account_id"] for r in rows]))
    metrics = {
        "auc": round(float(roc_auc_score(y, scores)), 3),
        "closable_at_recall_0.95": round(closable(y, scores, 0.95), 3),
        "closable_at_recall_0.90": round(closable(y, scores, 0.90), 3),
    }
    print(metrics)

    fitted = new_model().fit(x, y)
    trees = [export_tree(t[0].nodes, names) for t in fitted._predictors]
    # Inner values are averages, so a tree's root value belongs to the intercept.
    intercept = float(fitted._baseline_prediction.item())
    intercept += sum(t["value"] for t in trees)
    out = REPO_ROOT / "data" / "config" / f"risk.{version}.json"
    model_json = {
        "version": version,
        "fitted_on": {"split": "pool", "alerts": len(y), "positives": int(y.sum())},
        "cross_validated": metrics,
        "typical_share": round(float(y.mean()), 4),
        # Scores below a cutoff hold back at most that share of the real cases.
        "cutoffs": {
            str(t): round(threshold_for_recall(scores, y, t), 4)
            for t in (0.99, 0.95, 0.9)
        },
        "features": names,
        "intercept": round(intercept, 6),
        "trees": [tidy(t) for t in trees],
    }
    out.write_text(json.dumps(model_json) + "\n")
    model = RiskModel.load(out)
    mine = np.array([model.score(r["features"]) for r in rows[:500]])
    assert np.allclose(mine, fitted.predict_proba(x[:500])[:, 1], atol=1e-4)
    print(f"wrote {out.name}: {len(trees)} trees, cutoffs {model.cutoffs}")


if __name__ == "__main__":
    main()
