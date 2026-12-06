# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0"]
# ///
"""Week-0 data spike on AMLworld HI-Small (spec 10).

Throwaway: answers the questions spec 10 needs before it is frozen.
  - What date range does the dataset cover?
  - What are the laundering rate, payment formats and currencies?
  - With default settings, how many alerts does each rule fire, and what is the
    false-positive rate?

Usage:
  uv run scripts/spike_hi_small.py [--trans data/raw/HI-Small_Trans.csv]
                                   [--patterns data/raw/HI-Small_Patterns.txt]
                                   [--out results/spike/report.md]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

USD = "US Dollar"

# Default rule settings from spec 10. R4 (profile mismatch) needs synthetic KYC and is
# not evaluated here.
R1_WINDOW, R1_MIN_COUNT, R1_LOW, R1_HIGH = "7d", 3, 8_000.0, 10_000.0
R2_WINDOW, R2_MIN_INBOUND_USD, R2_OUT_SHARE = "2d", 10_000.0, 0.70
R3_WINDOW, R3_MIN_COUNTERPARTIES = "7d", 10


def load_transactions(path: Path) -> pl.DataFrame:
    # Bank ids have leading zeros ("010"), so read them as text.
    df = pl.read_csv(
        path,
        infer_schema_length=10_000,
        schema_overrides={"From Bank": pl.Utf8, "To Bank": pl.Utf8},
    )
    # The file has two columns named "Account"; polars renames the second one.
    cols = df.columns
    df = df.rename(
        {
            cols[0]: "ts_raw",
            cols[1]: "from_bank",
            cols[2]: "from_acct",
            cols[3]: "to_bank",
            cols[4]: "to_acct",
            cols[5]: "amt_received",
            cols[6]: "cur_received",
            cols[7]: "amt_paid",
            cols[8]: "cur_paid",
            cols[9]: "format",
            cols[10]: "is_laundering",
        }
    )
    return df.with_columns(
        pl.col("ts_raw").str.strptime(pl.Datetime, "%Y/%m/%d %H:%M").alias("ts"),
        (pl.col("from_bank") + ":" + pl.col("from_acct")).alias("src"),
        (pl.col("to_bank") + ":" + pl.col("to_acct")).alias("dst"),
    ).with_row_index("txn_id")


def usd_rates(df: pl.DataFrame) -> dict[str, float]:
    """Derive each currency's USD rate from cross-currency transactions in the data."""
    paid_x_recv_usd = (
        df.filter((pl.col("cur_received") == USD) & (pl.col("cur_paid") != USD))
        .group_by("cur_paid")
        .agg((pl.col("amt_received") / pl.col("amt_paid")).median().alias("rate"))
        .rename({"cur_paid": "cur"})
    )
    paid_usd_recv_x = (
        df.filter((pl.col("cur_paid") == USD) & (pl.col("cur_received") != USD))
        .group_by("cur_received")
        .agg((pl.col("amt_paid") / pl.col("amt_received")).median().alias("rate"))
        .rename({"cur_received": "cur"})
    )
    rates = {USD: 1.0}
    for frame in (paid_usd_recv_x, paid_x_recv_usd):  # second one wins on overlap
        rates.update(dict(zip(frame["cur"], frame["rate"])))
    return rates


def to_legs(df: pl.DataFrame, rates: dict[str, float]) -> pl.DataFrame:
    """One row per (account, transaction) side. Self-transfers are excluded."""
    rate = lambda c: pl.col(c).replace_strict(rates, default=None)  # noqa: E731
    base = df.filter(pl.col("src") != pl.col("dst")).with_columns(
        (pl.col("amt_paid") * rate("cur_paid")).alias("usd_out"),
        (pl.col("amt_received") * rate("cur_received")).alias("usd_in"),
    )
    out_legs = base.select(
        pl.col("src").alias("account"),
        "ts",
        pl.lit("out").alias("dir"),
        pl.col("dst").alias("cp"),
        pl.col("usd_out").alias("usd"),
        "format",
    )
    in_legs = base.select(
        pl.col("dst").alias("account"),
        "ts",
        pl.lit("in").alias("dir"),
        pl.col("src").alias("cp"),
        pl.col("usd_in").alias("usd"),
        "format",
    )
    return pl.concat([out_legs, in_legs]).sort("account", "ts")


def windows(legs: pl.DataFrame, period: str, aggs: list[pl.Expr]) -> pl.DataFrame:
    return (
        legs.group_by_dynamic(
            "ts", every="1d", period=period, group_by="account", start_by="window"
        )
        .agg(aggs)
        .with_columns(pl.col("ts").dt.offset_by(period).alias("ts_end"))
    )


