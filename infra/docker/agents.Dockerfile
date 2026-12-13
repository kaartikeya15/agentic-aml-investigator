# The API and the worker (spec 12). Build context: the repo root.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
# The code finds its config relative to the repo root, so keep the repo's layout.
WORKDIR /repo/app/agents
COPY app/agents/pyproject.toml app/agents/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY data/config /repo/data/config
COPY app/agents ./
RUN uv sync --frozen --no-dev

RUN useradd --system --uid 10001 aml
USER aml
EXPOSE 8000
CMD ["uvicorn", "aml_agents.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
