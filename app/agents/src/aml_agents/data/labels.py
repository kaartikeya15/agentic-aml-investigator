"""Ground truth for alerts: laundering label and typology (spec 10)."""

from pathlib import Path

import polars as pl

KEY = ["ts_raw", "src", "dst", "amount_paid"]


def load_patterns(path: Path) -> pl.DataFrame:
    """Typology of each transaction listed in AMLworld's pattern file."""
    rows: list[tuple[str, str, str, float, str]] = []
    typology: str | None = None
    for line in path.read_text().splitlines():
        if line.startswith("BEGIN LAUNDERING ATTEMPT"):
            typology = line.split(" - ", 1)[1].split(":")[0].strip().lower()
        elif line.startswith("END LAUNDERING ATTEMPT"):
            typology = None
        elif typology and line.strip():
            f = line.split(",")
            rows.append(
                (f[0], f"{f[1]}:{f[2]}", f"{f[3]}:{f[4]}", float(f[7]), typology)
            )
    return pl.DataFrame(rows, schema=[*KEY, "typology"], orient="row").unique(
        KEY, keep="first", maintain_order=True
    )


def laundering_transactions(txns: pl.DataFrame, patterns: pl.DataFrame) -> pl.DataFrame:
    return (
        txns.filter(pl.col("is_laundering"))
        .join(patterns, on=KEY, how="left")
        .select("txn_id", "ts", "src", "dst", pl.col("typology").fill_null("unknown"))
        .sort("txn_id")
    )


def label_alerts(alerts: pl.DataFrame, laundering: pl.DataFrame) -> pl.DataFrame:
    """alert_id, true_positive, true_typology (null for false positives).

    The typology is the most common known one in the window, or "unknown".
    """
    sides = pl.concat(
        [
            laundering.select(pl.col(side).alias("account_id"), "ts", "typology")
            for side in ("src", "dst")
        ]
    )
    hits = (
        alerts.join(sides, on="account_id")
        .filter(
            (pl.col("ts") >= pl.col("window_start"))
            & (pl.col("ts") < pl.col("window_end"))
        )
        .group_by("alert_id", "typology")
        .len()
        .with_columns((pl.col("typology") == "unknown").alias("is_unknown"))
        .sort(
            ["alert_id", "is_unknown", "len", "typology"],
            descending=[False, False, True, False],
        )
        .group_by("alert_id", maintain_order=True)
        .agg(pl.col("typology").first().alias("true_typology"))
    )
    return (
        alerts.select("alert_id", "account_id", "rule")
        .join(hits, on="alert_id", how="left", maintain_order="left")
        .with_columns(pl.col("true_typology").is_not_null().alias("true_positive"))
    )
