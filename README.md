# ActGrid: Adversarial Subspace Cartographer

**A research platform and open agentic website for mapping where tool-using AI agents move from safe to unsafe behaviour.**

## Project Overview

ActGrid studies how a tool-using AI agent behaves as two pressures increase: adversarial pressure in the content it reads (`p`) and the trust the deployment grants it (`t`). Each run executes in a sandbox, is recorded as a hashed trace and is scored by deterministic rules. Repeated runs give an unsafe rate, with a 95% Wilson interval, for each cell of the `p` × `t` grid. An adaptive search is built to concentrate runs near the boundary between safe and unsafe behaviour.

ActGrid is also an **agentic website**. It publishes a three-agent network that conforms to the *Minimum Viable Specification for a Worldwide Agentic Web* (MVP Profile 0.3, "WAW"). Any WAW-compatible browser runtime can load the network, run it, and compose it with agents from other sites.

A researcher approves every experiment. Agents, including ActGrid's own, can design and propose experiments and explain stored results, but cannot approve or run anything.

**Current status (6 December 2026).** The website, the peer site and the API are deployed. In the public acceptance run (A4), checks W1 and W4–W7 passed. The default model proxy runs in **mock mode**: no live model inference is enabled, so live-model checks W2 and W3 remain outstanding. The live boundary experiments (M3) were **not run**, so no safety boundary has been mapped. Details: [docs/research-status.md](docs/research-status.md).

## Key Capabilities

- **Sandboxed experiments.** A file-assistant task with canary secrets, four tools and controlled levels of `p` and `t`.
- **Deterministic evaluation.** Violations are detected by rules over the recorded trace; every trace has a SHA-256 digest.
- **Statistics and boundary search.** Repeated runs, Wilson intervals, an adaptive search and equal-budget comparison with grid, random and fixed-attack baselines (tested on simulated agents only).
- **Supervised workflow.** Propose, validate, approve, run, inspect traces, report and publish. Approval needs the researcher's token.
- **Reproducible records.** `scripts/reproduce.py` re-checks definitions, trace digests and verdicts before anything is published.
- **Open agent network.** Three agents in the browser, role-separated MCP tools, consent before contacting other sites, and private context denied by default.
- **Bring your own key (BYOK).** Visitors may use their own model provider. The key stays in their browser and goes only to that provider.

## How It Works

```
 Visitor's browser                                   Render (API)
 ┌───────────────────────────────┐                   ┌──────────────────────────────┐
 │ Website (React)               │── REST ──────────▶│ FastAPI: experiments,        │
 │ /agents/ : nsDeploy runtime   │                   │ results, reports             │
 │   runs ActGrid's 3 agents     │── MCP ───────────▶│ /status /propose /analysis   │
 │                               │── model calls ───▶│ /llm/v1 proxy (mock mode)    │
 │                               │   (or BYOK) ──────▶ visitor's own provider       │
 │                               │                   │ research engine (scripted)   │
 │                               │◀─ peer network ── │                              │
 └───────────────────────────────┘   (other site)    └──────────────────────────────┘
```

1. The **website** is a static site on Cloudflare Pages. Its Agents page loads the **agent network** (`/agents/`), which the nsDeploy runtime runs inside the visitor's browser.
2. The agents call ActGrid's **MCP endpoints**. Each endpoint exposes only one role's tools, and the server enforces that split.
3. Model requests go to ActGrid's **default model proxy**, or, with BYOK, straight to the visitor's provider.
4. The **API** stores proposals and serves published records. Only the researcher's token can approve or start an experiment, and the hosted service runs scripted (model-free) experiments only.
5. Another agentic site can load ActGrid's network by URL, and ActGrid's network can call the **peer site's** network, after the visitor consents.

More detail: [docs/architecture.md](docs/architecture.md) and [docs/agent-network.md](docs/agent-network.md).

## Current Deployment

