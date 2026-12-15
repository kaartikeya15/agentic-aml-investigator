# 02 — CI/CD (GitHub Actions)

**Status:** draft

## Why

Every change is checked automatically and images are built reproducibly, so results come
from automation rather than "it worked on my laptop". Kept deliberately small
(constitution §7).

## Principles

- **Fast PR checks:** under 10 minutes, no network calls to LLMs.
  LLM calls in tests go to a fake OpenAI-compatible server or recorded fixtures.
- **Path-filtered:** a change to `app/web` doesn't run Python jobs, and the reverse.
- **One required check:** the `ci-ok` aggregator job, so branch protection keeps working
  when jobs are skipped.
- **Secrets never in code or logs.** The model key is not given to CI. gitleaks runs on every PR.

## Workflows

### CI: `ci.yml` (PRs and pushes to `main`)

| Job | Runs when | Steps |
|---|---|---|
| `changes` | always | Path filters, plus detection of which parts are scaffolded yet |
| `hygiene` | always | actionlint (pinned release), gitleaks, relative-link check over specs and docs |
| `agents` | `app/agents/**` changed | uv sync → ruff check → ruff format --check → mypy → pytest (unit and contract) |
| `web` | `app/web/**` changed | pnpm install → eslint → tsc --noEmit → vitest → next build |
| `contract` | agents, web or specs changed | (1) OpenAPI drift: regenerate the TS client and fail on diff. (2) Prompt-prefix byte stability (contract §3). (3) JSON Schemas exported from Pydantic match the committed copies |
| `infra` | `infra/**` changed | hadolint, shellcheck, yamllint, `docker compose config` |
| `ci-ok` | always | Fails if any needed job failed. This is the only required status check |

### Images: `images.yml` (merge to `main`)

- Build `linux/amd64` images for `api`, `worker` and `web`, and push them to **GHCR**
  (`ghcr.io/<owner>/aml-investigator-<svc>`), tagged `sha-<short>` and `main`.

### Maintenance

- `dependabot.yml`: weekly for GitHub Actions now; uv, npm and Docker once scaffolded.
  Minor and patch updates grouped.

### Stretch (only if time allows)

Trivy scan and SBOM on images, `release.yml` with generated notes, CodeQL.

## Repository settings

- `main` is protected: PR required, `ci-ok` required, linear history (squash merge),
  no force pushes. (Branch protection on a private repo needs a paid plan; it applies
  once the repo is public.)
- PR template asks which spec the PR implements and whether the spec was updated.
- Conventional-commit PR titles (`feat(agents): …`, `fix(web): …`).
- Commits have no AI co-author or attribution lines.

## Acceptance criteria

- [ ] PR with only a spec change: `hygiene` and `ci-ok` run, everything else is skipped,
      under 2 minutes
- [ ] PR touching `app/agents`: full Python pipeline under 8 minutes
- [ ] Deliberate OpenAPI change without client regeneration fails the `contract` job

## Phasing

| Phase | When | Delivers |
|---|---|---|
| A | Week 0 | `ci.yml` (hygiene, `ci-ok`, agents and web jobs skipped until scaffolded), dependabot, PR template |
| B | Weeks 1–2 | agents, web, contract and infra jobs active, `images.yml` |

## Plan

Phase A is implemented in `.github/`. Later phases: _TBD_.
