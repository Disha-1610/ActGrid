# M4a Runtime Findings: Shipped Static Bundle

**Date:** 4 December 2026\
**Scope:** What the browser actually runs in an nsDeploy `1a3d3ba` static bundle. Corrections to `m4a-plan-2026-12-04.md` (cited as "Plan") are made **after** this record and refer to it.\
**Method:**

- Code reading of the files served in `network/dist/actgrid/runtime/`. The line numbers below refer to those files.
- A static import trace from `index.js`, including dynamic imports.
- Browser evidence from the B-suite (Plan §8).

No external network, live model, deployment or commit was used.

------------------------------------------------------------------------

## R0. Which engine ships

The import graph traced from the page's entry point (`runtime/index.js` → `ts-package/index.js`) reaches:

`ts-package/engine.js`, `ts-package/agent-network.js`, `ts-package/composition.js`, `ts-package/generated-bridge.js`, `ts-package/generated/browser/*.mjs`, `ts-package/generated/neuro-san/neuro-san.mjs`, `ui.js`, `remote.js`, `trace.js`, `hocon.js`, `actions.js`, `byok.js`, `cruse*.js`, `kernel.js`, and small helpers.

It does **not** reach `runtime/engine.js`, `runner.js`, `mcp.js`, `llm.js` or `sandbox.js`. Those files are present in the bundle but never loaded.

`kernel.js` is reached **only** through `ui.js:8` (`import { ChatMessageType } from "./kernel.js"`). `filterSlyData`, `allowedDownstreamSly`, `allowedUpstreamSly` and `redactSlyData` are imported only by `engine.js` and `runner.js`, which are unreachable.

**Consequence:** every claim in the Plan that rests on `runtime/engine.js`, `runner.js` or `kernel.js` is withdrawn and re-derived below. That covers K2, D3, P1–P3, P6, boundaries B2, B3 and B5–B7, and the line references in D5.

In the shipped engine, agent execution, tool calls and private-context handling are performed by **neuro-san's own transpiled code** (`generated/neuro-san/neuro-san.mjs`), driven through `neuroSanSession()` (`generated/browser/neuro-san-session.mjs`). nsDeploy adds policy hooks around it.

------------------------------------------------------------------------

## R1. Private-context (`sly_data`) data flow in the shipped bundle

### R1.1 Source: the page injects a credential-shaped value

`ui.js:559`, inside the chat send handler:

```js
const stream = engine.streamTurn(text, { interaction, slyData: { backend_token: "demo-customer-token-123" } });
```

Every turn sent from the shipped UI starts with `sly_data = { backend_token: "demo-customer-token-123" }`. This is a hard-coded placeholder, not a secret. However:

- Plan boundary B1 ("the page passes none") is **false**.
- Private context is **not empty** by construction. Whether it leaves ActGrid depends entirely on the allow rules (R1.2).
- Any site that ships this UI and also configures a real `backend_token` elsewhere would be mixing a demo credential into a real path. ActGrid does not use `backend_token`.

`ts-package/engine.js` `runTurn` (line 1185) passes it unchanged as `request.sly_data` to `neuroSanSession().createSession(...).streaming_chat(request)`.

This is recorded as **defect D6**: the shipped UI injects a fixed demo credential into private context on every turn.

### R1.2 Outbound: caller → peer network

1. A call from an agent to a peer URL is an *external activation*. `create_agent_activation` (`neuro-san.mjs:85176`) passes the **calling agent's** spec and its current `sly_data` to `ExternalActivationPrepper.prepare_activation` (line 84788). The call sites are lines 83585 and 83893, where `l = this.get_agent_tool_spec()`.
2. `ExternalActivationPrepper._redact_sly_data` (lines 84794–84798) filters the caller's `sly_data` with `SlyDataRedactor(callingAgentSpec, ["allow.sly_data", "allow.to_downstream.sly_data"])`. **The rule that applies is the calling agent's own rule, not the front man's.** The key `allow.sly_data` also counts.
3. `SlyDataRedactor` is neuro-san's, so it accepts the **list, object and boolean** forms. `true` forwards everything. If no rule is present, nothing is forwarded.
4. `ExternalActivation.gather_input` (line 84772) attaches the filtered `sly_data` to the request only when it is non-empty.
5. The request reaches nsDeploy's partner session, `neuro-san-session.mjs` `streaming_chat` (lines 152–185). That calls `hooks.resolvePeer(url, {chain, request})` (`ts-package/engine.js` `_resolvePeer`, for consent, cycle, budget, policy, fetch and validation), then runs the peer network with neuro-san's `AsyncDirectAgentSession` **in the caller's tab**, passing the same `request`, including its `sly_data`.

