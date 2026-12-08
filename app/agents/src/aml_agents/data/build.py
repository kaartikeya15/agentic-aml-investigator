"""`make data`: build the whole dataset from raw files and a seed (spec 10)."""

import argparse
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

import polars as pl

from aml_agents.data import db, sanctions
from aml_agents.data.common import REPO_ROOT, load_yaml
from aml_agents.data.customers import build_customers
from aml_agents.data.labels import label_alerts, laundering_transactions, load_patterns
from aml_agents.data.leakage import SIGNALS, leakage_check
from aml_agents.data.media import build_media
from aml_agents.data.rules import generate_alerts
from aml_agents.data.splits import assign_splits, build_manifest, freeze
from aml_agents.data.transactions import account_summary, load_transactions, to_legs

KAGGLE = "https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml"
FP_RANGE = (0.85, 0.95)


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refreeze", action="store_true", help="replace the eval split"
    )
    parser.add_argument("--skip-db", action="store_true", help="don't load Postgres")
    args = parser.parse_args()

    began = time.monotonic()

    def log(message: str) -> None:
        print(f"[{time.monotonic() - began:6.1f}s] {message}", flush=True)

    data = REPO_ROOT / "data"
    raw = data / "raw"
    trans, patterns = raw / "HI-Small_Trans.csv", raw / "HI-Small_Patterns.txt"
    missing = [p.name for p in (trans, patterns) if not p.exists()]
    if missing:
        raise SystemExit(
            f"Missing in {raw}: {', '.join(missing)}. Get them from {KAGGLE}"
        )
    sdn_path = raw / "ofac_sdn.csv"
    sanctions.ensure_sdn(sdn_path)

    rules = load_yaml(data / "config" / "rules.yaml")
    synthetic = load_yaml(data / "config" / "synthetic.yaml")
    end = datetime.fromisoformat(rules["data_end"])

    txns = load_transactions(trans, end)
    first = txns["ts"].min()
    assert isinstance(first, datetime)
    accounts = account_summary(txns, days=(end - first).days or 1)
    log(f"{txns.height:,} transactions, {accounts.height:,} accounts")

    customers = build_customers(accounts, synthetic)
    legs = to_legs(txns)
    alerts = generate_alerts(legs, customers, rules, end)
    alerted = set(alerts["account_id"])
    log(f"{alerts.height:,} alerts on {len(alerted):,} accounts")

    sdn = sanctions.parse_sdn(sdn_path)
    invented = sanctions.invent_listed(sdn, synthetic)
    customers = sanctions.add_sanctions_signals(customers, invented, alerted, synthetic)
    sdn = pl.concat([sdn, invented])
    media, links = build_media(customers, alerted, synthetic)
    customers = customers.with_columns(
        pl.col("account_id")
        .is_in(links.filter(pl.col("kind") == kind)["account_id"].unique().implode())
        .alias(f"media_{kind}")
        for kind in ("true_hit", "collision")
    )
    log(f"{sdn.height:,} listed people, {media.height:,} news items")

    laundering = laundering_transactions(txns, load_patterns(patterns))
    matched = customers.filter(pl.col("sanctions_genuine") | pl.col("media_true_hit"))
    labels = assign_splits(
        label_alerts(alerts, laundering).with_columns(
            pl.col("account_id")
            .is_in(matched["account_id"].implode())
            .alias("confirmed_match")
        ),
        synthetic,
    ).drop("confirmed_match")
    by_rule = (
        labels.group_by("rule")
        .agg(pl.len().alias("alerts"), pl.col("true_positive").sum().alias("positives"))
        .with_columns((1 - pl.col("positives") / pl.col("alerts")).alias("fp_rate"))
        .sort("rule")
    )
    fp_rate = 1 - labels["true_positive"].sum() / labels.height
    for rule, n, positives, rate in by_rule.iter_rows():
        log(f"  {rule}: {n:,} alerts, {positives} true positives, FP rate {rate:.3f}")
    log(f"  overall FP rate {fp_rate:.3f}")
    if not FP_RANGE[0] <= fp_rate <= FP_RANGE[1]:
        raise SystemExit(f"FP rate {fp_rate:.3f} is outside {FP_RANGE}")

    signals = customers.select("account_id", "involved", *SIGNALS, "sdn_id")
    auc = leakage_check(alerts, labels, signals, legs)
    log("leakage check AUC: " + ", ".join(f"{k} {v:.3f}" for k, v in auc.items()))
    gap = auc["transactions_only"] - auc["synthetic_only"]
    if gap < synthetic["leakage_min_auc_gap"]:
        raise SystemExit(f"Leakage check failed: AUC gap {gap:.3f} is too small")

    inputs = {p.name: sha256(p) for p in (trans, patterns, sdn_path)}
    manifest = build_manifest(labels, synthetic, inputs)
    freeze(manifest, data / "manifests" / "splits.json", args.refreeze)
    log(f"splits {manifest['counts']}, eval {manifest['eval_sha256'][:12]}")

    covered = labels.filter(pl.col("true_positive"))["account_id"].n_unique()
    summary = {
        "by_rule": by_rule.to_dicts(),
        "fp_rate": fp_rate,
        "laundering_account_coverage": covered / accounts["involved"].sum(),
        "leakage_auc": auc,
        "signal_rates_alerted": signals.filter(
            pl.col("account_id").is_in(sorted(alerted))
        )
        .group_by("involved")
        .agg(pl.len().alias("accounts"), pl.col(SIGNALS).mean())
        .sort("involved")
        .to_dicts(),
        "typologies": labels.filter(pl.col("true_positive"))["true_typology"]
        .value_counts(sort=True)
        .to_dicts(),
    }
    out = REPO_ROOT / "results" / "data" / "summary.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1) + "\n")

    if args.skip_db:
        return
    profile = ["customer_id", "name", "customer_type", "dob", "nationality", "country"]
    profile += ["city", "occupation_or_industry", "declared_monthly_usd", "onboarded"]
    db.load(
        {
            "customers": customers.select(*profile, "risk_rating"),
            "accounts": customers.select("account_id", "customer_id", "currency"),
            "transactions": txns.drop("ts_raw", "is_laundering"),
            "alerts": alerts,
            "sanctions_list": sdn,
            "media_items": media,
            "truth.laundering_transactions": laundering.select("txn_id", "typology"),
            "truth.alert_labels": labels.drop("account_id", "rule"),
            "truth.customer_signals": signals,
            "truth.media_links": links,
        },
        db.admin_dsn(),
    )
    log("loaded Postgres")


if __name__ == "__main__":
    main()
