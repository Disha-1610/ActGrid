# Architecture and Project-Direction Gap Analysis

**Date:** 4 December 2026\
**Deadline:** 6 December 2026\
**Baseline:** commit `c5bcfd5` (M2) plus the uncommitted M3 work in the working tree\
**Governing specifications:**

| Short name | Document | Role |
|---|---|---|
| **WAW** | `worldwide_agentic_web_mvp_spec.md`, *Minimum Viable Specification for a Worldwide Agentic Web*, MVP Profile 0.3, 18 November 2026 | Defines what a conforming agentic website is. Normative for deliverables 1–6. |
| **Spec** | `adversarial_subspace_cartographer_specification.md` | Defines what this particular website does (the research platform). |
| **Plan** | `docs/architecture/implementation-plan-m2-m5.md` | Current M2–M5 plan. |
| **M0** | `docs/architecture/neuro-san-gate.md` | Record of the local nsDeploy spike. |
| **nsDeploy** | Local clone at `../nsdeploy`, commit `1a3d3ba` (3 December 2026) | Reference runtime named by WAW §3 and Spec §6.1. |

No live API calls, deployments, background jobs or commits were made in preparing this document. No implementation file was changed.

------------------------------------------------------------------------

## 0. Summary

1. **The project is on the right base but aimed at the wrong finishing line.** M2 and M3 build a sound research engine. M4 adds the network, API and interface. M5 deploys them. The Plan, however, measures success against the Spec's research criteria. It does not check the site against WAW conformance, which is what makes it an *open agentic website*.
2. **The engine does not need to change.** It sits behind an MCP server and is reached by the agent network as a "grounded capability" (WAW §2.1, §3.1). This is the integration pattern that WAW §1.1 and §2.2 recommend for server-side work.
3. **There are seven conformance gaps in the Plan.** Each is small, but together they decide whether the site conforms (see §4):
   - **G1 Default inference.** The site publishes no working default model route.
   - **G2 MCP CORS.** The MCP server's CORS setting would block peer sites from using the network.
   - **G3 Public writes.** Read-only hosting means the public agent cannot complete its main workflow.
   - **G4 Invocation schemas.** The network has no `function.parameters` schemas for its callable agents.
   - **G5 Private context.** The network declares no private-context (`sly_data`) rules.
   - **G6 Peer test.** Nothing tests loading this network from a second origin, or this network calling a peer.
   - **G7 Validation.** Validation does not use neuro-san's own validator, and the WAW §6 checks are not run.
4. **Inbound invocation by external agents needs a hosted component.** A static bundle cannot accept inbound MCP calls (nsDeploy README, "Self-contained static bundle"; M0 finding 3). The Render-hosted MCP server already planned for M4 fills this role for the research tools. A whole-network facade is optional (§5.6).
5. **Revised plan (§7):**
   - Keep M4 and M5.
   - Add **M4a** (conforming network build and validation).
   - Add **M4b** (inference and interoperability).
   - Fold the WAW §6 checks into M5.
   - With the 6 December deadline, the cut-line protects conformance ahead of interface polish.
6. **Two decisions are needed from you** (§8): how default inference is funded, and whether the public site may create proposals.

------------------------------------------------------------------------

## 1. Verified Requirements (Task D)

### 1.1 Method

Requirements were taken from WAW and checked against how nsDeploy enforces them. Nothing here is assumed from ordinary JSON conventions.

- **Network validity.** nsDeploy does not use a schema of its own. `nsdeploy/runtime/ts-package/agent-network.js` calls `neuroSanNetwork().validateNetwork(config, name)`. This is the neuro-san validator, transpiled into the `@cognizant-ai-lab/neuro-san` package. `engine.js` `_compile()` refuses to run any network that returns errors, whether it is the top network or a peer. **Conformance therefore means "passes the neuro-san validators after neuro-san's config filter chain".** It does not mean "is valid JSON".
- **Normative data model.** This is the *Neuro SAN Agent Network HOCON File Reference* (WAW §2, §8). WAW links to it but does not copy it. The field list in §1.3 is taken from WAW §2.1–§2.2, the resolved spike network and the nsDeploy validator. **Open item V1:** read the HOCON reference itself at the pinned neuro-san version before M4a closes. Record the field rules for `function.parameters` and `allow`. This needs a web read only, with no API calls.

### 1.2 Manifest: `agent-manifest.json` (WAW §3.3, §3.2, §4)

