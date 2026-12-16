"""Postgres schema and bulk load (spec 10).

`public` holds what a bank's systems would know. `truth` holds labels, signal flags and
splits; the agents' role, `aml_agent`, cannot read it.
"""

import os

import polars as pl
import psycopg
from psycopg import sql

AGENT_ROLE = "aml_agent"
CHUNK = 500_000

SCHEMA = """
DROP SCHEMA IF EXISTS truth CASCADE;
DROP TABLE IF EXISTS media_items, sanctions_list, alerts, transactions, accounts,
  customers CASCADE;

CREATE TABLE customers (
  customer_id text PRIMARY KEY,
  name text NOT NULL,
  customer_type text NOT NULL CHECK (customer_type IN ('individual', 'business')),
  dob date,
  nationality text NOT NULL,
  country text NOT NULL,
  city text NOT NULL,
  occupation_or_industry text NOT NULL,
  declared_monthly_usd numeric(20, 2) NOT NULL,
  onboarded date NOT NULL,
  risk_rating text NOT NULL CHECK (risk_rating IN ('low', 'medium', 'high'))
);
CREATE TABLE accounts (
  account_id text PRIMARY KEY,
  customer_id text NOT NULL REFERENCES customers,
  currency text NOT NULL
);
CREATE TABLE transactions (
  txn_id bigint NOT NULL,
  ts timestamp NOT NULL,
  src text NOT NULL,
  dst text NOT NULL,
  amount_paid numeric(24, 6) NOT NULL,
  currency_paid text NOT NULL,
  amount_received numeric(24, 6) NOT NULL,
  currency_received text NOT NULL,
  usd numeric(20, 2) NOT NULL,
  payment_format text NOT NULL
);
CREATE TABLE alerts (
  alert_id text PRIMARY KEY,
  account_id text NOT NULL REFERENCES accounts,
  rule text NOT NULL,
  window_start timestamp NOT NULL,
  window_end timestamp NOT NULL
);
CREATE TABLE sanctions_list (
  sdn_id bigint PRIMARY KEY,
  name text NOT NULL,
  program text NOT NULL,
  dob date,
  country text
);
CREATE TABLE media_items (
  media_id bigint PRIMARY KEY,
  published date NOT NULL,
  headline text NOT NULL,
  body text NOT NULL
);

CREATE SCHEMA truth;
CREATE TABLE truth.laundering_transactions (
  txn_id bigint PRIMARY KEY,
  typology text NOT NULL
);
CREATE TABLE truth.alert_labels (
  alert_id text PRIMARY KEY REFERENCES public.alerts,
  true_positive boolean NOT NULL,
  true_typology text,
  split text NOT NULL CHECK (split IN ('dev', 'eval', 'pool', 'held_out')),
  weight double precision NOT NULL
);
CREATE TABLE truth.customer_signals (
  account_id text PRIMARY KEY REFERENCES public.accounts,
  involved boolean NOT NULL,
  kyc_mismatch boolean NOT NULL,
  sanctions_genuine boolean NOT NULL,
  sanctions_near_match boolean NOT NULL,
  sdn_id bigint,
  media_true_hit boolean NOT NULL,
  media_collision boolean NOT NULL
);
CREATE TABLE truth.media_links (
  media_id bigint PRIMARY KEY REFERENCES public.media_items,
  account_id text NOT NULL,
  kind text NOT NULL
);
"""

INDEXES = """
ALTER TABLE transactions ADD PRIMARY KEY (txn_id);
CREATE INDEX transactions_src_ts ON transactions (src, ts);
CREATE INDEX transactions_dst_ts ON transactions (dst, ts);
CREATE INDEX transactions_ach_src ON transactions (src, ts)
  WHERE payment_format = 'ACH';
CREATE INDEX transactions_ach_dst ON transactions (dst, ts)
  WHERE payment_format = 'ACH';
CREATE INDEX alerts_account ON alerts (account_id);
ANALYZE;
"""


def admin_dsn() -> str:
    env = os.environ
    user = env.get("POSTGRES_USER", "aml")
    password = env.get("POSTGRES_PASSWORD", "aml-dev-only")
    port = env.get("POSTGRES_PORT", "5433")
    name = env.get("POSTGRES_DB", "aml")
    default = f"postgresql://{user}:{password}@localhost:{port}/{name}"
    return env.get("DATABASE_URL", default)


def agent_password() -> str:
    return os.environ.get("AML_AGENT_PASSWORD", "aml-agent-dev-only")


def _copy(conn: psycopg.Connection, table: str, df: pl.DataFrame) -> None:
    statement = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv)").format(
        sql.Identifier(*table.split(".")),
        sql.SQL(", ").join(map(sql.Identifier, df.columns)),
    )
    with conn.cursor().copy(statement) as copy:
        for chunk in df.iter_slices(CHUNK):
            copy.write(chunk.write_csv(include_header=False))


def _grant_agent(conn: psycopg.Connection) -> None:
    role = sql.Identifier(AGENT_ROLE)
    exists = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", (AGENT_ROLE,)
    ).fetchone()
    if not exists:
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
    conn.execute(
        sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(agent_password()))
    )
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
    conn.execute(
        sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(role)
    )


def load(tables: dict[str, pl.DataFrame], dsn: str) -> None:
    """Recreate the schema and load every table, in one transaction."""
    with psycopg.connect(dsn) as conn:
        conn.execute(SCHEMA)
        for name, df in tables.items():
            _copy(conn, name, df)
        conn.execute(INDEXES)
        _grant_agent(conn)