**ActGrid's exposure.** `cartographer_orchestrator` declares `to_downstream.sly_data = []`. `experiment_designer` and `research_analyst` declare no rule, so they forward nothing. Of these, only the front man calls a peer. `backend_token` therefore does not reach the peer probe. This is shown in the browser by B20, with B21 as a positive control showing that the same path *would* carry it if allowed.

### R1.3 Inbound: peer → caller (corrects K2)

1. When the peer finishes, its front man's `sly_data` is filtered by **the peer's own** `allow.to_upstream.sly_data` (`neuro-san.mjs:85477`, `new I_(c, ["allow.to_upstream.sly_data"], false)`) and attached to the final `AGENT_FRAMEWORK` message.
2. The partner session yields that message to the caller (`neuro-san-session.mjs:171–181`). The text is rewritten by `hooks.peerAnswer`; the `sly_data` is **not** touched.
3. The caller's `ExternalActivation.build` (lines 84766–84768) filters what came back with `SlyDataRedactor(allow_from_downstream, ["sly_data"])`. `allow_from_downstream` is `allow.from_downstream` of the **calling agent's** spec (line 84790). If it is absent, nothing passes.
4. What passes is **merged into the calling agent's live `sly_data`**: the tool result carries `sly_data` (line 83896), and `Object.assign(this.tool_caller.get_sly_data(), o)` (line 83768) merges it.

**So K2 ("a called site can never return private data") is wrong for the shipped bundle.** Private data *does* return when the peer's `to_upstream` and the caller's `from_downstream` both allow it.

### R1.4 Why the inbound merge matters: credential and configuration injection

Merged `sly_data` is read later by:

- **MCP headers.** `McpToolCreator.create_tool` (line 82696) reads `sly_data.http_headers[url]` and sends those headers to that MCP server. A peer allowed to return `http_headers` could make ActGrid's later MCP calls carry headers the peer chose, for example an `Authorization` value.
- **LLM configuration.** `create_llm_with_fallbacks(this.llm_config, sly_data, …)` (line 83689) lets `sly_data` supply LLM configuration values for keys an agent marks as `"sly_data"`. ActGrid declares none.

**ActGrid's exposure.** No ActGrid agent declares `allow.from_downstream`, so nothing returned is merged. This must stay true. The validator now enforces it (§C below), and B22 shows that the probe releases nothing upstream.

**Not verified in the browser:** the caller-side `from_downstream` filter (R1.3 step 3) is not exercised with a positive control, because neither network produces returnable data without coded tools. It is verified **by code reading only**, and is treated as *unverified at run time*.

**Superseded on 5 December 2026 (Plan §11.3).** B21u now exercises the filter at run time without coded tools. The caller forwards its value downstream under a new key using the object form of `to_downstream`. The peer returns that key. The caller's merge happens only when its `from_downstream` rule allows the key: 0 merges without the rule, 1 merge with it. The finding is now **verified at run time**.

### R1.5 Peer origin versus peer agents

