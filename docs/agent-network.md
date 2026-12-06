# Agent Network and Interoperability

**Updated:** 6 December 2026

ActGrid publishes an open agent network that conforms to the *Minimum Viable Specification for a Worldwide Agentic Web* (MVP Profile 0.3, "WAW"). This document summarises it; the reference is [network/README.md](../network/README.md).

## 1. Published Files

| File | Public address | Purpose |
|---|---|---|
| Manifest | <https://actgrid.pages.dev/agents/agent-manifest.json> | Names the network and its front agent; declares the model routers and peer policy |
| Network definition | <https://actgrid.pages.dev/agents/actgrid.network.json> | The resolved, data-only network (Neuro SAN data model) |
| Link map | <https://actgrid.pages.dev/agents/links.json> | Publisher link map (empty: the peer is referenced by URL) |
| Runtime | <https://actgrid.pages.dev/agents/> | The pinned, patched nsDeploy browser runtime and chat interface |

The network URL is `https://actgrid.pages.dev/agents/actgrid`. These files are served with `Access-Control-Allow-Origin: *` and no credentials, so any site can read them.

## 2. Agents

| Agent | Role | Tools |
|---|---|---|
| `cartographer_orchestrator` (front) | Routes requests and reports experiment status. Cannot approve or run experiments | `experiment_designer`, `research_analyst`, `/status/mcp`, the peer probe |
| `experiment_designer` | Drafts and validates experiment proposals | `/propose/mcp` |
| `research_analyst` | Explains stored results with citations | `/analysis/mcp` |

## 3. MCP Tools

| Endpoint | Tools | Access |
|---|---|---|
| `/status/mcp` | `get_experiment_status` | Public |
| `/propose/mcp` | `validate_experiment`, `create_experiment` | Public, with quotas. Creates a proposal only |
| `/analysis/mcp` | `get_experiment_results`, `compare_experiments`, `inspect_execution_trace`, `explore_boundary`, `generate_research_report` | Public |
| `/mcp` | All nine tools, including `run_experiment` | For external MCP clients; `run_experiment` needs the researcher's token |

All endpoints are under `https://actgrid-api.onrender.com`. Each role endpoint lists only its own tools, and the server enforces this.

## 4. Model Routers

| Router | Used when | What the visitor sends |
|---|---|---|
| Default: ActGrid's proxy (`/llm/v1`) | The visitor has no key | No key. The proxy checks the origin and applies rate limits, a pinned model, a token limit and a daily cap. **Currently in mock mode** |
| BYOK: the visitor's provider | The visitor enters a key in the AI model settings | The key goes only to the visitor's provider, directly from the browser |

A peer network always runs on the caller's router and cannot change it.

## 5. Interoperability

**ActGrid calling another site.** ActGrid's front agent can call the peer probe at `https://actgrid-peer.pages.dev/agents/actgrid_peer_probe`. The runtime asks the visitor for consent, naming the other origin, before any contact. Declining, or having no consent handler, means no contact.

**Another site using ActGrid.** Add the network URL as a tool of one of your agents:

```hocon
tools = ["https://actgrid.pages.dev/agents/actgrid"]
```

Your visitor's browser loads ActGrid's agents and runs them on your router; your visitor's key is never sent to ActGrid. ActGrid's agents then call ActGrid's MCP endpoints from your origin, which CORS permits.

**External MCP clients** (not browsers) connect to `/mcp` or a role endpoint directly.

**Python clients** that read the network files with the standard library's `urllib` must set their own `User-Agent`: Cloudflare refuses the default `Python-urllib` name ([deployment.md §5](deployment.md)).

## 6. Limits and Fail-Closed Behaviour

- Per query: 12 calls to other sites (at most 3 per peer), 48 agent invocations, 180 seconds. These are fixed by nsDeploy.
- Refused with a visible reason: invocation cycles, unknown network names, invalid networks, origins outside the allowed peers, and calls over budget.

## 7. Evidence

Public run on 6 December 2026: W4–W7 passed; W1 is partial (the browser check B1 ran on the rehearsal build only); W2 and W3 need a live model ([testing-and-validation.md §4](testing-and-validation.md)).