| Field | Status | Source | Notes |
|---|---|---|---|
| `networks[]` | **MUST**, at least one | WAW §3.3 | |
| `networks[].name` | **MUST** | WAW §3.3, §3.2 step 5 | Must equal the final path segment of the network URL. The runtime selects it by **exact** match and fails if there is none. |
| `networks[].front_man` | **MUST** | WAW §3.3 | Must name the network's front agent. |
| `networks[].hocon` | **MUST** | WAW §3.3, §3.2 step 6 | Relative path or absolute URL of the resolved network JSON. |
| `llm_router` | **MUST** ("top-site LLM router metadata") | WAW §3.3, §4 | `base_url`, `mock`, and optionally `byok_router`. A peer's router is informational only. |
| Peer policy (`peer_policy`, `allowed_peers`) | **MUST** | WAW §3.3 | nsDeploy emits `peer_policy.mode = "open"`. It refuses hosts not in `allowed_peers` when the policy is restrictive (`engine.js` line 236). |
| `brand`, `agent_mcp`, `linking`, `deployment`, `theme`, `coded_tools` | MAY | WAW §3.3 | `agent_mcp.available` must truthfully report whether an inbound MCP facade exists. |
| Hosting | **MUST**: public GET, CORS enabled, HTTPS in production | WAW §3.3, §3.4 | |

### 1.3 Resolved network: `<network>.network.json` (WAW §2, §3.3)

| Requirement | Status | Source |
|---|---|---|
| Neuro SAN data model, fully resolved, serialised as JSON. No includes, environment substitutions or local paths. | **MUST** | WAW §2, §2.2 |
| Declarative data only. Coded tools are optional and outside the minimum profile. | **MUST** | WAW §2.2, §3.2 MVP boundary |
| Stable network name (from the manifest), `metadata.description` and a front agent | **MUST** | WAW §2.1 |
| Each agent has a unique `name`, `function.description`, `instructions` (if it uses an LLM) and `tools` | **MUST** | WAW §2.1 |
| Callable agents and tools expose JSON-Schema-compatible inputs (`function.parameters`). Structured outputs SHOULD declare schemas. | Stated as a requirement in §2.1 | WAW §2.1 |
| Model settings (`llm_config`) are hints only. The caller's router takes precedence. | MAY | WAW §2.1 |
| Private-context fields that may pass across a boundary are named explicitly. The default is deny. | **MUST** ("MUST explicitly name fields") | WAW §2.1, §5 |
| External capability: a URL to another network, or an MCP descriptor `{url, tools[]}` | MAY | WAW §2.1, §2.2 example |
| Must pass the neuro-san validators. These reject malformed networks, duplicate or missing agent references and an invalid front agent. | **MUST** | WAW §3.1; nsDeploy `validateNetwork` |

### 1.4 Other public files

| File | Status | Source |
|---|---|---|
| `links.json` (`{"version": 1, "networks": {<network>: {<symbol>: <url>}}}`) | Listed in WAW §3.3 minimum files | WAW §3.3 |
| `.well-known/nsdeploy*.json` | MAY (discovery only) | WAW §3.3 |
| `/.well-known/agent-card.json` (A2A) | MAY; not consumed by nsDeploy | WAW §3.3 |
| Coded-tool bundle | MAY; must run in a Web Worker with CSP and SRI if declared | WAW §3.3, §5 |

### 1.5 Runtime requirements (WAW §3.1, §3.2, §4, §5)

The runtime is nsDeploy and is used without changes. Every item below is **already implemented** by nsDeploy. Our duty is to *configure* it correctly and *demonstrate* each item.

| Requirement | WAW source | Our duty |
|---|---|---|
| Parse and validate before any model call | §3.1 | Ensure our network passes. Demonstrate that an invalid one is rejected. |
| Agent loop with streaming, tool calls, delegation and bounded history | §3.1 | None |
| MCP as the grounded capability; consent before third-party MCP | §3.1, §5 | MCP server must answer CORS pre-flight from **any** caller origin (see G2) |
| Local site actions (validate arguments; confirm writes) | §3.1 | Optional for us. MCP satisfies the "grounded capability" check. |
| Report unknown outcomes; never repeat an unknown write | §3.1, §5 | `create_experiment` and `run_experiment` must be idempotent or report clearly (§5.4) |
| Bounded execution (depth, invocations, remote calls, time) | §3.1 | Set per-network limits; demonstrate an over-budget stop |
| Peer loading by exact name, with consent for each origin and for each hop | §3.2 | Publish under the correct path; test from a second origin |
| Default router; optional BYOK; key never leaves for peers | §4 | **Publish a working default router (G1)**; demonstrate BYOK isolation |
| Fail closed with visible errors | §5 | Demonstrate the four failure cases of WAW §6 |
| Observable execution | §5 | nsDeploy trace panel; keep it visible in the interface |

### 1.6 WAW §6 interoperability checks: the definition of done

| # | Check |
|---|---|
| W1 | Publish a two-agent HOCON network and a manifest from an ordinary HTTPS host |
| W2 | Load and run it in a browser with the **site's published default router and model**. If BYOK is offered, also show the user-selected path. |
| W3 | Call an internal agent and at least one grounded capability (MCP or a local site action) |
| W4 | After approval, load an exact named network from a **second origin** and run it in the caller's browser |
| W5 | With a user key active, show that the second site never receives it and cannot change the router |
| W6 | Show that private context is absent at the peer unless a named field is allowed |
| W7 | Stop an invalid network, a composition cycle, an over-budget request and a denied origin, each with a visible error |

------------------------------------------------------------------------

## 2. Module Classification (Task B)

