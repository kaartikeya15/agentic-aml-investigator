"""Synthetic KYC: one customer profile per account (spec 10)."""

from datetime import date

import numpy as np
import polars as pl
from faker import Faker

from aml_agents.data.common import Config, layer_rng

# currency -> [(country, Faker locale with Latin-script names)]
COUNTRIES: dict[str, list[tuple[str, str]]] = {
    "US Dollar": [("United States", "en_US")],
    "Bitcoin": [("United States", "en_US")],
    "Euro": [
        ("Germany", "de_DE"),
        ("France", "fr_FR"),
        ("Italy", "it_IT"),
        ("Spain", "es_ES"),
    ],
    "UK Pound": [("United Kingdom", "en_GB")],
    "Canadian Dollar": [("Canada", "en_CA")],
    "Australian Dollar": [("Australia", "en_AU")],
    "Swiss Franc": [("Switzerland", "de_CH")],
    "Brazil Real": [("Brazil", "pt_BR")],
    "Mexican Peso": [("Mexico", "es_MX")],
    "Rupee": [("India", "en_IN")],
    # Faker has no Latin-script names for these, so they use the en_US pool.
    "Yuan": [("China", "en_US")],
    "Yen": [("Japan", "en_US")],
    "Ruble": [("Russia", "en_US")],
    "Shekel": [("Israel", "en_US")],
    "Saudi Riyal": [("Saudi Arabia", "en_US")],
}
CITIES: dict[str, list[str]] = {
    "United States": ["New York", "Chicago", "Houston", "Miami", "Seattle"],
    "Germany": ["Berlin", "Hamburg", "Munich", "Cologne"],
    "France": ["Paris", "Lyon", "Marseille", "Lille"],
    "Italy": ["Rome", "Milan", "Naples", "Turin"],
    "Spain": ["Madrid", "Barcelona", "Valencia", "Seville"],
    "United Kingdom": ["London", "Manchester", "Leeds", "Glasgow"],
    "Canada": ["Toronto", "Montreal", "Vancouver", "Calgary"],
    "Australia": ["Sydney", "Melbourne", "Brisbane", "Perth"],
    "Switzerland": ["Zurich", "Geneva", "Basel", "Bern"],
    "Brazil": ["Sao Paulo", "Rio de Janeiro", "Salvador", "Curitiba"],
    "Mexico": ["Mexico City", "Guadalajara", "Monterrey", "Puebla"],
    "India": ["Mumbai", "Delhi", "Bengaluru", "Chennai"],
    "China": ["Shanghai", "Beijing", "Shenzhen", "Chengdu"],
    "Japan": ["Tokyo", "Osaka", "Nagoya", "Fukuoka"],
    "Russia": ["Moscow", "Saint Petersburg", "Kazan", "Samara"],
    "Israel": ["Tel Aviv", "Jerusalem", "Haifa", "Ashdod"],
    "Saudi Arabia": ["Riyadh", "Jeddah", "Dammam", "Medina"],
}
OCCUPATIONS = [
    "software engineer",
    "physician",
    "accountant",
    "sales manager",
    "lawyer",
    "architect",
    "consultant",
    "property manager",
]
LOW_INCOME_OCCUPATIONS = ["student", "retired", "unemployed", "part-time cashier"]
INDUSTRIES = [
    "wholesale trade",
    "logistics",
    "manufacturing",
    "software services",
    "construction",
    "food distribution",
    "medical supplies",
    "retail",
]
VAGUE_INDUSTRIES = ["general trading", "business consulting", "holding company"]
POOL_SIZE = 1500
MIN_DECLARED_USD = 500.0


def _name_pools(seed: int) -> dict[str, dict[str, list[str]]]:
    pools: dict[str, dict[str, list[str]]] = {}
    for locale in sorted({loc for opts in COUNTRIES.values() for _, loc in opts}):
        fake = Faker(locale)
        fake.seed_instance(seed)
        pools[locale] = {
            "first": [fake.first_name() for _ in range(POOL_SIZE)],
            "last": [fake.last_name() for _ in range(POOL_SIZE)],
            "company": [fake.company() for _ in range(POOL_SIZE)],
        }
    return pools


