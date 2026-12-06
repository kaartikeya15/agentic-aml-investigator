# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0"]
# ///
"""Week-0 threshold sweep for R2 and R3 (spec 10), on HI-Small trimmed to Sep 1-10.

Throwaway, like spike_hi_small.py, whose loaders it reuses.

Usage: uv run scripts/spike_sweep.py [--end 2022-09-11] [--out results/spike/sweep.md]
"""

from __future__ import annotations

import argparse
import datetime as dt
import itertools
from pathlib import Path

import polars as pl
from spike_hi_small import (
    label_alerts,
    load_patterns,
    load_transactions,
    md_table,
    merge_into_alerts,
    to_legs,
    usd_rates,
    windows,
)

IS_IN = pl.col("dir") == "in"
IS_OUT = pl.col("dir") == "out"


def evaluate(flags: pl.DataFrame, txns, patterns, n_bad_accounts: int) -> dict:
    if flags.height == 0:
        return {"alerts": 0, "true_pos": 0, "fp_rate": None, "acct_coverage": 0.0}
    alerts = label_alerts(merge_into_alerts(flags), txns, patterns)
    tp = int(alerts["true_positive"].sum())
    covered = alerts.filter(pl.col("true_positive"))["account"].n_unique()
    return {
        "alerts": alerts.height,
        "true_pos": tp,
        "fp_rate": round(1 - tp / alerts.height, 3),
        "acct_coverage": round(covered / n_bad_accounts, 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trans", type=Path, default=Path("data/raw/HI-Small_Trans.csv"))
    ap.add_argument(
        "--patterns", type=Path, default=Path("data/raw/HI-Small_Patterns.txt")
    )
    ap.add_argument("--end", default="2022-09-11", help="exclusive end date (trim tail)")
    ap.add_argument("--out", type=Path, default=Path("results/spike/sweep.md"))
    args = ap.parse_args()

    end = dt.datetime.fromisoformat(args.end)
    txns = load_transactions(args.trans).filter(pl.col("ts") < end)
    patterns = load_patterns(args.patterns)
    legs = to_legs(txns, usd_rates(txns))
    bad = txns.filter(pl.col("is_laundering") == 1)
    n_bad_accounts = pl.concat([bad["src"], bad["dst"]]).n_unique()

    def flags_for(w: pl.DataFrame, cond: pl.Expr, rule: str) -> pl.DataFrame:
        return w.filter(cond).select(
            "account", pl.lit(rule).alias("rule"), "ts", "ts_end"
        )

    # R2: rapid movement. Window aggregates once per (window, format filter).
    r2_rows = []
    for period, ach_only in itertools.product(["1d", "2d", "3d"], [False, True]):
        src = legs.filter(pl.col("format") == "ACH") if ach_only else legs
        w = windows(
            src,
            period,
            [
                pl.col("usd").filter(IS_IN).sum().alias("in_usd"),
                pl.col("usd").filter(IS_OUT).sum().alias("out_usd"),
            ],
        )
        for min_in, share in itertools.product([2_000, 5_000, 10_000, 50_000], [0.7, 0.9]):
            cond = (pl.col("in_usd") >= min_in) & (
                pl.col("out_usd") >= share * pl.col("in_usd")
            )
            r2_rows.append(
                {
                    "window": period,
                    "ach_only": ach_only,
                    "min_in_usd": min_in,
                    "out_share": share,
                    **evaluate(flags_for(w, cond, "R2"), txns, patterns, n_bad_accounts),
                }
            )

    # R3: fan-in / fan-out.
    r3_rows = []
    for period in ["3d", "5d", "7d"]:
        w = windows(
            legs,
            period,
            [
                pl.col("cp").filter(IS_IN).n_unique().alias("in_cps"),
                pl.col("cp").filter(IS_OUT).n_unique().alias("out_cps"),
            ],
        )
        for n in [10, 15, 20]:
            cond = (pl.col("in_cps") >= n) | (pl.col("out_cps") >= n)
            r3_rows.append(
                {
                    "window": period,
                    "min_counterparties": n,
                    **evaluate(flags_for(w, cond, "R3"), txns, patterns, n_bad_accounts),
                }
            )

    r2 = pl.DataFrame(r2_rows).sort("fp_rate")
    r3 = pl.DataFrame(r3_rows).sort("fp_rate")
    report = f"""# R2 / R3 threshold sweep

Data trimmed to transactions before {args.end}: {txns.height:,} transactions,
{bad.height:,} laundering, {n_bad_accounts:,} laundering accounts.
`acct_coverage` = share of laundering accounts with a true-positive alert.

## R2 rapid movement
{md_table(r2)}

## R3 fan-in / fan-out
{md_table(r3)}
"""
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report)
    print(report)


if __name__ == "__main__":
    main()