In fetch-and-run-locally composition, the peer **site** receives nothing beyond plain `GET` requests for its public files. Every agent runs in the caller's tab. "Exposure to the peer" therefore means exposure to the peer's **agent instructions** (run on the caller's model) and to the peer's **MCP servers**. Forwarded `sly_data` could reach those MCP servers through `http_headers`. This refines Plan boundary B2.

### R1.6 Trace

`ts-package/engine.js` `_traceMessage` (line 1233) records only text previews and tool fields. The peer `remote_call` span records only `user_message` (line 728, "sly_data is left out of the trace"). B19 checks in the browser that the `backend_token` value never appears in the exported trace.

------------------------------------------------------------------------

## R2. Defects re-assessed against the shipped bundle

| ID | Previous claim | Shipped-bundle finding | Status |
|---|---|---|---|
| D1 | Windows Vite chunking breaks the build | Unchanged. This is a build-time defect. | Stands (M0 evidence) |
| D2 | The keyword validator is mis-constructed, so empty description and instructions are accepted | `ts-package/generated/browser/neuro-san-network.mjs` in the bundle is **byte-identical** to the file `validate_network.mjs` loads (`cmp`), and it is the validator `agent-network.js` calls | **Stands** (verified against the shipped file) |
| D3 | `filterSlyData` throws on the object and boolean allow forms | `filterSlyData` is **not loaded** by the shipped bundle. neuro-san's `SlyDataRedactor` accepts all three forms. | **Withdrawn** for static bundles. It applies only to the legacy `runner.js` path, which is not shipped. |
| D4 | The builder crashes on `{url, tools}` MCP descriptors | Unchanged. This is a build-time defect. | Stands |
| D5 | Execution limits are hard-coded (`engine.js` lines 503–512) | Shipped values are in `ts-package/engine.js` `runTurn` (lines 1159–1168): 12 remote calls, 3 per peer, a 180-second deadline. `maxAgentCalls` is 48 by default (constructor, line 141) and can be set by the embedding page, not by the network. Cycles are stopped by `_resolvePeer`'s chain check. | **Stands**, re-anchored |
| D6 | — | The shipped UI injects `sly_data.backend_token = "demo-customer-token-123"` on every turn (`ui.js:559`) | **New** |
| D7 | — | Consent defaults to allow when no hook is attached (R5) | **New**; awaiting a decision |
| D8 | — | MCP sessions leak SSE GET streams across turns, causing connection-pool exhaustion (R4) | **New**; confirmed by intervention |

------------------------------------------------------------------------

## R4. MCP sessions leak SSE streams across turns (D8)

**Evidence:** browser run 1 (5 December 2026; `evidence/m4a-browser-run1-stub-sse-200.json`).

- After the 202 reply to `notifications/initialized`, the shipped MCP client (`StreamableHTTPClientTransport.send`, `neuro-san.mjs:77052`) cancels the reply body and calls `_startOrAuthSse`, which opens a `GET` SSE stream. The runtime does not close MCP sessions when a turn ends, so one stream per MCP endpoint stays open after every turn.
- Chrome's limit of 6 HTTP/1.1 connections per host, shared across tabs, was reached after two turns against ActGrid's three role endpoints. Further MCP requests queued indefinitely, and each queued call was cancelled by the client after 60 seconds.
- Answering `GET` with 405 removed the stall (run 2). This is recorded as **defect D8**. Remedies are in Plan §8.6 (M-1).

## R5. Consent defaults to allow when no hook is attached (D7)

`ts-package/engine.js` `requestConsent` (comment at line 188: "defaults to allow when no UI hook is attached (headless)") returns `"allow"` when `onConsent` is not a function. The standard page (`ui.js:845`) always attaches a hook. Any other embedding, whether headless, a custom UI, or a page that fails to attach the hook, would contact third-party origins **without asking**.

WAW §3.2 requires approval before each third-party contact, and requires that any relaxation result from an explicit user choice. This is recorded as **defect D7**. **Behaviour is unchanged, pending a decision.** The standard UI attaching a hook is **not** treated as making the default safe for other embeddings.

------------------------------------------------------------------------

## R3. Test-environment finding

- Python's `http.server` ignores `_headers`, so cross-origin manifest fetches were blocked in the first browser run. Cloudflare Pages applies `_headers` **only from the deployment root**.
- nsDeploy writes `_headers` inside the bundle folder (`agents/_headers`), with paths already prefixed `/agents/…` from `--site-url`.
- **M5 requirement:** the site-assembly step must place `_headers` at the webroot, merging it with the site's own headers.
- The test server applies only a root-level `_headers`, as Pages does. The test fixture copies `agents/_headers` to the root, mirroring the assembly step.

------------------------------------------------------------------------

## C. Corrections Made After This Record

1. **Plan K2 rewritten.** Private data can return when both sides allow it. ActGrid forbids `from_downstream` and must not depend on returned data.
2. **Plan §2 boundary table re-derived** from R1. B1 is corrected (D6). B3 is now "blocked by ActGrid policy; runtime filter verified by code only".
3. **D3 withdrawn; D5 re-anchored; D6 added.**
4. **`scripts/validate_network.mjs`:**
   - The profile check now forbids, on **every** agent:
     - any non-empty `allow.sly_data` or `allow.to_downstream.sly_data`, since ActGrid forwards no private context;
     - any `allow.to_upstream.sly_data`;
     - any `allow.from_downstream` (R1.4);
     - boolean `true` in any allow rule.
   - The list form is kept as ActGrid's own explicitness rule, not as a crash work-around.
   - Self-test cases that exercised `kernel.js` (D3, P1–P3, P6) are **removed**, because they tested code that does not ship. They are replaced by **D6** (the shipped `ui.js` still injects the demo token) and **R0** (the bundle's import graph does not reach `runner.js` or `engine.js`; if it ever did, the analysis would need redoing).
5. **Regression tests:** `tests/unit/test_network_build.py` covers the new profile rules, R0 and D6. The browser suite adds B19–B22.
6. **`network/README.md`** private-context section corrected.

No security check was relaxed. Every changed check is stricter or equal.
