"""Sanctions list and customers who resemble a listed person (spec 10).

The list is the real OFAC SDN list plus invented entries. Customers are only ever
matched to invented entries, so no synthetic case is about a real person
(constitution §6).
"""

import csv
import re
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
from faker import Faker

from aml_agents.data.common import Config, layer_rng
from aml_agents.data.customers import CITIES

SDN_URL = "https://www.treasury.gov/ofac/downloads/sdn.csv"
DOB = re.compile(r"\bDOB (\d{2} [A-Z][a-z]{2} \d{4})")
NATIONALITY = re.compile(r"\b(?:nationality|citizen) ([A-Z][A-Za-z ]+)")
BIRTHPLACE = re.compile(r"\bPOB ([^;]+)")
LISTED_LOCALES = ["en_IN", "tr_TR", "id_ID", "es_CO", "pt_BR", "en_GB"]
# Common transliteration and typing variants.
VARIANTS = [
    ("ou", "u"),
    ("kh", "h"),
    ("ph", "f"),
    ("ee", "i"),
    ("y", "i"),
    ("q", "k"),
    ("v", "w"),
    ("ss", "s"),
    ("ll", "l"),
    ("mm", "m"),
    ("e", "a"),
    ("o", "u"),
]


def ensure_sdn(path: Path) -> None:
    if not path.exists():
        partial = path.with_suffix(".part")
        urllib.request.urlretrieve(SDN_URL, partial)
        partial.rename(path)


def parse_sdn(path: Path) -> pl.DataFrame:
    """Listed individuals: sdn_id, name ("First Last"), program, dob, country."""
    rows: list[tuple[int, str, str, date | None, str | None]] = []
    with path.open(newline="", encoding="latin-1") as f:
        for r in csv.reader(f):
            if len(r) < 12 or r[2].strip() != "individual":
                continue
            last, _, first = r[1].partition(",")
            name = " ".join(f"{first} {last.title()}".split())
            dob = DOB.search(r[11])
            country = NATIONALITY.search(r[11])
            place = BIRTHPLACE.search(r[11])
            rows.append(
                (
                    int(r[0]),
                    name,
                    r[3].strip(),
                    datetime.strptime(dob.group(1), "%d %b %Y").date() if dob else None,
                    country.group(1).strip()
                    if country
                    else place.group(1).split(",")[-1].strip(" .")
                    if place
                    else None,
                )
            )
    return pl.DataFrame(
        rows,
        schema={
            "sdn_id": pl.Int64,
            "name": pl.String,
            "program": pl.String,
            "dob": pl.Date,
            "country": pl.String,
        },
        orient="row",
    ).sort("sdn_id")


def invent_listed(sdn: pl.DataFrame, config: Config) -> pl.DataFrame:
    """Invented entries in the same format. Ids continue after the real ones."""
    seed = int(config["seed"])
    rng = layer_rng(seed, "listed")
    fakers = [Faker(locale) for locale in LISTED_LOCALES]
    for fake in fakers:
        fake.seed_instance(seed + 2)
    taken = set(sdn["name"])
    programs = sdn["program"].unique().sort().to_list()
    countries = sorted(CITIES)
    last_id = sdn["sdn_id"].max()
    assert isinstance(last_id, int)
    rows: list[tuple[int, str, str, date, str]] = []
    while len(rows) < int(config["invented_listed_people"]):
        fake = fakers[int(rng.integers(len(fakers)))]
        name = f"{fake.first_name()} {fake.first_name()} {fake.last_name()}"
        if name in taken:
            continue
        taken.add(name)
        born = date(1945, 1, 1) + timedelta(days=int(rng.integers(0, 50 * 365)))
        program = programs[int(rng.integers(len(programs)))]
        country = countries[int(rng.integers(len(countries)))]
        rows.append((last_id + 1 + len(rows), name, program, born, country))
    return pl.DataFrame(rows, schema=sdn.schema, orient="row")


def vary_name(name: str, rng: np.random.Generator) -> str:
    """A near-match: one spelling variant, or two swapped letters if none applies."""
    options = [(a, b) for a, b in VARIANTS if a in name[1:]]
    if options:
        a, b = options[int(rng.integers(len(options)))]
        return name[0] + name[1:].replace(a, b, 1)
    i = int(rng.integers(1, len(name) - 1))
    return name[:i] + name[i + 1] + name[i] + name[i + 2 :]


def add_sanctions_signals(
    customers: pl.DataFrame, invented: pl.DataFrame, alerted: set[str], config: Config
) -> pl.DataFrame:
    """Rename some alerted individuals after an invented listed person.

    Genuine matches also share the date of birth and nationality. Near-matches share
    neither. Adds truth columns `sanctions_genuine`, `sanctions_near_match`, `sdn_id`.
    """
    rng = layer_rng(int(config["seed"]), "sanctions")
    p_genuine = config["signals"]["sanctions_genuine"]
    p_near = config["signals"]["sanctions_near_match"]
    listed = invented.rows(named=True)
    updates: list[tuple[str, str, date, str, bool, bool, int]] = []
    people = customers.filter(
        (pl.col("customer_type") == "individual")
        & pl.col("account_id").is_in(sorted(alerted))
    ).select("account_id", "dob", "nationality", "involved")
    for account_id, dob, nationality, involved in people.iter_rows():
        key = "involved" if involved else "clean"
        draw = rng.random()
        genuine = draw < p_genuine[key]
        near = not genuine and draw < p_genuine[key] + p_near[key]
        if not (genuine or near):
            continue
        person = listed[int(rng.integers(len(listed)))]
        while near and (
            person["country"] == nationality
            or abs((person["dob"] - dob).days) < 3 * 365
        ):
            person = listed[int(rng.integers(len(listed)))]
        name = person["name"]
        if rng.random() < 0.5:
            name = vary_name(name, rng)
        updates.append(
            (
                account_id,
                name,
                person["dob"] if genuine else dob,
                person["country"] if genuine else nationality,
                genuine,
                near,
                person["sdn_id"],
            )
        )
    changes = pl.DataFrame(
        updates,
        schema={
            "account_id": pl.String,
            "new_name": pl.String,
            "new_dob": pl.Date,
            "new_nationality": pl.String,
            "sanctions_genuine": pl.Boolean,
            "sanctions_near_match": pl.Boolean,
            "sdn_id": pl.Int64,
        },
        orient="row",
    )
    return (
        customers.join(changes, on="account_id", how="left", maintain_order="left")
        .with_columns(
            pl.coalesce("new_name", "name").alias("name"),
            pl.coalesce("new_dob", "dob").alias("dob"),
            pl.coalesce("new_nationality", "nationality").alias("nationality"),
            pl.col("sanctions_genuine", "sanctions_near_match").fill_null(False),
        )
        .drop("new_name", "new_dob", "new_nationality")
    )
