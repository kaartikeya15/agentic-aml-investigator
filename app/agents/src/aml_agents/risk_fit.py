"""Fit the risk score on the `pool` split (`make risk`). Never reads dev or eval labels.

Same-entity judgments come from the LLM at run time. Here the true signal flags stand in
for them, so the fit assumes `screening` judges perfectly.
"""

import argparse
import json

import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from aml_agents.data import db
from aml_agents.data.common import REPO_ROOT
from aml_agents.risk import risk_features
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="v1")
    version = parser.parse_args().version

    with connect(db.admin_dsn()) as admin:
        rows = admin.execute(POOL).fetchall()
    features = []
    with connect(
        db.admin_dsn(), user=db.AGENT_ROLE, password=db.agent_password()
    ) as conn:
        for r in rows:
            alert, log = get_alert(conn, r["alert_id"]), EvidenceLog()
            txn.case_facts(conn, alert, log)
            txn.run_all(conn, alert, log)
            network.run_all(conn, alert, log)
            features.append(
                risk_features(
                    log.items, alert.rule, r["sanctions_genuine"], r["media_true_hit"]
                )
            )
    names = list(features[0])
    x = np.array([[f[n] for n in names] for f in features])
    y = np.array([r["true_positive"] for r in rows], dtype=np.float64)
    groups = np.array([r["account_id"] for r in rows])

    logistic = make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=2000))
    boosted = HistGradientBoostingClassifier(
        random_state=0, max_iter=150, learning_rate=0.05
    )
    metrics = {}
    for name, model in (("risk_score", logistic), ("boosted_trees", boosted)):
        scores = cross_val_predict(
            model, x, y, groups=groups, cv=GroupKFold(5), method="predict_proba"
        )[:, 1]
        metrics[name] = {
            "auc": round(float(roc_auc_score(y, scores)), 3),
            "closable_at_recall_0.95": round(closable(y, scores, 0.95), 3),
            "closable_at_recall_0.90": round(closable(y, scores, 0.90), 3),
        }
        print(name, metrics[name])

    logistic.fit(x, y)
    scaler, fitted = logistic[0], logistic[1]
    weights = fitted.coef_[0] / scaler.scale_
    intercept = float(fitted.intercept_[0] - np.sum(weights * scaler.mean_))
    out = REPO_ROOT / "data" / "config" / f"risk.{version}.json"
    model_json = {
        "version": version,
        "fitted_on": {"split": "pool", "alerts": len(y), "positives": int(y.sum())},
        "cross_validated": metrics,
        "intercept": round(intercept, 4),
        "weights": {n: round(float(w), 4) for n, w in zip(names, weights, strict=True)},
    }
    out.write_text(json.dumps(model_json, indent=1) + "\n")
    print(json.dumps(model_json["weights"], indent=1))


if __name__ == "__main__":
    main()
