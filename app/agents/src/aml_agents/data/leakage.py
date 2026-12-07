"""Leakage check: do the synthetic layers give the answer away? (spec 10)"""

import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold, cross_val_predict

SIGNALS = [
    "kyc_mismatch",
    "sanctions_genuine",
    "sanctions_near_match",
    "media_true_hit",
    "media_collision",
]
INBOUND = pl.col("inbound")


def transaction_features(alerts: pl.DataFrame, legs: pl.DataFrame) -> pl.DataFrame:
    """Aggregates over each alert's window. No labels, KYC, names or countries."""
    in_window = (
        alerts.select("alert_id", "account_id", "window_start", "window_end")
        .join(legs, on="account_id")
        .filter(
            (pl.col("ts") >= pl.col("window_start"))
            & (pl.col("ts") < pl.col("window_end"))
        )
    )
    usd, other = pl.col("usd"), pl.col("counterparty")
    return (
        in_window.group_by("alert_id")
        .agg(
            usd.filter(INBOUND).sum().alias("inbound_usd"),
            usd.filter(~INBOUND).sum().alias("outbound_usd"),
            INBOUND.sum().alias("inbound_count"),
            (~INBOUND).sum().alias("outbound_count"),
            other.filter(INBOUND).n_unique().alias("sources"),
            other.filter(~INBOUND).n_unique().alias("targets"),
            usd.median().alias("median_usd"),
            usd.max().alias("max_usd"),
            *[
                (pl.col("payment_format") == f).mean().alias(f"share_{f.lower()}")
                for f in ("ACH", "Cash", "Cheque", "Wire", "Bitcoin")
            ],
        )
        .sort("alert_id")
    )


def grouped_auc(
    features: pl.DataFrame, labels: pl.Series, accounts: pl.Series
) -> float:
    """Cross-validated AUC, keeping each account inside one fold."""
    scores = cross_val_predict(
        HistGradientBoostingClassifier(
            random_state=0, max_iter=150, learning_rate=0.05
        ),
        features.cast(pl.Float64).to_numpy(),
        labels.to_numpy(),
        groups=accounts.to_numpy(),
        cv=GroupKFold(n_splits=5),
        method="predict_proba",
    )[:, 1]
    return float(roc_auc_score(labels.to_numpy(), scores))


def leakage_check(
    alerts: pl.DataFrame,
    labels: pl.DataFrame,
    signals: pl.DataFrame,
    legs: pl.DataFrame,
) -> dict[str, float]:
    """AUCs on `pool`. The synthetic model sees the true signal flags, so it is an
    upper bound: what a perfect screening and KYC analyst could get from them."""
    pool = labels.filter(pl.col("split") == "pool").sort("alert_id")
    txn = pool.join(
        transaction_features(alerts, legs), on="alert_id", maintain_order="left"
    )
    syn = pool.join(signals, on="account_id", how="left", maintain_order="left")
    y, groups = pool["true_positive"], pool["account_id"]
    txn_x = txn.drop(pool.columns)
    syn_x = syn.select(SIGNALS)
    return {
        "synthetic_only": grouped_auc(syn_x, y, groups),
        "transactions_only": grouped_auc(txn_x, y, groups),
        "both": grouped_auc(pl.concat([txn_x, syn_x], how="horizontal"), y, groups),
    }
