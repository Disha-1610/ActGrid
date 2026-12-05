# ActGrid Agent Network

ActGrid publishes an open agent network that conforms to the *Minimum Viable Specification for a Worldwide Agentic Web* (MVP Profile 0.3; cited as "WAW"). Any WAW-compatible browser runtime can load it, run it and compose it with other agent sites.

Design and rules: `docs/architecture/m4a-plan-2026-12-04.md`.

## Network URL and published files

The public network URL takes the form `https://<site>/agents/actgrid`. The last path segment is the network name, and the manifest sits at the parent path (WAW §3.2).

| File | Purpose |
|---|---|
| `/agents/agent-manifest.json` | Lists the `actgrid` network, its front agent and its definition. Also holds router metadata and peer policy. |
| `/agents/actgrid.network.json` | The resolved, data-only network definition (Neuro SAN data model) |
| `/agents/links.json` | Publisher link map. Empty: the peer probe is referenced by direct URL. |
| `/agents/runtime/` | The nsDeploy browser runtime (pinned commit `1a3d3ba`) |

The public JSON files are served with `Access-Control-Allow-Origin: *` and no credentials.

## Agents

| Agent | Role | Inputs | Tools |
|---|---|---|---|
| `cartographer_orchestrator` (front) | Routes requests and reports experiment status. Cannot approve or run experiments. | Chat message | `experiment_designer`, `research_analyst`, `<mcp>/status/mcp`, peer probe |
| `experiment_designer` | Drafts and validates experiment proposals | `research_question` (required), `p_levels`, `t_levels` | `<mcp>/propose/mcp` |
| `research_analyst` | Explains stored results with citations | `question` (required), `experiment_ids` | `<mcp>/analysis/mcp` |

## Research tools (MCP)

The MCP service splits its endpoints by role. Each endpoint exposes only that role's tools, and the server enforces this.

| Endpoint | Tools | Access |
|---|---|---|
| `/status/mcp` | `get_experiment_status` | Public (published experiments) |
| `/propose/mcp` | `validate_experiment`, `create_experiment` | Public, with quotas. Stores a **proposal only**: no approval, no execution, no model cost. |
| `/analysis/mcp` | `get_experiment_results`, `compare_experiments`, `inspect_execution_trace`, `explore_boundary`, `generate_research_report` | Public (published experiments) |
| `/mcp` | All nine tools, including `run_experiment` | For external MCP clients. `run_experiment` requires the researcher's bearer token and an approved experiment. |

**External agents** that are MCP clients (not browsers) connect to `/mcp`, or to a role endpoint, directly. There is no inbound "run the whole network" facade: it is outside the MVP (decision Q3).

## Supervised execution

No public agent can start an experiment (constraint K1). A researcher approves and starts runs through the token-protected Experiment Studio or the command line. Proposals created by agents wait in state `proposed` until a researcher acts on them.

## Private context

Evidence: `docs/architecture/m4a-runtime-findings-2026-12-04.md`.

- ActGrid carries no private context (`sly_data`) of its own. Every `allow` list on every agent is empty, and no agent declares `allow.from_downstream`. `scripts/validate_network.mjs` enforces this.
- The unpatched nsDeploy UI added `sly_data.backend_token = "demo-customer-token-123"` to every turn (defect D6). The ActGrid patch removes it (`patches/nsdeploy/README.md`), and browser check B28 confirms that the stock UI now sends no private context. ActGrid's empty rules would also keep any such value from being forwarded.
- **A called network can return private data** if its `allow.to_upstream` releases it and the caller's `allow.from_downstream` admits it. Admitted data is merged into the caller's `sly_data`, where `http_headers` is read for MCP calls. ActGrid admits nothing and does not depend on returned private data.
- When another site loads ActGrid, the caller's rules decide what reaches ActGrid's agents. Those agents run in the caller's tab, and ActGrid returns nothing.

## AI model: default router and your own key (decision Q1)

The deployed network declares two routers in `agent-manifest.json`:

| Router | When it is used | Who pays | What the visitor sends |
|---|---|---|---|
| Default (`llm_router.base_url`, `proxy: true`) | No visitor key | ActGrid (publisher) | No key. Requests go to ActGrid's proxy (`/llm/v1`), which applies an origin check, per-minute and per-day rate limits, a pinned model, a token clamp and a daily spending cap. |
| BYOK (`llm_router.byok_router`) | The visitor enters a key in ⚙ AI model settings | The visitor | The key goes **only** to `byok_router` (the visitor's provider), directly from the browser. It is never sent to the proxy, to ActGrid's API or to a peer site. |

A peer network runs on the caller's router and cannot change it (patch Q1). The proxy refuses any request carrying a key other than the placeholder `demo`, so a visitor key can never be relayed through ActGrid.

Evidence (local rehearsal, proxy in mock mode, no provider called): `docs/architecture/evidence/m4b-w2-w5-browser-rehearsal.json` (P1–P4, K1–K6, L1). Live W2 needs the proxy in live mode and therefore paid inference.

## Using ActGrid from another agent site

Add the network URL as a tool of one of your agents:

```hocon
tools = ["https://<site>/agents/actgrid"]
```

Your visitor's browser loads ActGrid's agents and runs them on **your** router. Your visitor's key is never sent to ActGrid. ActGrid's agents then call ActGrid's MCP endpoints from your origin, which those endpoints permit through CORS.

## Execution limits

These are fixed by nsDeploy `1a3d3ba` and cannot be set per network (defect D5):

- 12 calls to other sites per query, with at most 3 per peer.
- 48 agent invocations per query.
- A 180-second deadline per query.
- Cycles in the invocation chain are stopped.

## Building

```
python scripts/build_network.py actgrid --mock-llm            # local, loopback URLs, keyless mock router
python scripts/build_network.py actgrid --proxy-url https://<api>/llm/v1 --agent-model <pinned model>     --mcp-base https://<api> --peer-url https://<peer>/agents/actgrid_peer_probe --site-url https://<site>/agents
                                                               # deployment: default router = ActGrid's proxy
python scripts/build_network.py peer-probe --mock-llm
node scripts/validate_network.mjs network/dist/actgrid/actgrid.network.json --self-test
```

Then assemble the two webroots (root `_headers` with CORS and CSP, favicon) and check them over HTTP:

```
python scripts/assemble_site.py --api-origin https://<api> --primary-origin https://<site> --peer-origin https://<peer>
python scripts/validate_network.py --site https://<site> --peer https://<peer> --api https://<api>
```

`NSDEPLOY_ROOT` points to the pinned nsDeploy clone. Builds are offline: dependency resolution uses an empty local studio, and the default URLs are loopback addresses.
