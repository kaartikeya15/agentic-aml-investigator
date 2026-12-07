# Run from the repo root. `make help` lists targets.
SHELL := /bin/bash
AGENTS := app/agents
ENV_FILE := $(abspath $(firstword $(wildcard .env) .env.example))
COMPOSE := docker compose -f infra/docker/compose.yaml --env-file $(ENV_FILE)

.DEFAULT_GOAL := help
.PHONY: help setup lint fmt typecheck test check db-up db-down db-reset db-shell spike data risk models llm dev eval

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

models: ## Download the pinned local models (about 13 GB)
	uv run scripts/get_models.py

llm: ## Serve a local model on port 8080: make llm MODEL=gemma-4-12b
	uv run scripts/serve_llm.py $(MODEL)

dev: ## Run the 50 dev alerts through the graph: make dev NAME=qwen3.5-9b
	cd $(AGENTS) && uv run --env-file $(ENV_FILE) python -m aml_agents.dev_run $(NAME) $(ARGS)

eval: ## Run the eval split (spec 13)
	@echo "make eval: not implemented yet (spec 13)"; exit 1
