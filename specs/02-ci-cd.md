# 02 — CI (GitHub Actions)

## Why

Every change is checked automatically, so results come from automation rather than "it
worked on my laptop". Kept deliberately small (constitution §7).

## Principles

- **Fast checks:** under 10 minutes, with no calls to a real model. Tests use a fake
  OpenAI-compatible server and recorded fixtures.
- **Path-filtered:** a change to `app/web` doesn't run the Python jobs, and the reverse.
- **One required check:** the `ci-ok` job, so a skipped job never blocks a merge.
- **Secrets never in code or logs.** CI has no model key, and gitleaks scans every change.

## `ci.yml` (pull requests and pushes to `main`)

| Job | Runs when | Steps |
|---|---|---|
| `changes` | always | Path filters |
| `hygiene` | always | actionlint, gitleaks, a check of every relative link in the Markdown |
| `agents` | `app/agents/**` changed | uv sync → ruff check → ruff format --check → mypy → pytest |
| `web` | `app/web/**` changed | pnpm install → eslint → tsc --noEmit → vitest → next build |
| `ci-ok` | always | Fails if any needed job failed |

Two contract checks run inside `pytest`: the committed OpenAPI schema must match the API
(`test_openapi.py`), and the shared prompt prefixes must be byte-identical (contract §3).

## Dependencies

`dependabot.yml` checks GitHub Actions, uv, npm and Docker weekly, with minor and patch
updates grouped.

## Not built

Image builds to a registry, and separate jobs for the Docker files. `make up` builds the
images locally.
