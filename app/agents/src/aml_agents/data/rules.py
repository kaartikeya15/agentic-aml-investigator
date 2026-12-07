"""Mock transaction monitoring: rules R1-R4 turn transactions into alerts (spec 10)."""

import hashlib
from datetime import datetime

import polars as pl

from aml_agents.data.common import Config

INBOUND = pl.col("inbound")
FLAG_COLUMNS = ["account_id", "rule", "start", "end"]


def _windows(legs: pl.DataFrame, days: int, aggs: list[pl.Expr]) -> pl.DataFrame:
    """Aggregates per account over `days`-long windows starting on each day."""
    return (
        legs.group_by_dynamic(
            "ts",
            every="1d",
            period=f"{days}d",
            group_by="account_id",
            start_by="window",
        )
        .agg(aggs)
        .with_columns(
            pl.col("ts").alias("start"),
            pl.col("ts").dt.offset_by(f"{days}d").alias("end"),
        )
    )


def _flag(windows: pl.DataFrame, rule: str, condition: pl.Expr) -> pl.DataFrame:
    return (
        windows.filter(condition)
        .with_columns(pl.lit(rule).alias("rule"))
        .select(FLAG_COLUMNS)
    )


def r1_structuring(legs: pl.DataFrame, cfg: Config) -> pl.DataFrame:
    deposits = legs.filter(
        INBOUND
        & (pl.col("payment_format") == "Cash")
        & pl.col("usd").is_between(cfg["low_usd"], cfg["high_usd"], closed="left")
    )
    windows = _windows(deposits, cfg["window_days"], [pl.len().alias("n")])
    return _flag(windows, "R1", pl.col("n") >= cfg["min_count"])


def r2_rapid_movement(legs: pl.DataFrame, cfg: Config) -> pl.DataFrame:
    windows = _windows(
        legs.filter(pl.col("payment_format") == cfg["payment_format"]),
        cfg["window_days"],
        [
            pl.col("usd").filter(INBOUND).sum().alias("inbound_usd"),
            pl.col("usd").filter(~INBOUND).sum().alias("outbound_usd"),
        ],
    )
    return _flag(
        windows,
        "R2",
        (pl.col("inbound_usd") >= cfg["min_inbound_usd"])
        & (pl.col("outbound_usd") >= cfg["min_outbound_share"] * pl.col("inbound_usd")),
    )


def r3_fan_in_out(legs: pl.DataFrame, cfg: Config) -> pl.DataFrame:
    windows = _windows(
        legs,
        cfg["window_days"],
        [
            pl.col("counterparty").filter(INBOUND).n_unique().alias("sources"),
            pl.col("counterparty").filter(~INBOUND).n_unique().alias("targets"),
        ],
    )
    return _flag(
        windows,
        "R3",
        pl.max_horizontal("sources", "targets") >= cfg["min_counterparties"],
    )


def r4_profile_mismatch(
    legs: pl.DataFrame, customers: pl.DataFrame, cfg: Config
) -> pl.DataFrame:
    windows = _windows(
        legs,
        cfg["window_days"],
        [pl.col("usd").sum().alias("volume_usd"), pl.len().alias("n")],
    ).join(customers.select("account_id", "declared_monthly_usd"), on="account_id")
    expected = pl.col("declared_monthly_usd") * cfg["window_days"] / 30
    return _flag(
        windows,
        "R4",
        (pl.col("volume_usd") > cfg["min_ratio"] * expected)
        & (pl.col("volume_usd") >= cfg["min_volume_usd"])
        & (pl.col("n") >= cfg["min_txns"]),
    )


def _alert_id(account_id: str, rule: str, start: datetime) -> str:
    key = f"{account_id}|{rule}|{start.isoformat()}"
    return "A" + hashlib.sha256(key.encode()).hexdigest()[:12]


def merge_flags(flags: pl.DataFrame, first: datetime, end: datetime) -> pl.DataFrame:
    """Merge overlapping windows per account and rule, clipped to the data's range."""
    group = ["account_id", "rule"]
    alerts = (
        flags.sort(*group, "start")
        .with_columns(pl.col("end").cum_max().shift(1).over(group).alias("prev_end"))
        .with_columns(
            (pl.col("prev_end").is_null() | (pl.col("start") > pl.col("prev_end")))
            .cum_sum()
            .over(group)
            .alias("run")
        )
        .group_by(*group, "run")
        .agg(pl.col("start").min(), pl.col("end").max())
        .with_columns(
            pl.max_horizontal("start", pl.lit(first)).alias("window_start"),
            pl.min_horizontal("end", pl.lit(end)).alias("window_end"),
        )
        .select(*group, "window_start", "window_end")
        .sort(*group, "window_start")
    )
    ids = [_alert_id(a, r, s) for a, r, s, _ in alerts.iter_rows()]
    return alerts.insert_column(0, pl.Series("alert_id", ids, dtype=pl.String))


def generate_alerts(
    legs: pl.DataFrame, customers: pl.DataFrame, rules: Config, end: datetime
) -> pl.DataFrame:
    flags = pl.concat(
        [
            r1_structuring(legs, rules["r1_structuring"]),
            r2_rapid_movement(legs, rules["r2_rapid_movement"]),
            r3_fan_in_out(legs, rules["r3_fan_in_out"]),
            r4_profile_mismatch(legs, customers, rules["r4_profile_mismatch"]),
        ]
    )
    first = legs["ts"].min()
    assert isinstance(first, datetime)
    midnight = first.replace(hour=0, minute=0, second=0, microsecond=0)
    return merge_flags(flags, midnight, end)
