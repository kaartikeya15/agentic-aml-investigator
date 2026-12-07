"""Read AMLworld transactions and derive per-account views."""

from datetime import datetime
from pathlib import Path

import polars as pl

USD = "US Dollar"
COLUMNS = [
    "ts_raw",
    "from_bank",
    "from_acct",
    "to_bank",
    "to_acct",
    "amount_received",
    "currency_received",
    "amount_paid",
    "currency_paid",
    "payment_format",
    "is_laundering",
]
TEXT = {"ts_raw", "from_bank", "from_acct", "to_bank", "to_acct"}
TEXT |= {"currency_received", "currency_paid", "payment_format"}
SCHEMA = {
    c: pl.String if c in TEXT else pl.Int8 if c == "is_laundering" else pl.Float64
    for c in COLUMNS
}


def load_transactions(path: Path, end: datetime) -> pl.DataFrame:
    """Transactions before `end`, with account ids (`bank:account`) and USD amounts."""
    # The header names two columns "Account", so it is replaced by our own schema.
    raw = pl.read_csv(path, has_header=False, skip_rows=1, schema=SCHEMA)
    txns = (
        raw.with_row_index("txn_id")
        .with_columns(
            pl.col("txn_id").cast(pl.Int64),
            pl.col("ts_raw").str.to_datetime("%Y/%m/%d %H:%M").alias("ts"),
            pl.concat_str("from_bank", "from_acct", separator=":").alias("src"),
            pl.concat_str("to_bank", "to_acct", separator=":").alias("dst"),
            pl.col("is_laundering") == 1,
        )
        .filter(pl.col("ts") < end)
    )
    rates = usd_rates(txns)
    missing = set(txns["currency_paid"].unique()) - set(rates["currency"])
    if missing:
        raise ValueError(f"no USD rate could be derived for: {sorted(missing)}")
    return (
        txns.join(
            rates, left_on="currency_paid", right_on="currency", maintain_order="left"
        )
        .with_columns((pl.col("amount_paid") * pl.col("rate")).round(2).alias("usd"))
        .drop("rate", "from_bank", "from_acct", "to_bank", "to_acct")
    )


def usd_rates(txns: pl.DataFrame) -> pl.DataFrame:
    """Median USD rate per currency, from the data's own cross-currency payments."""
    paid, received = pl.col("currency_paid"), pl.col("currency_received")
    to_usd = txns.filter((received == USD) & (paid != USD)).select(
        paid.alias("currency"),
        (pl.col("amount_received") / pl.col("amount_paid")).alias("rate"),
    )
    from_usd = txns.filter((paid == USD) & (received != USD)).select(
        received.alias("currency"),
        (pl.col("amount_paid") / pl.col("amount_received")).alias("rate"),
    )
    rates = (
        pl.concat([to_usd, from_usd])
        .filter(pl.col("rate").is_finite())
        .group_by("currency")
        .agg(pl.col("rate").median())
        .sort("currency")
    )
    return pl.concat([pl.DataFrame({"currency": [USD], "rate": [1.0]}), rates])


def to_legs(txns: pl.DataFrame) -> pl.DataFrame:
    """One row per account side of a transaction. Self-transfers are left out."""
    moved = txns.filter(pl.col("src") != pl.col("dst"))

    def side(account: str, counterparty: str, inbound: bool) -> pl.DataFrame:
        return moved.select(
            pl.col(account).alias("account_id"),
            pl.col(counterparty).alias("counterparty"),
            pl.lit(inbound).alias("inbound"),
            "txn_id",
            "ts",
            "usd",
            "payment_format",
        )

    return pl.concat([side("src", "dst", False), side("dst", "src", True)]).sort(
        "account_id", "ts", "txn_id", "inbound"
    )


def involved_accounts(txns: pl.DataFrame) -> pl.Series:
    """Accounts on either side of a laundering transaction."""
    bad = txns.filter(pl.col("is_laundering"))
    return pl.concat([bad["src"], bad["dst"].alias("src")]).unique().sort()


def account_summary(txns: pl.DataFrame, days: int) -> pl.DataFrame:
    """Per account: main currency, 30-day volume estimate, laundering involvement."""
    sides = pl.concat(
        [
            txns.select(
                pl.col("src").alias("account_id"), pl.col("currency_paid").alias("c")
            ),
            txns.select(
                pl.col("dst").alias("account_id"),
                pl.col("currency_received").alias("c"),
            ),
        ]
    )
    currency = (
        sides.group_by("account_id", "c")
        .len()
        .sort(["account_id", "len", "c"], descending=[False, True, False])
        .group_by("account_id", maintain_order=True)
        .agg(pl.col("c").first().alias("currency"))
    )
    volume = (
        to_legs(txns)
        .group_by("account_id")
        .agg((pl.col("usd").sum() / days * 30).alias("actual_monthly_usd"))
    )
    involved = involved_accounts(txns)
    return (
        currency.join(volume, on="account_id", how="left")
        .with_columns(
            pl.col("actual_monthly_usd").fill_null(0.0),
            pl.col("account_id").is_in(involved.implode()).alias("involved"),
        )
        .sort("account_id")
    )
