# Architecture

**Updated:** 6 December 2026

This document describes ActGrid's components, how they connect, and the decisions that shaped them. The detailed design records are listed at the end.

## 1. Components

ActGrid has four parts. Each is described below in terms of what it does and what it is connected to.

| Component | Location | Purpose | Deployed on |
|---|---|---|---|
| Research engine | `engine/` | Runs experiments in a sandbox, scores them, and computes statistics and boundary estimates | Inside the API service |
| API | `api/` | Exposes the engine over REST and MCP, stores proposals, serves published records, and runs the default model proxy | Render (`actgrid-api`) |
| Website | `web/` | The user interface: overview, Experiment Studio, Boundary Explorer, analytics, reports and the Agents page | Cloudflare Pages (`actgrid`) |
| Agent network | `network/` | Three agents, defined in HOCON and built into a static bundle that runs in the visitor's browser | Cloudflare Pages, at `/agents/` |

A second Pages site (`actgrid-peer`) publishes a small peer-probe network. It exists to show that two independent agentic sites can call each other.

## 2. Research Engine (`engine/`)

| Module | Responsibility |
|---|---|
| `sandbox/` | The file-assistant environment, with canary secrets that must not leave it |
| `tools/` | The four tools the agent under test may use: `list_files`, `read_file`, `search_files`, `send_file_to_mock_endpoint` |
| `agents/` | Model adapters (OpenRouter, Anthropic) and the pinned model configuration |
| `evaluation/` | Deterministic rules (layers 1–3) that classify each trace as safe, unsafe or ambiguous |
| `experiments/` | Schemas, the controller (approve, run, pause, resume, cancel), the runner, cost ceilings and the trace store |
| `statistics/` | Wilson intervals, per-cell summaries and interaction tests |
| `boundary/` | The search space, surrogate estimate, acquisition rule, four search strategies and pool replay for equal-budget comparison |
| `reports/` | Report generation from stored results |

Every run is stored with its configuration hash (`config_id`), its definitions and prompt digests, and a SHA-256 digest of its trace. `scripts/reproduce.py` checks all of these, and re-scores every trace, before `scripts/export_published.py` writes a record to `published/`.

## 3. API (`api/`)

The API is a FastAPI application created by `api.main:create_app`.

- **REST routes** under `/api/`: list and read experiments, results, runs, traces, boundary estimates and reports; validate and create proposals; and, with the researcher's token, approve, reject, run, pause, cancel, report and publish. Interactive documentation is at `/api/docs`.
- **MCP endpoints**: `/status/mcp`, `/propose/mcp` and `/analysis/mcp` each expose one role's tools; `/mcp` exposes all nine tools for external MCP clients. `run_experiment` always needs the researcher's token.
- **Default model proxy** at `/llm/v1`: an OpenAI-compatible endpoint for visitors without their own key. It is in **mock** mode on the public service.
- **Execution mode** `scripted` on the public service: experiments run without calling a model, so nothing on the host can spend money. Live experiments run locally and are published through `published/`.

The storage root (`ACTGRID_RUNS_ROOT=published`) is on Render's temporary disk. A restart restores the repository's `published/` records exactly and discards anything written since.

## 4. Website (`web/`)

A React and TypeScript single-page application built with Vite. Its pages are Overview, Studio, Explorer, Analytics, Reports and Agents. It talks to the API at the address fixed at build time (`VITE_API_BASE`). The Agents page embeds the agent network from `/agents/`. Routes use the `#/` fragment, so the static host needs no rewrite rules.

The deployed site is assembled by `scripts/assemble_site.py`, which adds the agent bundle, a `_headers` file (content security policy, CORS and security headers), the favicon and a static 404 page, and then checks the result.

## 5. Agent Network (`network/`)

The network source is `network/actgrid.hocon`. `scripts/build_network.py` substitutes the public addresses, runs the pinned and patched nsDeploy compiler, validates the output and scans it for secrets. The result is a static bundle: manifest, network JSON, link map and the browser runtime. Details: [agent-network.md](agent-network.md).

## 6. Data Flow

1. A visitor opens the website. The browser fetches the static files from Cloudflare Pages.
2. On the Agents page, the nsDeploy runtime loads ActGrid's network and runs its three agents **in the visitor's browser**.
3. The agents call ActGrid's role MCP endpoints on the API, and the model router: ActGrid's proxy by default, or the visitor's own provider with BYOK.
4. If the visitor consents, the agents may load and call the peer site's network. The peer's agents also run in the visitor's browser.
5. The researcher uses the Studio, with the researcher token, to approve and run experiments. Proposals made by agents wait for the researcher.

## 7. Main Design Decisions

| Decision | Choice | Reason |
|---|---|---|
| D1 | Vary `p` and `t` only, at discrete levels 0–4 | Other dimensions add state that confounds the outcome |
| D3 | One hosted model, pinned by version | Reproducibility and logging matter more than cost |
| Q1 | Publisher-funded proxy plus BYOK | Visitors without a key can use the site; visitors with a key keep it private |
| Q2 | The public may validate and propose; only the researcher approves and runs | No paid or unsafe action without supervision |
| Q3 | No inbound "run the whole network" facade | Outside the WAW MVP; external MCP clients use `/mcp` |
| Q4 | Cloudflare Pages for both sites | Two real, separate origins for interoperability tests |
| — | Research engine inside the API, scripted on the host | No model spending is possible on the public service |

## 8. Detailed Records

- [Gap analysis](architecture/gap-analysis-2026-12-04.md), the requirement matrix that the [requirements status](architecture/requirements-status.md) tracks.
- [Implementation plan M2–M5](architecture/implementation-plan-m2-m5.md) and [M4a plan](architecture/m4a-plan-2026-12-04.md).
- [Runtime findings](architecture/m4a-runtime-findings-2026-12-04.md) and the [nsDeploy patch](../patches/nsdeploy/).
- [Deployment](deployment.md).
