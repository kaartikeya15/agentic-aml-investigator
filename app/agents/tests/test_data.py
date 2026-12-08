"""Data pipeline unit tests on small hand-made inputs (spec 10)."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from aml_agents.data import rules, sanctions, splits
from aml_agents.data.common import layer_rng
from aml_agents.data.labels import label_alerts, load_patterns
from aml_agents.data.media import build_media
from aml_agents.data.transactions import load_transactions, to_legs

DAY = datetime(2022, 9, 1)
END = datetime(2022, 9, 11)
HEADER = (
    "Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,"
    "Amount Paid,Payment Currency,Payment Format,Is Laundering"
)
SYNTHETIC = {
    "seed": 1,
    "splits": {
        "retired": {"size": 10, "positives": 4},
        "eval": {"size": 40, "positives": 15},
        "dev": {"size": 20, "positives": 8, "stratify_by_match": True},
    },
}


def leg(
    day: float, usd: float, inbound: bool, other: str = "x", fmt: str = "ACH"
) -> dict[str, object]:
    return {
        "account_id": "a",
        "counterparty": other,
        "inbound": inbound,
        "txn_id": 0,
        "ts": DAY + timedelta(days=day),
        "usd": usd,
        "payment_format": fmt,
    }


def test_load_trims_converts_and_keeps_leading_zeros(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(
        "\n".join(
            [
                HEADER,
                "2022/09/01 00:10,010,A,020,B,20,US Dollar,10,Euro,ACH,0",
                "2022/09/02 00:10,010,A,010,A,5,Euro,5,Euro,ACH,0",
                "2022/09/12 00:10,010,A,020,B,5,Euro,5,Euro,ACH,1",
            ]
        )
    )
    txns = load_transactions(path, END)
    assert txns["src"].to_list() == ["010:A", "010:A"]
    assert txns["usd"].to_list() == [20.0, 10.0]
    legs = to_legs(txns)  # the self-transfer is dropped
    assert legs.select("account_id", "inbound").rows() == [
        ("010:A", False),
        ("020:B", True),
    ]


def test_r1_needs_enough_cash_deposits_in_band() -> None:
    cfg = {"window_days": 7, "min_count": 3, "low_usd": 8000, "high_usd": 10000}
    deposits = [leg(d, 9000, True, fmt="Cash") for d in (0, 1)]
    at_limit = leg(2, 10000, True, fmt="Cash")  # reportable, so not structuring
    assert rules.r1_structuring(pl.DataFrame([*deposits, at_limit]), cfg).is_empty()
    third = leg(2, 8000, True, fmt="Cash")
    assert not rules.r1_structuring(pl.DataFrame([*deposits, third]), cfg).is_empty()


def test_r2_compares_outbound_with_inbound_for_one_format() -> None:
    cfg = {
        "window_days": 3,
        "payment_format": "ACH",
        "min_inbound_usd": 5000,
        "min_outbound_share": 0.7,
    }
    inbound = leg(0, 10000, True)
    assert not rules.r2_rapid_movement(
        pl.DataFrame([inbound, leg(1, 7000, False)]), cfg
    ).is_empty()
    for other in (leg(1, 6900, False), leg(1, 7000, False, fmt="Wire")):
        # A window that starts after the inbound leg has no inbound money either.
        assert rules.r2_rapid_movement(pl.DataFrame([inbound, other]), cfg).is_empty()


def test_r3_counts_distinct_counterparties_per_direction() -> None:
    cfg = {"window_days": 5, "min_counterparties": 3}
    mixed = [leg(0, 1, True, "p"), leg(0, 1, True, "q"), leg(0, 1, False, "r")]
    assert rules.r3_fan_in_out(pl.DataFrame(mixed), cfg).is_empty()
    fan_in = [*mixed, leg(1, 1, True, "s")]
    frame = pl.DataFrame(fan_in).sort("ts")
    assert not rules.r3_fan_in_out(frame, cfg).is_empty()


def test_r4_prorates_declared_volume() -> None:
    cfg = {"window_days": 7, "min_ratio": 3.0, "min_volume_usd": 100, "min_txns": 1}
    legs = pl.DataFrame([leg(0, 800, True)])
    for declared, fires in ((1000.0, True), (2000.0, False)):
        customer = pl.DataFrame(
            {"account_id": ["a"], "declared_monthly_usd": [declared]}
        )
        flags = rules.r4_profile_mismatch(legs, customer, cfg)
        assert flags.is_empty() is not fires


def test_overlapping_windows_merge_and_ids_are_stable() -> None:
    def flag(start: int, end: int) -> tuple[str, str, datetime, datetime]:
        return ("a", "R1", DAY + timedelta(days=start), DAY + timedelta(days=end))

    flags = pl.DataFrame(
        [flag(-1, 2), flag(1, 4), flag(6, 12)], schema=rules.FLAG_COLUMNS, orient="row"
    )
    alerts = rules.merge_flags(flags, DAY, END)
    assert alerts.select("window_start", "window_end").rows() == [
        (DAY, DAY + timedelta(days=4)),
        (DAY + timedelta(days=6), END),
    ]
    again = rules.merge_flags(flags.reverse(), DAY, END)
    assert alerts["alert_id"].to_list() == again["alert_id"].to_list()


def test_labels_need_laundering_by_the_account_inside_the_window() -> None:
    alerts = pl.DataFrame(
        {
            "alert_id": ["hit", "late", "other"],
            "account_id": ["a", "a", "b"],
            "rule": ["R1"] * 3,
            "window_start": [DAY, DAY + timedelta(days=5), DAY],
            "window_end": [DAY + timedelta(days=3), END, END],
        }
    )
    laundering = pl.DataFrame(
        {
            "txn_id": [1, 2, 3],
            "ts": [DAY + timedelta(days=1)] * 3,
            "src": ["a", "a", "a"],
            "dst": ["z", "z", "z"],
            "typology": ["unknown", "unknown", "cycle"],
        }
    )
    labels = label_alerts(alerts, laundering)
    assert labels["true_positive"].to_list() == [True, False, False]
    assert labels["true_typology"].to_list() == ["cycle", None, None]


def test_pattern_names_keep_their_hyphen(tmp_path: Path) -> None:
    path = tmp_path / "p.txt"
    row = "2022/09/01 00:06,021,A,012,B,28.5,Euro,28.5,Euro,ACH,1"
    path.write_text(
        f"BEGIN LAUNDERING ATTEMPT - FAN-OUT:  Max 16-degree Fan-Out\n{row}\n"
        "END LAUNDERING ATTEMPT - FAN-OUT\n"
    )
    assert load_patterns(path).rows() == [
        ("2022/09/01 00:06", "021:A", "012:B", 28.5, "fan-out")
    ]


def labelled(n: int = 400) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "alert_id": [f"A{i:04}" for i in range(n)],
            "account_id": [f"acct{i // 2}" for i in range(n)],  # two alerts each
            "rule": [("R1", "R2", "R3")[i % 3] for i in range(n)],
            "true_positive": [i % 5 == 0 for i in range(n)],
            "confirmed_match": [i % 4 == 0 for i in range(n)],
        }
    )


def test_splits_are_sized_account_disjoint_and_deterministic() -> None:
    out = splits.assign_splits(labelled(), SYNTHETIC)
    for name in ("dev", "eval"):
        part = out.filter(pl.col("split") == name)
        assert part.height == SYNTHETIC["splits"][name]["size"]  # type: ignore[index]
        assert part["true_positive"].sum() == SYNTHETIC["splits"][name]["positives"]  # type: ignore[index]
    per_account = out.filter(pl.col("split") != "held_out").group_by("account_id")
    assert per_account.agg(pl.col("split").n_unique())["split"].max() == 1
    again = splits.assign_splits(labelled().reverse(), SYNTHETIC).sort("alert_id")
    assert again["split"].to_list() == out["split"].to_list()


def test_dev_has_the_usual_share_of_confirmed_matches() -> None:
    out = splits.assign_splits(labelled(), SYNTHETIC)
    caught = out.filter((pl.col("split") == "dev") & pl.col("true_positive"))
    assert caught["confirmed_match"].sum() == 2  # a quarter of 8


def test_changing_dev_leaves_eval_alone() -> None:
    other = {**SYNTHETIC["splits"], "dev": {"size": 6, "positives": 2}}  # type: ignore[dict-item]
    ids = [
        splits.assign_splits(labelled(), config)
        .filter(pl.col("split") == "eval")["alert_id"]
        .to_list()
        for config in (SYNTHETIC, {**SYNTHETIC, "splits": other})
    ]
    assert ids[0] == ids[1]


def test_weights_restore_the_population() -> None:
    out = splits.assign_splits(labelled(), SYNTHETIC)
    evaluated = out.filter(pl.col("split") == "eval")
    assert evaluated["weight"].sum() == pytest.approx(out.height)


def test_frozen_eval_split_cannot_change_by_accident(tmp_path: Path) -> None:
    path = tmp_path / "splits.json"
    splits.freeze({"eval_sha256": "a" * 64}, path, refreeze=False)
    with pytest.raises(SystemExit, match="eval split changed"):
        splits.freeze({"eval_sha256": "b" * 64}, path, refreeze=False)
    splits.freeze({"eval_sha256": "b" * 64}, path, refreeze=True)
    assert json.loads(path.read_text())["eval_sha256"] == "b" * 64


def test_sdn_parsing(tmp_path: Path) -> None:
    path = tmp_path / "sdn.csv"
    blank = ",".join(["-0- "] * 7)
    path.write_text(
        f'1,"DOE, Testy Q.","individual","SDGT",{blank},'
        '"DOB 10 Dec 1948; POB Sampletown, Egypt; nationality Jordan; more."\n'
        f'2,"SOME SHIP","vessel","SDGT",{blank},"-0- "\n'
    )
    assert sanctions.parse_sdn(path).rows() == [
        (1, "Testy Q. Doe", "SDGT", date(1948, 12, 10), "Jordan")
    ]


def test_name_variants_always_differ() -> None:
    rng = layer_rng(1, "test")
    for name in ("Testy Doe", "Bb Cd", "Khalid Example"):
        assert sanctions.vary_name(name, rng) != name


def people(n: int = 300) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "account_id": [f"a{i:03}" for i in range(n)],
            "name": [f"Person{i}" for i in range(n)],
            "customer_type": ["individual"] * n,
            "dob": [date(1980, 1, 1)] * n,
            "nationality": ["France"] * n,
            "country": ["France"] * n,
            "city": ["Paris"] * n,
            "occupation_or_industry": ["lawyer"] * n,
            "involved": [i % 2 == 0 for i in range(n)],
        }
    )


def test_screening_signals_can_be_told_apart() -> None:
    listed = pl.DataFrame(
        {
            "sdn_id": [7, 8],
            "name": ["Testy Doe", "Sample Person"],
            "program": ["X", "X"],
            "dob": [date(1950, 1, 1), date(1980, 2, 1)],
            "country": ["Jordan", "Egypt"],
        }
    )
    config = {
        "seed": 1,
        "signals": {
            "sanctions_genuine": {"involved": 0.3, "clean": 0.0},
            "sanctions_near_match": {"involved": 0.3, "clean": 0.3},
            "media_true_hit": {"involved": 1.0, "clean": 1.0},
            "media_collision": {"involved": 1.0, "clean": 1.0},
        },
        "media_irrelevant_items": 5,
    }
    alerted = {f"a{i:03}" for i in range(200)}
    out = sanctions.add_sanctions_signals(people(), listed, alerted, config)
    genuine = out.filter("sanctions_genuine")
    near = out.filter("sanctions_near_match")
    assert genuine.height and near.height
    assert genuine["involved"].all()
    assert set(genuine["nationality"]) <= {"Jordan", "Egypt"}
    assert set(near["dob"]) == {date(1980, 1, 1)}
    assert set(near["sdn_id"]) == {7}  # 8 is too close in age to be ruled out
    assert (
        out.filter(~pl.col("account_id").is_in(sorted(alerted)))["sdn_id"]
        .is_null()
        .all()
    )

    items, links = build_media(out, alerted, config)
    assert set(links["account_id"]) == alerted
    by_kind = links.join(items, on="media_id").with_columns(
        pl.col("body").str.contains("Paris").alias("same_city")
    )
    assert by_kind.filter(pl.col("kind") == "true_hit")["same_city"].all()
    assert not by_kind.filter(pl.col("kind") == "collision")["same_city"].any()


def test_invented_listed_people_never_reuse_a_real_entry() -> None:
    real = pl.DataFrame(
        [(5, "Testy Doe", "SDGT", None, None)],
        schema={
            "sdn_id": pl.Int64,
            "name": pl.String,
            "program": pl.String,
            "dob": pl.Date,
            "country": pl.String,
        },
        orient="row",
    )
    out = sanctions.invent_listed(real, {"seed": 1, "invented_listed_people": 50})
    assert out.height == out["name"].n_unique() == 50
    assert "Testy Doe" not in set(out["name"])
    assert out["sdn_id"].to_list() == list(range(6, 56))
    assert out.null_count().sum_horizontal().item() == 0