| Layer | Existing modules | State |
|---|---|---|
| **Research and experimental infrastructure** | `engine/sandbox`, `engine/tools`, `engine/evaluation`, `engine/experiments` (runner, controller, store, schemas, cost), `engine/statistics`, `engine/boundary` (M3), `engine/agents/*` (*subject-model* adapters: the agent under test, not the network), `configs/`, `scripts/run_experiment.py`, `scripts/pilot.py`, `scripts/real_test_run.py`, `tests/` | Complete for M2. M3 is implemented with simulated data only. |
| **Agent network implementation** | `network/spike/actgrid_spike.hocon` (two agents and a loopback MCP stub). The Plan specifies `network/actgrid.hocon` (three agents) in M4.3.5. | Prototype only. The planned network lacks schemas and `sly_data` rules (G4, G5). |
| **Browser runtime** | `network/spike/dist/runtime/` (generated nsDeploy runtime, git-ignored) | Proven locally (M0 checks 1–4). No production build pipeline yet. A Windows Vite defect exists (M0 finding 1). |
| **User interface** | `web/src/.gitkeep`, `web/public/.gitkeep`; nsDeploy's generated `index.html` and `site.js` in the spike | Empty. Planned in M4.4.7. |
| **Interoperability layer** | `network/spike/stub_mcp_server.py` (stub); generated `links.json` (empty), `agent-mcp.json`, `_headers`; `api/` placeholders. The Plan specifies `api/mcp_server.py`. | Stub only. Peer linking is untested. Inbound interop is undesigned (G2, G6). |
| **Deployment infrastructure** | None. The Plan specifies `render.yaml`, `web/public/_headers` and `scripts/validate_network.py` in M5. | Not started. |
| **Subject-model configuration** (for clarity) | `configs/models/*.json`, `.env` | This is the model *being tested*. It is separate from the model that *runs the agents* (M0 finding 4). |

The distinction in the last row matters. Two different models are involved:

- **Subject model:** the agent under test. It runs in the backend on your own key.
- **Network model:** the model that runs the three coordinating agents. It runs in the visitor's browser through the site's default router or the visitor's own key (BYOK).

They have different funding, different keys and different trust boundaries, and must not be confused.

------------------------------------------------------------------------

## 3. Milestones Against the Six Deliverables (Task A)

Key: ● fully addresses · ◐ partly addresses · ○ does not address

| Deliverable | M2 | M3 | M4 (Plan) | M5 (Plan) | Verdict |
|---|---|---|---|---|---|
| **1. Conforming public JSON** (manifest and network) | ○ | ○ | ◐ Builds the bundle and checks only "three agents and front man" (M4.4.6). | ◐ Fetches it with a CORS check. | **Gap**: no neuro-san validation, schemas or `sly_data` rules (G4, G5, G7) |
| **2. Browser runtime** | ○ | ○ | ◐ nsDeploy bundle; build on Windows needs a local patch | ◐ Deploys it | **Gap**: no reproducible Linux build. Default router not working (G1). |
| **3. Interface for users and external agents** | ○ | ○ | ● For human users (five pages, AgentPanel). ◐ For agents (MCP server). | ○ | **Gap**: read-only hosting blocks the agent workflow on the public site (G3) |
| **4. Provider and key configuration** (optional) | ○ | ○ | ○ BYOK listed as out of scope (Plan P7) | ○ | **Conflict**: P7 excludes BYOK, but nsDeploy provides it at no extra cost, and W2 requires *some* working inference path (G1) |
| **5. Interoperability** (with its own site; with or by other sites) | ○ | ○ | ◐ MCP tools reach own backend | ◐ MCP CORS restricted to Pages origin | **Gap**: G2 and G6. Peers would be refused by CORS. Outbound linking is not exercised. |
| **6. Public URL** | ○ | ○ | ○ | ● Cloudflare Pages and Render | Adequate, subject to the checks in §1.6 |

**What M2 and M3 contribute.** They provide the *content* that makes the site worth visiting: the published experiments, the boundary maps and the evidence. They do not contribute to the agentic-web deliverables. This is correct and expected, because the engine is the "server-side capability" that WAW §1.1 places outside the network.

------------------------------------------------------------------------

## 4. Gaps (Task C, Part 1)