def flagged_windows(legs: pl.DataFrame) -> pl.DataFrame:
    is_in = pl.col("dir") == "in"
    is_out = pl.col("dir") == "out"

    w7 = windows(
        legs,
        "7d",
        [
            (
                is_in
                & (pl.col("format") == "Cash")
                & pl.col("usd").is_between(R1_LOW, R1_HIGH, closed="left")
            )
            .sum()
            .alias("r1_count"),
            pl.col("cp").filter(is_in).n_unique().alias("in_cps"),
            pl.col("cp").filter(is_out).n_unique().alias("out_cps"),
        ],
    )
    r1 = w7.filter(pl.col("r1_count") >= R1_MIN_COUNT).with_columns(
        pl.lit("R1_structuring").alias("rule")
    )
    r3 = w7.filter(
        (pl.col("in_cps") >= R3_MIN_COUNTERPARTIES)
        | (pl.col("out_cps") >= R3_MIN_COUNTERPARTIES)
    ).with_columns(pl.lit("R3_fan_in_out").alias("rule"))

    w2 = windows(
        legs,
        R2_WINDOW,
        [
            pl.col("usd").filter(is_in).sum().alias("in_usd"),
            pl.col("usd").filter(is_out).sum().alias("out_usd"),
        ],
    )
    r2 = w2.filter(
        (pl.col("in_usd") >= R2_MIN_INBOUND_USD)
        & (pl.col("out_usd") >= R2_OUT_SHARE * pl.col("in_usd"))
    ).with_columns(pl.lit("R2_rapid_movement").alias("rule"))

    keep = ["account", "rule", "ts", "ts_end"]
    return pl.concat([r1.select(keep), r2.select(keep), r3.select(keep)])


def merge_into_alerts(flags: pl.DataFrame) -> pl.DataFrame:
    """Overlapping flagged windows for the same account and rule become one alert."""
    return (
        flags.sort("account", "rule", "ts")
        .with_columns(
            pl.col("ts_end")
            .cum_max()
            .shift(1)
            .over("account", "rule")
            .alias("prev_end")
        )
        .with_columns(
            (pl.col("prev_end").is_null() | (pl.col("ts") > pl.col("prev_end")))
            .cast(pl.Int32)
            .cum_sum()
            .over("account", "rule")
            .alias("seq")
        )
        .group_by("account", "rule", "seq")
        .agg(pl.col("ts").min().alias("start"), pl.col("ts_end").max().alias("end"))
        .drop("seq")
        .with_row_index("alert_id")
    )


def load_patterns(path: Path) -> pl.DataFrame:
    """Map pattern transactions to their typology (FAN-OUT, CYCLE, ...)."""
    rows, typology = [], None
    for line in path.read_text().splitlines():
        if line.startswith("BEGIN LAUNDERING ATTEMPT"):
            typology = line.split("-", 1)[1].split(":")[0].strip()
        elif line.startswith("END LAUNDERING ATTEMPT"):
            typology = None
        elif typology and line.strip():
            p = line.split(",")
            rows.append(
                (p[0], f"{p[1]}:{p[2]}", f"{p[3]}:{p[4]}", float(p[7]), typology)
            )
    return pl.DataFrame(
        rows,
        schema=["ts_raw", "src", "dst", "amt_paid", "typology"],
        orient="row",
    ).unique(subset=["ts_raw", "src", "dst", "amt_paid"], keep="first")


def label_alerts(
    alerts: pl.DataFrame, txns: pl.DataFrame, patterns: pl.DataFrame | None
) -> pl.DataFrame:
    bad = txns.filter(pl.col("is_laundering") == 1)
    if patterns is not None:
        bad = bad.join(
            patterns, on=["ts_raw", "src", "dst", "amt_paid"], how="left"
        )
    else:
        bad = bad.with_columns(pl.lit(None, pl.Utf8).alias("typology"))
    bad_legs = pl.concat(
        [
            bad.select(pl.col("src").alias("account"), "ts", "typology"),
            bad.select(pl.col("dst").alias("account"), "ts", "typology"),
        ]
    )
    hits = (
        alerts.join(bad_legs, on="account")
        .filter((pl.col("ts") >= pl.col("start")) & (pl.col("ts") < pl.col("end")))
        .group_by("alert_id")
        .agg(pl.col("typology").drop_nulls().mode().first().alias("true_typology"))
        .with_columns(pl.lit(True).alias("true_positive"))
    )
    return alerts.join(hits, on="alert_id", how="left").with_columns(
        pl.col("true_positive").fill_null(False),
        pl.col("true_typology").fill_null("unknown"),
    )


