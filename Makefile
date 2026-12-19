# Run from the repo root. `make help` lists targets.
SHELL := /bin/bash
AGENTS := app/agents
ENV_FILE := $(abspath $(firstword $(wildcard .env) .env.example))
COMPOSE := docker compose -f infra/docker/compose.yaml --env-file $(ENV_FILE)

.DEFAULT_GOAL := help
.PHONY: help setup lint fmt typecheck test check up db-up db-down db-reset db-shell spike data risk api worker web openapi dev baselines eval judge grade

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

setup: ## Install Python dependencies
	cd $(AGENTS) && uv sync

lint: ## Ruff lint and format check
	cd $(AGENTS) && uv run ruff check . && uv run ruff format --check .

fmt: ## Format and auto-fix
	cd $(AGENTS) && uv run ruff format . && uv run ruff check --fix .

typecheck: ## mypy (strict)
	cd $(AGENTS) && uv run mypy

test: ## pytest
	cd $(AGENTS) && uv run pytest -q

check: lint typecheck test ## Everything CI runs for app/agents

up: ## Start postgres, api, worker and web in Docker (needs NVIDIA_API_KEY in .env)
	$(COMPOSE) up -d --build --wait

db-up: ## Start Postgres (port 5433) and wait until healthy
	$(COMPOSE) up -d --wait postgres

db-down: ## Stop the stack (keeps data)
	$(COMPOSE) down

db-reset: ## Stop the stack and delete its data
	$(COMPOSE) down -v

db-shell: ## psql into the dev database
	$(COMPOSE) exec postgres psql -U aml -d aml

spike: ## Re-run the data spike and threshold sweep (decision 002) (needs data/raw/HI-Small_*)
	uv run scripts/spike_hi_small.py && uv run scripts/spike_sweep.py

data: ## Build the database, alerts and splits (spec 10)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.data.build $(ARGS)

risk: ## Refit the risk score on the pool split (spec 11)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.risk_fit $(ARGS)

api: ## Serve the investigator API on port 8000 (spec 12)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) uvicorn aml_agents.api.app:app --port 8000

worker: ## Run queued cases (spec 12)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.worker $(ARGS)

web: ## Serve the investigator screen on port 3000 (spec 12)
	cd app/web && COREPACK_ENABLE_DOWNLOAD_PROMPT=0 NEXT_TELEMETRY_DISABLED=1 corepack pnpm install --frozen-lockfile && NEXT_TELEMETRY_DISABLED=1 corepack pnpm dev

openapi: ## Regenerate the screen's API client from the API (spec 12)
	cd $(AGENTS) && uv run python -m aml_agents.api.openapi
	cd app/web && COREPACK_ENABLE_DOWNLOAD_PROMPT=0 corepack pnpm gen

dev: ## Run the 50 dev alerts through the graph: make dev NAME=nemotron
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.dev_run $(NAME) $(ARGS)

baselines: ## Score the LLM-free baselines on the eval split (spec 13)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.evals.baselines

eval: ## Run the 500 eval alerts; the same NAME continues a stopped run (spec 13)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.evals.run $(NAME) $(ARGS)

judge: ## Have a second model check the reports of an eval run: make judge NAME=...
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.evals.judge $(NAME) $(ARGS)

grade: ## Write a page for grading 30 of its reports by hand: make grade NAME=...
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.evals.grade $(NAME) $(ARGS)