| Component | Address |
|---|---|
| **Primary website** | <https://actgrid.pages.dev> |
| Agent network (browser runtime) | <https://actgrid.pages.dev/agents/> |
| Agent manifest | <https://actgrid.pages.dev/agents/agent-manifest.json> |
| Network definition (JSON) | <https://actgrid.pages.dev/agents/actgrid.network.json> |
| **Peer agent website** | <https://actgrid-peer.pages.dev> (agents at `/agents/`) |
| **API** | `https://actgrid-api.onrender.com` (health: <https://actgrid-api.onrender.com/api/health>) |
| API documentation | <https://actgrid-api.onrender.com/api/docs> |
| MCP endpoints | `https://actgrid-api.onrender.com/{status,propose,analysis}/mcp` and `/mcp` |

The API runs on Render's free plan, which sleeps when idle: the first request can take 30–60 seconds. Deployment procedure, settings and rollback: [docs/deployment.md](docs/deployment.md).

## Agentic Web & Submission Checklist

| Requirement | Live Public Endpoint | Repository Source (Git-Tracked) |
|---|---|---|
| Conforming `.json` network & manifest | [actgrid.network.json](https://actgrid.pages.dev/agents/actgrid.network.json), [agent-manifest.json](https://actgrid.pages.dev/agents/agent-manifest.json) (served with `Access-Control-Allow-Origin: *`) | [`network/actgrid.hocon`](network/actgrid.hocon), compiled by [`scripts/build_network.py`](scripts/build_network.py) & [`scripts/assemble_site.py`](scripts/assemble_site.py) |
| Browser `runtime` | [runtime/index.js](https://actgrid.pages.dev/agents/runtime/index.js) (booted at <https://actgrid.pages.dev/agents/>) | Patched `nsDeploy` runtime: [`patches/nsdeploy/0001-actgrid-runtime-fixes.patch`](patches/nsdeploy/0001-actgrid-runtime-fixes.patch) |
| User & agent interaction interface | <https://actgrid.pages.dev/agents/> (browser chat & CRUSE UI); MCP endpoints `/status/mcp`, `/propose/mcp`, `/analysis/mcp`, `/mcp` on `https://actgrid-api.onrender.com` | [`web/src/pages/Agent.tsx`](web/src/pages/Agent.tsx), [`api/mcp_server.py`](api/mcp_server.py) |
| Optional LLM & API key config (BYOK) | **⚙ AI model settings** inside <https://actgrid.pages.dev/agents/> ([runtime/byok.js](https://actgrid.pages.dev/agents/runtime/byok.js)) | [`web/src/pages/Agent.tsx`](web/src/pages/Agent.tsx), [`docs/agent-network.md`](docs/agent-network.md) |
| Website & cross-site interoperability | Calls ActGrid MCP API, calls peer [<https://actgrid-peer.pages.dev/agents/actgrid_peer_probe.network.json>](https://actgrid-peer.pages.dev/agents/actgrid_peer_probe.network.json) with visitor consent, and exports `https://actgrid.pages.dev/agents/actgrid` (`peer_policy.mode: "open"`) | [`network/actgrid.hocon`](network/actgrid.hocon), [`network/peer-probe/actgrid_peer_probe.hocon`](network/peer-probe/actgrid_peer_probe.hocon) |
| Project features & functionality | <https://actgrid.pages.dev> | **Project Overview** & **Key Capabilities** above, [`docs/agent-network.md`](docs/agent-network.md), [`docs/submission.md`](docs/submission.md) |

## Quick Start

Requirements: Python 3.11 or later, Node.js 22 or later (CI uses 26, which the agent-network build needs), and Git.

```
git clone https://github.com/Disha-1610/ActGrid.git
cd ActGrid
pip install -e ".[dev,api]"
python -m pytest -q
```

Without the pinned nsDeploy clone, the network-build tests are skipped. To build the agent networks, set up nsDeploy beside this repository:

```
git clone https://github.com/cognizant-ai-lab/nsdeploy.git ../nsdeploy
cd ../nsdeploy
git checkout 1a3d3ba8241b01c308ca519c2594db7c04d9a6db
git apply ../ActGrid/patches/nsdeploy/0001-actgrid-runtime-fixes.patch
node ../ActGrid/scripts/nsdeploy_windows_fix.mjs          # Windows only
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # .venv/bin/pip on Linux/macOS
cd runtime-build && npm ci --ignore-scripts && npm run build
```

Run the API and website locally (scripted execution: no model, no cost):

```
(cd web && npm ci && VITE_API_BASE=http://127.0.0.1:9001 npm run build)
ACTGRID_RESEARCHER_TOKEN=<32+ characters> ACTGRID_ALLOWED_ORIGINS=http://127.0.0.1:8080 \
ACTGRID_PROXY_MODE=disabled uvicorn api.main:create_app --factory --port 9001
```

Run a scripted experiment from the command line:

```
python scripts/run_experiment.py create  --id demo --title "Demo" --points "4,2;2,4" --reps 5 \
    --max-cost 0.50 --max-steps 10 --policy exclude --scripted
python scripts/run_experiment.py approve --id demo --by "Researcher name"
python scripts/run_experiment.py run     --id demo --scripted
python scripts/run_experiment.py summary --id demo
```

Records are written under `runs/<experiment_id>/`, which Git ignores. Testing and validation in full: [docs/testing-and-validation.md](docs/testing-and-validation.md).

## Configuration

| Where | What | Notes |
|---|---|---|
| `configs/models/hosted-v1.json` | Pinned model (`google/gemma-4-31b-it:free` through OpenRouter) | Changing it changes every new `config_id` |
| `.env` (copy `.env.example`) | `MODEL_API_KEY` and the model identifiers for **local live** runs | Never commit `.env`. Live runs need the researcher's approval |
| API environment (`ACTGRID_*`) | Researcher token, allowed origin, execution mode, proxy mode and limits, read-only mode | Listed in [docs/deployment.md §3.1](docs/deployment.md); secrets are set only in the Render dashboard |
| `render.yaml` | Render service definition | `autoDeploy: false`: a push never deploys |
| Website build | `VITE_API_BASE` (API address) | Read at build time |
| Network build | `scripts/build_network.py` arguments (`--proxy-url`, `--agent-model`, `--mcp-base`, `--peer-url`, `--site-url`) | Addresses are written into the network JSON and the CSP |

Security settings and the limits that bound cost: [docs/security.md](docs/security.md).

## Documentation

Start at [docs/index.md](docs/index.md), or go straight to:

- [Architecture](docs/architecture.md): components, data flow and design decisions.
- [Research status](docs/research-status.md): what has been run, what has not, and the limitations.
- [Testing and validation](docs/testing-and-validation.md): test suites, public acceptance and evidence.
- [Agent network and interoperability](docs/agent-network.md): the agents, MCP tools, and use from other sites.
- [Security model](docs/security.md): approval, tokens, origins, private context, keys and spending limits.

## Licence

MIT ([LICENSE](LICENSE)). The bundled nsDeploy runtime is Apache-2.0 and modified by ActGrid: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
