"""Synthetic adverse-media corpus, generated from templates (spec 10)."""

from datetime import date, timedelta

import numpy as np
import polars as pl
from faker import Faker

from aml_agents.data.common import Config, layer_rng
from aml_agents.data.customers import CITIES, INDUSTRIES, OCCUPATIONS

ADVERSE = [
    (
        "{name} named in money laundering probe",
        "Investigators in {city} are examining payments linked to {who}. Prosecutors "
        "allege funds were moved through several accounts to hide their origin.",
    ),
    (
        "Fraud charges filed against {name}",
        "{who} was charged in {city} over an alleged invoice fraud scheme. Court "
        "papers describe transfers to a network of related accounts.",
    ),
    (
        "{name} under investigation for tax evasion",
        "Tax authorities searched premises in {city} connected to {who}. The case "
        "concerns income allegedly concealed over several years.",
    ),
]
NEUTRAL = [
    (
        "{name} speaks at regional business forum",
        "{who} joined a panel in {city} on hiring and growth in the local economy.",
    ),
    (
        "{name} supports community fundraiser",
        "A charity event in {city} drew a record crowd, with support from {who}.",
    ),
    (
        "{name} announces new premises",
        "{who} confirmed plans to open a larger site in {city} next year.",
    ),
]
NEWS_END = date(2022, 8, 31)


def _describe(name: str, business: bool, activity: str, age: int | None) -> str:
    if business:
        return f"{name} (company, {activity})"
    return f"{name} ({age}, {activity})"


def build_media(
    customers: pl.DataFrame, alerted: set[str], config: Config
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Returns (media items, truth links of item -> account and kind)."""
    seed = int(config["seed"])
    rng = layer_rng(seed, "media")
    signals = config["signals"]
    items: list[tuple[date, str, str, str | None, str | None]] = []

    def pick(options: list[str]) -> str:
        return options[int(rng.integers(len(options)))]

    def add(
        templates: list[tuple[str, str]],
        name: str,
        who: str,
        city: str,
        account_id: str | None,
        kind: str | None,
    ) -> None:
        headline, body = templates[int(rng.integers(len(templates)))]
        published = NEWS_END - timedelta(days=int(rng.integers(0, 3 * 365)))
        fields = {"name": name, "who": who, "city": city}
        items.append(
            (
                published,
                headline.format(**fields),
                body.format(**fields),
                account_id,
                kind,
            )
        )

    cities = sorted({c for options in CITIES.values() for c in options})
    subjects = customers.filter(pl.col("account_id").is_in(sorted(alerted)))
    for c in subjects.iter_rows(named=True):
        key = "involved" if c["involved"] else "clean"
        business = c["customer_type"] == "business"
        age = None if business else (NEWS_END - c["dob"]).days // 365
        activity = c["occupation_or_industry"]
        draws = rng.random(2)
        if draws[0] < signals["media_true_hit"][key]:
            who = _describe(c["name"], business, activity, age)
            add(ADVERSE, c["name"], who, c["city"], c["account_id"], "true_hit")
        if draws[1] < signals["media_collision"][key]:
            # Same name, but another city, line of work and (for people) age.
            other_age = None if age is None else _other_age(age, rng)
            options = INDUSTRIES if business else OCCUPATIONS
            other = pick([o for o in options if o != activity])
            who = _describe(c["name"], business, other, other_age)
            city = pick([x for x in cities if x not in CITIES[c["country"]]])
            add(ADVERSE, c["name"], who, city, c["account_id"], "collision")

    fake = Faker("en_US")
    fake.seed_instance(seed + 1)
    for _ in range(int(config["media_irrelevant_items"])):
        business = rng.random() < 0.5
        name = fake.company() if business else f"{fake.first_name()} {fake.last_name()}"
        activity = pick(INDUSTRIES if business else OCCUPATIONS)
        who = _describe(name, business, activity, int(rng.integers(21, 80)))
        add(
            ADVERSE if rng.random() < 0.3 else NEUTRAL,
            name,
            who,
            pick(cities),
            None,
            None,
        )

    order = rng.permutation(len(items))  # so ids say nothing about the kind of item
    table = pl.DataFrame(
        [items[i] for i in order],
        schema={
            "published": pl.Date,
            "headline": pl.String,
            "body": pl.String,
            "account_id": pl.String,
            "kind": pl.String,
        },
        orient="row",
    ).with_row_index("media_id", offset=1)
    links = table.select("media_id", "account_id", "kind").drop_nulls()
    return table.select("media_id", "published", "headline", "body"), links


def _other_age(age: int, rng: np.random.Generator) -> int:
    shift = int(rng.integers(12, 25))
    return age - shift if age - shift >= 21 else age + shift