def md_table(df: pl.DataFrame) -> str:
    header = "| " + " | ".join(df.columns) + " |"
    sep = "|" + "|".join("---" for _ in df.columns) + "|"
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in df.iter_rows()]
    return "\n".join([header, sep, *body])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trans", type=Path, default=Path("data/raw/HI-Small_Trans.csv"))
    ap.add_argument(
        "--patterns", type=Path, default=Path("data/raw/HI-Small_Patterns.txt")
    )
    ap.add_argument("--out", type=Path, default=Path("results/spike/report.md"))
    args = ap.parse_args()

    txns = load_transactions(args.trans)
    patterns = load_patterns(args.patterns) if args.patterns.exists() else None
    rates = usd_rates(txns)
    legs = to_legs(txns, rates)
    alerts = label_alerts(merge_into_alerts(flagged_windows(legs)), txns, patterns)

    accounts = pl.concat([txns["src"], txns["dst"]]).n_unique()
    bad_accounts = pl.concat(
        [
            txns.filter(pl.col("is_laundering") == 1)["src"],
            txns.filter(pl.col("is_laundering") == 1)["dst"],
        ]
    ).unique()
    covered = alerts.filter(pl.col("true_positive"))["account"].unique()
    t0, t1 = txns["ts"].min(), txns["ts"].max()

    per_day = (
        txns.group_by(pl.col("ts").dt.date().alias("day"))
        .agg(
            pl.len().alias("txns"),
            pl.col("is_laundering").sum().alias("laundering"),
        )
        .sort("day")
    )
    by_rule = (
        alerts.group_by("rule")
        .agg(
            pl.len().alias("alerts"),
            pl.col("true_positive").sum().alias("true_pos"),
            pl.col("account").n_unique().alias("accounts"),
        )
        .with_columns(
            (1 - pl.col("true_pos") / pl.col("alerts")).round(3).alias("fp_rate")
        )
        .sort("rule")
    )
    typologies = (
        alerts.filter(pl.col("true_positive"))
        .group_by("true_typology")
        .agg(pl.len().alias("alerts"))
        .sort("alerts", descending=True)
    )
    missing_fx = sorted((set(txns["cur_paid"]) | set(txns["cur_received"])) - set(rates))

    tp = int(alerts["true_positive"].sum())
    report = f"""# HI-Small data spike

## Dataset
- Transactions: {txns.height:,}; accounts: {accounts:,}
- Date range: {t0} → {t1} ({(t1.date() - t0.date()).days + 1} calendar days)
- Laundering transactions: {int(txns["is_laundering"].sum()):,} \
({txns["is_laundering"].mean():.4%}); accounts involved: {bad_accounts.len():,}
- Pattern file: {"loaded, " + f"{0 if patterns is None else patterns.height:,} pattern transactions" if patterns is not None else "not found"}
- Currencies without a derived USD rate: {missing_fx or "none"}

### Transactions per day
{md_table(per_day)}

### Payment formats
{md_table(txns.group_by("format").agg(pl.len().alias("txns"), pl.col("is_laundering").sum().alias("laundering")).sort("txns", descending=True))}

### USD rates derived from the data
{md_table(pl.DataFrame({"currency": list(rates), "usd_per_unit": [round(v, 6) for v in rates.values()]}))}

## Alerts at default settings
R1: ≥{R1_MIN_COUNT} inbound cash ${R1_LOW:,.0f}–${R1_HIGH:,.0f} in {R1_WINDOW}.
R2: inbound ≥ ${R2_MIN_INBOUND_USD:,.0f} and outbound ≥ {R2_OUT_SHARE:.0%} of it in {R2_WINDOW}.
R3: ≥{R3_MIN_COUNTERPARTIES} distinct counterparties in or out in {R3_WINDOW}.
R4 (profile mismatch) needs synthetic KYC and is not evaluated.

{md_table(by_rule)}

- All rules: {alerts.height:,} alerts, {tp:,} true positives, \
FP rate {1 - tp / max(alerts.height, 1):.3f}
- Laundering accounts covered by a true-positive alert: \
{covered.len():,} of {bad_accounts.len():,} ({covered.len() / max(bad_accounts.len(), 1):.1%})

### Typologies among true-positive alerts
{md_table(typologies)}
"""
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report)
    print(report)
    print(f"Written to {args.out}")


if __name__ == "__main__":
    main()
