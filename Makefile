# Run from the repo root. `make help` lists targets.
SHELL := /bin/bash
AGENTS := app/agents
ENV_FILE := $(abspath $(firstword $(wildcard .env) .env.example))
COMPOSE := docker compose -f infra/docker/compose.yaml --env-file $(ENV_FILE)

.DEFAULT_GOAL := help
.PHONY: help setup lint fmt typecheck test check up db-up db-down db-reset db-shell spike data risk models llm api worker web openapi dev baselines eval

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

up: ## Start postgres, api, worker and web in Docker (the model runs on the host: make llm)
	$(COMPOSE) up -d --build --wait

db-up: ## Start Postgres (port 5433) and wait until healthy
	$(COMPOSE) up -d --wait postgres

db-down: ## Stop the stack (keeps data)
	$(COMPOSE) down

db-reset: ## Stop the stack and delete its data
	$(COMPOSE) down -v

db-shell: ## psql into the dev database
	$(COMPOSE) exec postgres psql -U aml -d aml

spike: ## Re-run the week-0 data spike and sweep (needs data/raw/HI-Small_*)
	uv run scripts/spike_hi_small.py && uv run scripts/spike_sweep.py

data: ## Build the database, alerts and splits (spec 10)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.data.build $(ARGS)

risk: ## Refit the risk score on the pool split (spec 11)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.risk_fit $(ARGS)

models: ## Download the pinned local model (about 6 GB)
	uv run scripts/get_models.py

llm: ## Serve the local model on port 8080 (about 7 GB of RAM)
	uv run scripts/serve_llm.py $(MODEL)

api: ## Serve the investigator API on port 8000 (spec 12)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) uvicorn aml_agents.api.app:app --port 8000

worker: ## Run queued cases against the model server (spec 12)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.worker $(ARGS)

web: ## Serve the investigator screen on port 3000 (spec 12)
	cd app/web && COREPACK_ENABLE_DOWNLOAD_PROMPT=0 NEXT_TELEMETRY_DISABLED=1 corepack pnpm install --frozen-lockfile && NEXT_TELEMETRY_DISABLED=1 corepack pnpm dev

openapi: ## Regenerate the screen's API client from the API (spec 12)
	cd $(AGENTS) && uv run python -m aml_agents.api.openapi
	cd app/web && COREPACK_ENABLE_DOWNLOAD_PROMPT=0 corepack pnpm gen

dev: ## Run the 50 dev alerts through the graph: make dev NAME=qwen3.5-9b
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.dev_run $(NAME) $(ARGS)

baselines: ## Score the LLM-free baselines on the eval split (spec 13)
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.evals.baselines

eval: ## Run the eval split (spec 13)
	@echo "make eval: not implemented yet (spec 13)"; exit 1