def build_customers(accounts: pl.DataFrame, config: Config) -> pl.DataFrame:
    """Profiles for `accounts` (from `account_summary`), in the same order.

    The `kyc_mismatch` column is ground truth and must only be stored under `truth`.
    """
    seed = int(config["seed"])
    rng = layer_rng(seed, "kyc")
    pools = _name_pools(seed)
    n = accounts.height
    involved = accounts["involved"].to_numpy()
    volume = accounts["actual_monthly_usd"].to_numpy()

    p = config["signals"]["kyc_mismatch"]
    mismatch = rng.random(n) < np.where(involved, p["involved"], p["clean"])
    # Half of the mismatches understate volume; the rest have an occupation or industry
    # that doesn't fit the activity.
    understated = mismatch & (rng.random(n) < 0.5)
    odd_job = mismatch & ~understated

    # Larger accounts are more often businesses. This looks at volume, not at labels.
    p_business = np.clip(0.15 + 0.12 * (np.log10(volume + 1) - 3), 0.1, 0.8)
    business = rng.random(n) < p_business
    noise = rng.lognormal(mean=0.1, sigma=0.35, size=n)
    factor = np.where(understated, rng.uniform(0.05, 0.3, n), noise)
    declared = np.maximum(MIN_DECLARED_USD, np.round(volume * factor, -2))

    pick = rng.random((n, 5))
    age_days = rng.integers(21 * 365, 80 * 365, n)
    tenure_days = rng.integers(30, 12 * 365, n)
    rating = rng.choice(["low", "medium", "high"], size=n, p=[0.7, 0.24, 0.06])
    reference = date(2022, 9, 1).toordinal()
    # A tenth of customers live outside their country of nationality.
    foreign = rng.random(n) < 0.1
    all_countries = sorted(CITIES)
    other_country = rng.integers(0, len(all_countries), n)

    def choose(options: list[str], u: float) -> str:
        return options[int(u * len(options))]

    rows = []
    for i, currency in enumerate(accounts["currency"].to_list()):
        options = COUNTRIES[currency]
        country, locale = options[int(pick[i, 0] * len(options))]
        pool = pools[locale]
        if business[i]:
            name = choose(pool["company"], pick[i, 1])
            activity = VAGUE_INDUSTRIES if odd_job[i] else INDUSTRIES
        else:
            first, last = (
                choose(pool["first"], pick[i, 1]),
                choose(pool["last"], pick[i, 2]),
            )
            name = f"{first} {last}"
            activity = LOW_INCOME_OCCUPATIONS if odd_job[i] else OCCUPATIONS
        rows.append(
            (
                name,
                "business" if business[i] else "individual",
                None if business[i] else date.fromordinal(reference - int(age_days[i])),
                all_countries[other_country[i]] if foreign[i] else country,
                country,
                choose(CITIES[country], pick[i, 3]),
                choose(activity, pick[i, 4]),
                date.fromordinal(reference - int(tenure_days[i])),
            )
        )
    profile = pl.DataFrame(
        rows,
        schema={
            "name": pl.String,
            "customer_type": pl.String,
            "dob": pl.Date,
            "nationality": pl.String,
            "country": pl.String,
            "city": pl.String,
            "occupation_or_industry": pl.String,
            "onboarded": pl.Date,
        },
        orient="row",
    )
    return pl.concat(
        [accounts.select("account_id", "currency", "involved"), profile],
        how="horizontal",
    ).with_columns(
        pl.format("C{}", pl.int_range(n).cast(pl.String).str.zfill(6)).alias(
            "customer_id"
        ),
        pl.Series("declared_monthly_usd", declared),
        pl.Series("risk_rating", rating.tolist()),
        pl.Series("kyc_mismatch", mismatch),
    )
