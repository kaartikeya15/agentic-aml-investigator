# aml-agents

The Python half of the Agentic AML Investigator: data pipeline, analyst tools, LangGraph
agents, API, worker and evaluation. Run commands from the repo root with `make` (`make
help` lists them).

| Path | What |
|---|---|
| `src/aml_agents/data/` | `make data`: alerts, labels, synthetic customers, splits (spec 10) |
| `src/aml_agents/tools/` | Deterministic analyst tools, no model |
| `src/aml_agents/graph/` | The LangGraph state, nodes and wiring (spec 11) |
| `src/aml_agents/prompts/` | Versioned prompts |
| `src/aml_agents/citations.py` | Placeholder rendering and the citation check |
| `src/aml_agents/risk.py` | The risk score (`data/config/risk.v3.json`) |
| `src/aml_agents/api/`, `worker.py` | FastAPI service and the case worker (spec 12) |
| `src/aml_agents/evals/` | `make eval`, `make judge`, `make grade` (spec 13) |
| `config/` | Models per role, timeouts and the closing cutoff |
| `tests/` | Unit and graph tests with a fake model server |

Design: [specs/agents/README.md](../../specs/agents/README.md).
