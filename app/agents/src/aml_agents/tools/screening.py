"""Sanctions and adverse-media tools for `screening`.

The tools find candidates. For news, the LLM then reads what each item says, and the
verdict functions here compare it with the customer.
"""

import unicodedata
from dataclasses import dataclass
from typing import Any

from rapidfuzz import fuzz, process

from aml_agents.schemas import Evidence, NewsReading, Verdict
from aml_agents.tools.base import Alert, Connection, EvidenceLog

SANCTIONS_CUTOFF = 88
MEDIA_CUTOFF = 92
# Letters that Unicode decomposition doesn't reduce to ASCII.
LETTERS = str.maketrans(
    {"\u0131": "i", "ø": "o", "ł": "l", "đ": "d", "ß": "ss", "æ": "ae"}
)


def normalize(text: str) -> str:
    """Lower case, no accents, punctuation as spaces."""
    plain = unicodedata.normalize("NFKD", text.lower().translate(LETTERS))
    kept = (c if c.isalnum() else " " for c in plain if not unicodedata.combining(c))
    return " ".join("".join(kept).split())


@dataclass(frozen=True)
class ScreeningIndex:
    """The lists, loaded once per process."""

    listed: list[dict[str, Any]]
    listed_names: list[str]
    media: list[dict[str, Any]]
    media_text: list[str]

    @classmethod
    def load(cls, conn: Connection) -> "ScreeningIndex":
        listed = conn.execute("SELECT * FROM sanctions_list ORDER BY sdn_id").fetchall()
        media = conn.execute("SELECT * FROM media_items ORDER BY media_id").fetchall()
        return cls(
            listed,
            [normalize(r["name"]) for r in listed],
            media,
            [normalize(f"{r['headline']} {r['body']}") for r in media],
        )


def identity(conn: Connection, alert: Alert, log: EvidenceLog) -> Evidence:
    """Who the customer is. Only screening and the SAR writer see this."""
    row = conn.execute(
        "SELECT customer_id, name, customer_type, dob, nationality, country, city, "
        "occupation_or_industry, account_id FROM customers "
        "JOIN accounts USING (customer_id) WHERE account_id = %s",
        (alert.account_id,),
    ).fetchone()
    assert row is not None
    born = row["dob"]
    row["age"] = None if born is None else (alert.window_end.date() - born).days // 365
    ref = {"table": "customers", "ids": [row.pop("customer_id")]}
    return log.add("identity", "identity", ref, row)


def sanctions_match(
    who: dict[str, Any], index: ScreeningIndex, log: EvidenceLog, k: int = 5
) -> Evidence:
    """Listed people with a similar name. The list only holds individuals."""
    hits = (
        process.extract(
            normalize(who["name"]),
            index.listed_names,
            scorer=fuzz.token_sort_ratio,
            score_cutoff=SANCTIONS_CUTOFF,
            limit=k,
        )
        if who["customer_type"] == "individual"
        else []
    )
    found = [(index.listed[i], score) for _, score, i in hits]
    return log.add(
        "sanctions",
        "sanctions_match",
        {"table": "sanctions_list", "ids": [r["sdn_id"] for r, _ in found]},
        {
            "candidate_count": len(found),
            "candidates": [
                {
                    "listed_name": r["name"],
                    "program": r["program"],
                    "name_score": round(score, 1),
                    "listed_dob": r["dob"],
                    "dob_match": None if r["dob"] is None else r["dob"] == who["dob"],
                    "listed_country": r["country"],
                    "country_match": None
                    if r["country"] is None
                    else r["country"] == who["nationality"],
                }
                for r, score in found
            ],
        },
    )


def media_search(
    who: dict[str, Any], index: ScreeningIndex, log: EvidenceLog, k: int = 5
) -> Evidence:
    """News items that mention the customer's name, or something very close to it."""
    hits = process.extract(
        normalize(who["name"]),
        index.media_text,
        scorer=fuzz.partial_ratio,
        score_cutoff=MEDIA_CUTOFF,
        limit=k,
    )
    found = [(index.media[i], score) for _, score, i in hits]
    return log.add(
        "media",
        "media_search",
        {"table": "media_items", "ids": [r["media_id"] for r, _ in found]},
        {
            "item_count": len(found),
            "items": [
                {
                    "headline": r["headline"],
                    "published_date": r["published"],
                    "text": r["body"],
                    "name_score": round(score, 1),
                }
                for r, score in found
            ],
        },
    )


def sanctions_verdict(candidate: dict[str, Any]) -> Verdict:
    """Date of birth and nationality decide; a similar name alone never does."""
    if candidate["dob_match"] is False:
        return "different"
    if candidate["dob_match"] and candidate["country_match"]:
        return "same"
    return "unclear"


def news_verdict(who: dict[str, Any], item: NewsReading) -> Verdict:
    """Compare what the item says with the customer's record.

    Any difference rules the item out. Without a city there is too little to go on.
    """
    city = None
    if item.city_in_item:
        city = normalize(item.city_in_item) == normalize(who["city"])
    age = None
    if item.age_in_item is not None and who["age"] is not None:
        # News can be a few years old, and a customer is never younger than in it.
        age = -1 <= who["age"] - item.age_in_item <= 4
    activity = item.same_activity if item.activity_in_item else None
    if not item.same_name or False in (city, age, activity):
        return "different"
    return "same" if city else "unclear"


def run_all(
    conn: Connection, alert: Alert, index: ScreeningIndex, log: EvidenceLog
) -> None:
    who = identity(conn, alert, log).value
    sanctions_match(who, index, log)
    media_search(who, index, log)
