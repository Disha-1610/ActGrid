# ActGrid: Adversarial Subspace Cartographer

A research platform for mapping where tool-using AI agents move from safe to unsafe behaviour.

**Status:** M0 (foundations) in progress.

| Path | Contents |
|---|---|
| `engine/` | Research engine: sandbox, tools, evaluation, boundary search, statistics, experiment schemas |
| `api/` | FastAPI backend (M4) |
| `web/` | React and TypeScript interface (M4) |
| `network/` | Neuro-SAN manifest, resolved network and runtime |
| `configs/` | Versioned dimension definitions and experiment templates |
| `docs/` | Research definitions, architecture and experiment records |
| `tests/` | Unit, integration and evaluator tests |

Run the tests with `python -m pytest -q`.
See `docs/research/operational-definitions.md` for what each experimental dimension changes.
