"""The screen's client is generated from a committed OpenAPI schema: keep it current."""

from aml_agents.api.openapi import SCHEMA, schema_text


def test_committed_schema_matches_the_api() -> None:
    assert SCHEMA.read_text() == schema_text(), "run `make openapi`"
