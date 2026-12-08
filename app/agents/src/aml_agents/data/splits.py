"""Account-disjoint dev / eval / pool splits and the frozen manifest (spec 10)."""

import hashlib
import json
from pathlib import Path
from typing import Any

import polars as pl

from aml_agents.data.common import Config, layer_rng


def _quotas(counts: dict[str, int], size: int) -> dict[str, int]:
    """Split `size` across strata in proportion to `counts` (largest remainder)."""
    total = sum(counts.values())
    exact = {k: size * v / total for k, v in counts.items()}
    quotas = {k: int(x) for k, x in exact.items()}
    by_remainder = sorted(exact, key=lambda k: (quotas[k] - exact[k], k))
    for k in by_remainder[: size - sum(quotas.values())]:
        quotas[k] += 1
    return quotas


def assign_splits(labels: pl.DataFrame, config: Config) -> pl.DataFrame:
    """Add `split` and `weight` to labelled alerts.

    `weight` is how many alerts of the same rule and label each sampled alert stands
    for, used to undo the oversampling of positives (spec 13). Every split has the
    usual mix of rules. With `stratify_by_match`, it also has the usual share of
    customers with a confirmed sanctions or news match (`confirmed_match`).
    """
    rng = layer_rng(int(config["seed"]), "splits")
    shuffled = labels.sort("alert_id")[rng.permutation(labels.height)]
    chosen: dict[str, str] = {}
    used_accounts: set[str] = set()
    for split in ("retired", "eval", "dev"):
        wanted = config["splits"][split]
        size, positives = wanted["size"], wanted["positives"]
        stratum = pl.col("rule")
        if wanted.get("stratify_by_match"):
            stratum = pl.format("{}/{}", "rule", "confirmed_match")
        for positive, n in ((True, positives), (False, size - positives)):
            group = shuffled.filter(pl.col("true_positive") == positive).with_columns(
                stratum.alias("stratum")
            )
            counts = dict(group.group_by("stratum").len().sort("stratum").iter_rows())
            for name, quota in _quotas(counts, n).items():
                taken = 0
                rows = group.filter(pl.col("stratum") == name)
                for alert_id, account_id in rows.select(
                    "alert_id", "account_id"
                ).iter_rows():
                    if taken == quota:
                        break
                    if account_id not in used_accounts:
                        used_accounts.add(account_id)
                        chosen[alert_id] = "held_out" if split == "retired" else split
                        taken += 1
                if taken < quota:
                    raise ValueError(f"not enough alerts for {split}/{name}/{positive}")
    weighted_by = ["rule", "true_positive"]
    return labels.with_columns(
        pl.when(pl.col("alert_id").is_in(sorted(chosen)))
        .then(pl.col("alert_id").replace_strict(chosen, default=None))
        .when(pl.col("account_id").is_in(sorted(used_accounts)))
        .then(pl.lit("held_out"))
        .otherwise(pl.lit("pool"))
        .alias("split")
    ).with_columns(
        (pl.len().over(weighted_by) / pl.len().over([*weighted_by, "split"])).alias(
            "weight"
        )
    )


def ids_hash(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def build_manifest(
    labels: pl.DataFrame, config: Config, inputs: dict[str, str]
) -> dict[str, Any]:
    ids = {
        split: sorted(labels.filter(pl.col("split") == split)["alert_id"].to_list())
        for split in ("dev", "eval")
    }
    return {
        "seed": config["seed"],
        "counts": dict(labels.group_by("split").len().sort("split").iter_rows()),
        "eval_sha256": ids_hash(ids["eval"]),
        "inputs_sha256": inputs,
        **ids,
    }


def freeze(manifest: dict[str, Any], path: Path, refreeze: bool) -> None:
    """Write the manifest. Refuse to change a frozen eval split by accident."""
    if path.exists() and not refreeze:
        frozen = json.loads(path.read_text())["eval_sha256"]
        if frozen != manifest["eval_sha256"]:
            raise SystemExit(
                f"The eval split changed (frozen {frozen[:12]}, now "
                f"{manifest['eval_sha256'][:12]}). Old eval results would no longer be "
                "comparable. Undo the change, or pass --refreeze on purpose."
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=1) + "\n")
