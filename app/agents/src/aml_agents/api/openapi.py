"""`make openapi`: write the API's OpenAPI schema for the screen's generated client."""

import json

from aml_agents.api.app import create_app
from aml_agents.data.common import REPO_ROOT

SCHEMA = REPO_ROOT / "app" / "web" / "src" / "api" / "openapi.json"


def schema_text() -> str:
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    SCHEMA.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA.write_text(schema_text())
    print(f"wrote {SCHEMA.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