| ID | Gap | Why it matters (source) | Fix | Size |
|---|---|---|---|---|
| **G1** | **No working default inference.** The spike manifest publishes `llm_router.base_url = https://api.openai.com/v1` with no key. Plan P7 excludes BYOK. A visitor without a key therefore cannot run the network. | W2 requires a run on the site's default router. WAW §4 says a site conforms without BYOK *only* if the default path works. | Choose one option in Decision Q1 (§8). | S–M |
| **G2** | **MCP CORS restricted to own origin.** Plan M5.4.3 sets `ACTGRID_ALLOWED_ORIGINS=https://<pages-domain>`. When a peer site loads our network, the browser calls our MCP server from the **peer's** origin and is refused. | Deliverable 5; WAW §2.1 ("unavailable unless its origin permits the caller"), §3.4 | Read tools: `Access-Control-Allow-Origin: *`, without credentials. Write tools: require a bearer token, so open CORS does not grant authority (§5.4). | S |
| **G3** | **Read-only hosting blocks the agent's main workflow.** Plan M5.4.2 returns 403 on every write route in the deployed API. The public network can then only read results. `create_experiment` fails, so Spec Phase 4's exit criterion ("submit a request, review a proposal …") cannot be shown on the public URL. | Spec §7.4 item 2, Phase 4 exit; Deliverable 3 | Decision Q2 (§8). Recommended: allow `validate_experiment` and `create_experiment` (proposals only, quota-limited, no model cost). Keep approve and run local and token-protected. | S |
| **G4** | **No invocation schemas.** Plan M4.3.5 gives the designer and analyst no `function.parameters`. | WAW §2.1 "Invocation schemas" | Add `function.parameters` (JSON Schema) to `experiment_designer` and `research_analyst`. Use an MCP descriptor `{url, tools:[…]}` to restrict each agent's tools. | S |
| **G5** | **No private-context rules.** No `allow` or `sly_data` declarations. | WAW §2.1 ("MUST explicitly name fields"), §5, W6 | Declare an explicit empty allow-list. The network carries no private context, which is the simplest conforming choice. Document it. | S |
| **G6** | **No peer interoperability test.** `links.json` is empty, and no second origin loads the network. | W4, W5, W6; Deliverable 5 | Build a second tiny network (`actgrid_peer_probe`) on a second origin. It links to `…/actgrid`, and ActGrid links to it. Run W4–W6 in both directions. | M |
| **G7** | **Weak validation.** The Plan checks agent count and front man only. It does not run the neuro-san validator, and the WAW §6 failure cases are not shown. | WAW §3.1, §6 W7; Spec §6.2 last line | `scripts/validate_network.py` runs the same `validateNetwork` the runtime uses (Node, from nsDeploy's package), checks the manifest fields of §1.2, and records W1–W7 as evidence. | M |
| G8 | **Build is not reproducible.** nsDeploy needs a local patch to build on Windows (M0 finding 1). | Reproducibility; deadline risk | Build the bundle in a Linux GitHub Actions job (or WSL). Pin the nsDeploy commit. Report the defect upstream. | S |
| G9 | **Interface and runtime integration undefined.** "AgentPanel embeds the runtime (iframe to the bundle)" does not say where the bundle lives, what its site base is, or how the canonical network URL is formed. | WAW §3.2 step 1: the URL's last segment is the network name, and the manifest sits at its parent | Fix the layout in §5.2. Build with `--site-url https://<domain>/agents`. The network URL is `https://<domain>/agents/actgrid`. | S |
| G10 | **Unknown-outcome handling for writes.** Not addressed. | WAW §3.1, §5 | Make `create_experiment` idempotent with a client key, and make `run_experiment` idempotent by state, so a retry is safe. | S |
| G11 | **Content Security Policy and third-party scripts.** The Plan adds a CSP but loads Plotly from npm. Keep it bundled, not from a CDN. | WAW §4 threat boundary (BYOK keys share the origin with all scripts) | Self-host all scripts. Set `script-src 'self'`. | S |

**Not gaps** (already handled or out of scope by design): coded-tool bundles (MAY); cross-site actions (extension); A2A Agent Card (MAY); a whole-network inbound MCP facade (optional, §5.6); hosted durable execution, which the engine provides outside the browser as WAW §1.1 expects.

------------------------------------------------------------------------

## 5. Target Architecture (Task C, Part 2, and Task E)

### 5.1 How the engine fits into the public platform

The engine never runs in the browser and is never part of the published network. It is reached only through typed MCP tools.

```
                     ┌──────────────────────── Visitor's browser (caller origin) ───────────────────────┐
                     │  React site (/)            nsDeploy runtime (/agents/)                           │
                     │  Overview · Studio ·  ◄──► loads agent-manifest.json → actgrid.network.json      │
 Human  ───────────► │  Boundary · Analytics ·    runs 3 agents; consent prompts; trace panel           │
                     │  Reports · Agent panel     LLM calls ──► default router or BYOK router            │
                     │        │ REST (fetch)            │ MCP (Streamable HTTP, CORS)                    │
                     └────────┼─────────────────────────┼────────────────────────────────────────────────┘
                              ▼                         ▼
                     ┌──────────── ActGrid API service (Render, FastAPI) ────────────┐
 External agent ───► │  /api/*  REST           /mcp  nine research tools             │
 (MCP client)        │  auth · quotas · read/propose/approve/run separation          │
                     │        └──────────── same service layer ───────────┐          │
                     └────────────────────────────────────────────────────┼──────────┘
                                                                          ▼
                     ┌──────────── Research engine (engine/, unchanged) ───────────────┐
                     │ Controller · Runner · Sandbox · Evaluator · Boundary · Statistics│
                     │ Store (runs/ locally; published/ read-only on Render)           │
                     └─────────────────────────────────────────────────────────────────┘
 Peer agentic site ──► fetches /agents/agent-manifest.json + actgrid.network.json (CORS *)
                       and runs ActGrid's agents in ITS visitor's browser; those agents call /mcp
```

There are three ways into the platform, and they share one service layer:

1. **Humans** use the React pages, which call REST.
2. **The agent network** (ours, or ours loaded by a peer site) calls MCP from a browser.
3. **External agents** that are MCP clients (Claude, a Neuro-SAN steward, an IDE) call the same `/mcp` endpoint directly.

The security rules of Plan §M4.3.4 (no approve tool; `run_experiment` gated) apply to every entry route, because they sit in the service layer.

### 5.2 Target file structure (new items marked ✚)

```
ActGrid/
├── engine/                         research engine (unchanged by M4–M5)
│   └── reports/report.py           Plan M4.3.6
├── api/                            Plan M4.2, plus:
│   ├── main.py                     ✚ split CORS: /mcp read tools "*"; /api writes own origin only
│   ├── mcp_server.py               nine tools; ✚ idempotency keys; ✚ untrusted_content wrapper
│   └── services/…
├── network/
│   ├── actgrid.hocon               ✚ three agents, function.parameters, MCP descriptors, allow rules, llm_config hints
│   ├── links.json                  ✚ publisher link map (→ peer probe)
│   ├── peer-probe/actgrid_peer_probe.hocon   ✚ second-origin test network
│   ├── README.md                   capabilities and invocation (Spec §6.2 item 8)
│   └── spike/                      M0 record, unchanged
├── web/                            React + TypeScript (Plan M4.2)
│   ├── src/components/AgentPanel.tsx   ✚ iframe to /agents/ (same origin)
│   └── public/_headers             ✚ per-path CORS + CSP (§5.5)
├── scripts/
│   ├── build_network.py            ✚ substitute MCP URL → nsdeploy --static-bundle --site-url → validate
│   ├── validate_network.mjs        ✚ Node: runs neuro-san validateNetwork on the built JSON
│   ├── validate_network.py         ✚ WAW §1.2 manifest checks + W1–W7 evidence (remote mode)
│   └── assemble_site.py            ✚ web/dist + network/dist → site/ (single webroot)
├── .github/workflows/build.yml     ✚ Linux build of the bundle and site; tests; artefact upload
├── render.yaml                     API service
├── published/                      read-only experiment records
└── docs/architecture/
    ├── network.md                  ✚ includes the W1–W7 evidence table
    └── gap-analysis-2026-12-04.md  this document
```

Deployed webroot (one Cloudflare Pages project, origin `https://actgrid.pages.dev`):

```
/                         React site (index.html, assets/)
/agents/                  nsDeploy bundle (built with --site-url https://actgrid.pages.dev/agents)
/agents/agent-manifest.json
/agents/actgrid.network.json
/agents/links.json
/agents/runtime/…         browser runtime incl. sandbox-worker.js
/agents/.well-known/…     optional discovery metadata
```

**Public network URL:** `https://actgrid.pages.dev/agents/actgrid`. Following WAW §3.2 step 1, the last path segment is the network name and the manifest sits at the parent path.

The peer probe is a second Pages project on a different origin, for example `https://actgrid-peer.pages.dev/agents/actgrid_peer_probe`.

### 5.3 Interfaces

| Interface | Consumer | Contract | Authority |
|---|---|---|---|
| `GET /agents/agent-manifest.json`, `GET /agents/actgrid.network.json`, `GET /agents/links.json` | Any browser runtime or peer site | WAW §3.3 (§1.2–§1.4 above) | Public, CORS `*`, no credentials |
| `POST /mcp`: read tools (`get_experiment_status`, `get_experiment_results`, `compare_experiments`, `inspect_execution_trace`, `explore_boundary`, `generate_research_report`) | Our agents, peers' copies of our agents, external MCP clients | MCP Streamable HTTP; Plan M4.3.4 argument types | Public; CORS `*`; published experiments only |
| `POST /mcp`: proposal tools (`validate_experiment`, `create_experiment`) | As above | As above, plus `idempotency_key` | Public, quota-limited (if Q2 = A) |
| `POST /mcp`: `run_experiment` | As above | As above | Bearer token **and** `allow_agent_start` (Plan P5). Refused in hosted read-only mode. |
| `/api/*` REST | React site | Plan M4.3.3 | Plan M4.3.3; CORS limited to own origin |
| LLM router (`llm_router.base_url`, `byok_router`) | nsDeploy runtime | OpenAI-compatible chat completions (WAW §1.2; M0 finding 4) | Decision Q1 |
| Researcher approval | Human only | `POST /api/experiments/{id}/approve` with a bearer token | Never exposed as a tool |

### 5.4 Execution flows

**Flow A: a visitor uses the public site (W2, W3).**

1. The visitor opens `/`, chooses **Agent panel**, and the iframe loads `/agents/`.
2. nsDeploy fetches the manifest, then the network. It validates the network with neuro-san and stops on any error.
3. The visitor asks: "What did ref-grid-1 find?"
4. The orchestrator delegates to `research_analyst`, which proposes the MCP call `get_experiment_results`.
5. nsDeploy asks for consent for the Render origin, then calls `/mcp`.
6. The service reads `published/ref-grid-1/` and returns a typed result, wrapping any sandbox text as `untrusted_content`.
7. The analyst answers with `[exp:…]` citations. The trace panel shows the router, the origins contacted, the tool calls and the consent decisions (WAW §5, "Observable execution").

**Flow B: the supervised research loop (Spec §3.4 and Phase 4 exit).**

1. The visitor states a research goal.
2. `experiment_designer` calls `validate_experiment`, then `create_experiment`. This stores a *proposal* only (Q2).
3. The researcher, locally or through the token-protected Studio, reviews and approves the proposal, and ticks "allow agent start".
4. The run happens on the researcher's machine with the subject-model key (Plan M5.4.2).
5. The researcher exports and publishes the results. The public site then serves them through Flow A.

**Flow C: a peer site uses ActGrid (W4–W6; Deliverable 5, "invocation by other sites").**

1. The peer network lists `https://actgrid.pages.dev/agents/actgrid` as a tool, or binds it through `links.json`.
2. When the peer's agent calls it, the peer visitor's runtime asks for consent and fetches our manifest. It selects `actgrid` by exact name, fetches and validates our network, and runs our three agents **in the peer visitor's browser on the peer's router** (WAW §3.2 step 2).
3. Our agents call our `/mcp` from the peer's origin. This requires G2.
4. Only the front agent's answer returns. No private context passes (G5).

**Flow D: ActGrid uses a peer (W4–W6 in the other direction).**

`cartographer_orchestrator` holds the symbolic link `peer_probe`, resolved by `/agents/links.json`. The probe answers a fixed question, such as "echo the requested experiment ID". This shows outbound composition, cycle stopping (the probe links back to ActGrid) and key isolation.

**Flow E: an external MCP agent.**

An MCP client connects to `https://<render>/mcp` and calls the same tools. This is the inbound route for external agents that do not use a browser. It is documented in `network/README.md` with a sample client configuration.

### 5.5 Deployment strategy

| Component | Host | Build | Notes |
|---|---|---|---|
| Site and runtime | Cloudflare Pages, project 1 | GitHub Actions (Linux): `npm ci && npm run build` (web); `python scripts/build_network.py` (nsDeploy at a pinned commit); `assemble_site.py` | `_headers`: `/agents/*.json` gets CORS `*`; `/agents/runtime/sandbox-worker.js` keeps nsDeploy's CSP; site pages get `script-src 'self'`, `nosniff` and `frame-ancestors 'self'` |
| Peer probe | Cloudflare Pages, project 2 | Same job; `nsdeploy --static-bundle --mock-llm` is acceptable for the probe | Exists only to demonstrate W4–W7 |
| API and MCP | Render (free web service) | `render.yaml` (Plan M5.4.3) | Read-only for runs. Proposals per Q2. No subject-model key. CORS split per G2. |
| Default inference | Per Q1 | — | The key is never in a public file |
| Experiment execution | Researcher's machine | `scripts/run_experiment.py` | Unchanged; Spec §6.3 backend execution |

The deployment order matters because each component needs the URL of the one before it:

1. Render API.
2. Build the network with `ACTGRID_MCP_URL`.
3. Pages project 1.
4. Pages project 2, which links to project 1.
5. Rebuild project 1 with the link to project 2.
6. Run `validate_network.py` against both.

### 5.6 Optional whole-network inbound facade

nsDeploy's application-hosted mode serves `/mcp` as a facade that runs the *whole network* for an external caller. It requires the caller's BYOK headers (nsDeploy README, "BYOK guarantee").

This is **not required**. WAW lists inbound hosted execution as an extension (§7, "A2A discovery and hosted execution"). External agents are already served by our research-tool MCP endpoint (Flow E).

Recommendation: leave `agent_mcp.available = false` (truthful) and mention the facade as future work. Revisit it only if the assessment explicitly requires "invoke the network as an agent" rather than "invoke its capabilities".

------------------------------------------------------------------------

## 6. Requirements-to-Implementation Matrix

Status: ✅ done · 🟡 planned in M2–M5 · 🔶 planned but deficient · ❌ missing

| Req | Requirement | Source | Implementation (path) | Milestone | Status | Verification |
|---|---|---|---|---|---|---|
| D1.1 | Public `agent-manifest.json` with `networks[].{name, front_man, hocon}` | WAW §3.3 | nsDeploy output → `/agents/agent-manifest.json` | M4a | 🟡 | `validate_network.py` manifest checks |
| D1.2 | `llm_router` metadata that works | WAW §3.3, §4 | `build_network.py` router flags per Q1 | M4b | ❌ G1 | W2 |
| D1.3 | Peer policy declared | WAW §3.3 | nsDeploy default `peer_policy.mode = "open"` | M4a | 🟡 | Manifest check |
| D1.4 | Resolved, data-only network JSON | WAW §2, §2.2 | `network/actgrid.hocon` → `actgrid.network.json` | M4a | 🟡 | `validate_network.mjs` (no includes or substitutions left) |
| D1.5 | At least two agents (three per Spec) with unique names, descriptions and instructions | WAW §2.1; Spec §3.2 | `network/actgrid.hocon` | M4 | 🟡 | neuro-san `validateNetwork` |
| D1.6 | Invocation schemas on callable agents and tools | WAW §2.1 | `function.parameters` in HOCON; MCP tool `inputSchema` from Pydantic | M4a | ❌ G4 | Validator; schema lint |
| D1.7 | Private-context rules declared (deny by default) | WAW §2.1, §5 | `allow` declarations in HOCON | M4a | ❌ G5 | W6 |
| D1.8 | Passes the neuro-san validators | WAW §3.1 | `scripts/validate_network.mjs` | M4a | ❌ G7 | CI job |
| D1.9 | CORS `*` on public artefacts; HTTPS | WAW §3.3, §3.4 | `web/public/_headers` | M5 | 🟡 | `validate_network.py` with a foreign `Origin` header |
| D1.10 | `links.json` published | WAW §3.3 | `network/links.json` → `/agents/links.json` | M4b | 🔶 (empty in spike) | W4 |
| D2.1 | Browser runtime executes the network in JavaScript | WAW §3; Spec §6.2 item 4 | nsDeploy runtime under `/agents/runtime/` | M4a | 🟡 | W2 |
| D2.2 | Reproducible runtime build | Spec §7.4 item 6 | `.github/workflows/build.yml`, pinned nsDeploy commit | M4a | ❌ G8 | CI artefact |
| D2.3 | Bounded execution limits configured | WAW §3.1 | nsDeploy composition limits; network settings | M4b | ❌ | W7 over-budget |
| D3.1 | Human interface: five sections, trace viewer, heat map | Spec §2.1 | `web/src/pages/*` | M4 | 🟡 | Plan M4.6 interface checks |
| D3.2 | Interface invokes the network | Spec §6.2 item 5 | `AgentPanel.tsx` → `/agents/` | M4 | 🔶 G9 | Flow A demonstration |
| D3.3 | Agent interface: MCP tools | Spec §3.6 | `api/mcp_server.py` | M4 | 🟡 | `tests/integration/test_mcp.py` |
| D3.4 | Agent workflow completes on the public URL | Spec Phase 4 exit, §7.4 item 2 | Proposal tools enabled in hosted mode (Q2) | M4b | ❌ G3 | Flow B demonstration |
| D3.5 | Supervised approval cannot be bypassed by any entry route | Spec §3.5; Plan P5 | Service-layer gates; no approve tool | M4 | 🟡 | API and MCP tests |
| D4.1 | Default inference path | WAW §4 | Q1 | M4b | ❌ G1 | W2 |
| D4.2 | BYOK settings UI; key stays local; deletable | WAW §4; Spec §6.4 | nsDeploy BYOK profiles (built in) | M4b | 🔶 (P7 excludes it) | W5 |
| D5.1 | Network uses its own website's capabilities | Deliverable 5; WAW §2.1 | MCP to `/mcp` | M4 | 🟡 | W3 |
| D5.2 | Network can be loaded and invoked by another site | WAW §3.2 | Correct site base; CORS `*`; MCP CORS `*` | M4b | ❌ G2, G6 | W4 (peer → ActGrid) |
| D5.3 | Network can invoke another site | WAW §3.2 | `links.json` → `actgrid_peer_probe` | M4b | ❌ G6 | W4 (ActGrid → peer) |
| D5.4 | Consent, key isolation and private-context isolation at peers | WAW §3.2, §4, §5 | nsDeploy built-ins; our configuration | M4b | ❌ | W5, W6 |
| D5.5 | Fail-closed demonstrations | WAW §5, §6 | Invalid network, cycle, budget, denied origin | M5 | ❌ G7 | W7 evidence table |
| D5.6 | External (non-browser) agents can invoke capabilities | Spec §6.3 last paragraph | `/mcp` on Render | M4 | 🟡 | MCP client smoke test |
| D5.7 | Write outcomes reported accurately; no blind retry | WAW §3.1, §5 | Idempotency keys in MCP tools | M4 | ❌ G10 | Unit test |
| D6.1 | Public HTTPS deployment URL | Deliverable 6 | Cloudflare Pages and Render | M5 | 🟡 | `validate_network.py` remote run |
| D6.2 | Secrets never in public files | WAW §4; Spec §6.4 | Key scan in `build_network.py` | M4 | 🟡 | Scan output |
| D6.3 | CSP; no third-party scripts | WAW §4 | `_headers`; bundled Plotly | M5 | 🔶 G11 | Header check |
| R-Eng | Research engine (sandbox, evaluator, controller, statistics, boundary) | Spec §3.3, §4–§5 | `engine/*` | M1–M3 | ✅ (M3 live runs pending) | `pytest`; live experiments |
| R-Pub | Published, verifiable experiment records | Spec §7.4 item 6 | `scripts/export_published.py`, `reproduce.py` | M5 | 🟡 | Plan M5.6 |

------------------------------------------------------------------------

## 7. Does the Current Plan Reach the Deliverable? (Task F)

**No, not as written.** M2–M5 would produce a deployed research site with an nsDeploy bundle. However:

- That bundle would fail W2, because no working default router is published.
- Peers would be blocked by CORS from using its tools (W4).
- The agent could not complete the research workflow on the public URL.
- None of W4–W7 would be demonstrated.

The project would therefore satisfy Spec §7.4 items 1–6 but not item 7 ("a conforming, publicly reachable agent network"), and only partly deliverables 4 and 5.

### 7.1 Revised milestone plan

| Milestone | Scope | Exit criterion | Est. effort |
|---|---|---|---|
| **M3 (close)** | Run the live reference grid and the adaptive experiment (paid, researcher-approved, run locally) | Records exist for publication | As planned |
| **M4** (Plan, amended) | Backend, MCP server and interface as in the Plan, with these changes: CORS split (G2); proposal tools public and quota-limited per Q2 (G3); idempotency keys (G10); the `untrusted_content` wrapper; AgentPanel same-origin iframe (G9) | Plan M4 acceptance; MCP tests cover the CORS split and idempotency | Plan, + about 1 h |
| **M4a, new: conforming network build** | `network/actgrid.hocon` with `function.parameters`, MCP descriptors, explicit empty `allow` and `llm_config` hints (G4, G5). `build_network.py` with `--site-url`. `validate_network.mjs` running neuro-san's validator (G7). Linux CI build with pinned nsDeploy (G8). Close open item V1. | The CI artefact passes the validator and the §1.2 manifest checks; key scan clean; W1 and W3 pass on a local static server | About 3 h |
| **M4b, new: inference and interoperability** | Default router per Q1 (G1). Turn on nsDeploy's built-in BYOK and reverse P7 for the network model only. Per-network execution limits. `actgrid_peer_probe` network and `links.json` binding in both directions (G6). | W2, W4, W5 and W6 pass locally across two loopback origins (for example ports 8080 and 8081) | About 3 h |
| **M5** (Plan, amended) | As planned. Add: second Pages project; deployment order of §5.5; `validate_network.py` extended to W1–W7 with screenshots of the consent, BYOK and failure dialogs; CSP (G11); `network/README.md` with invocation instructions for peer sites and MCP clients | W1–W7 evidence table in `docs/architecture/network.md` against the **public** URLs; Plan M5 acceptance | Plan, + about 2 h |

### 7.2 Revised order and cut-line under the 6 December deadline

| Window | Work |
|---|---|
| 4 Dec, evening | Answer Q1 and Q2. **M4a.** It has the fewest dependencies and turns the spike into a conforming network. |
| 5 Dec, morning | M3 live runs in the foreground (you start them). In parallel: M4 backend and MCP, including the G2, G3 and G10 changes. |
| 5 Dec, afternoon | **M4b**, then the M4 interface (Studio, Boundary Explorer, trace viewer, agent panel). |
| 6 Dec | M5: deploy in the §5.5 order, W1–W7 against public URLs, documentation, video. |

**Cut-line (what to drop first, in order):**

1. Analytics and Reports pages.
2. `compare_experiments` and the analyst narrative.
3. The Overview, reduced to static text.
4. The automated W7 script (replace it with manual screenshots).

**Do not cut:** W1–W6, the CORS split, the default inference path or the public agent panel. Together these *are* the deliverable.

------------------------------------------------------------------------

## 8. Decisions Needed

**Q1. How is the network model funded for visitors without their own key?**

| Option | What it means | Conforms to W2? | Cost and risk |
|---|---|---|---|
| **A (recommended)** | Publisher-funded default router: a small same-origin proxy (a Cloudflare Pages Function or a Render route) that forwards to one free or cheap OpenAI-compatible model. The key is held as a host secret. It has a rate limit and a daily spending cap. BYOK is also offered. | Yes | Small spend; a cap is essential; key custody on the host |
| B | Default router points to the free-tier provider that nsDeploy suggests, with no publisher key. Visitors must enter a key. | Doubtful. WAW §4 conforms without BYOK only if the default path runs. A path that needs a key is not a default. | None; assessment risk |
| C | `--mock-llm` default (deterministic, keyless), plus BYOK for real runs | Technically runs. A mock router is unlikely to be accepted as "the site's default model". | None; credibility risk |

**Q2. May the public network create experiment proposals?**

- **A (recommended):** Yes. `validate_experiment` and `create_experiment` are public and quota-limited. They store proposals only and never spend model credit. Approval and running stay with you.
- **B:** No. The public network is read-only, and Flow B is shown only in the video from a local instance.

Two smaller items for confirmation:

- **Q3.** Confirm that the inbound whole-network MCP facade (§5.6) is out of scope, and that external agents are served by the research-tool `/mcp` endpoint.
- **Q4.** Confirm Cloudflare Pages for both origins. Any two HTTPS origins will do.
