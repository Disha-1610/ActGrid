# ActGrid Patch to nsDeploy

| Item | Value |
|---|---|
| Patch | `0001-actgrid-runtime-fixes.patch` |
| Applies to | nsDeploy commit `1a3d3ba8241b01c308ca519c2594db7c04d9a6db` only |
| Size | 4 files, 115 insertions, 16 deletions, 17 hunks (5 December 2026, after Q1 and T1) |
| Status | Local patch. Intended as the upstream proposal once reporting is approved. Not yet reported. |
| Evidence | `docs/architecture/m4a-runtime-findings-2026-12-04.md` (R1.1, R4, R5); `docs/architecture/m4a-plan-2026-12-04.md` §8–§11; browser suites `docs/architecture/evidence/m4b-*.json` |

## What it changes

Every changed line in the nsDeploy sources is marked `ACTGRID PATCH`.

| Defect | File | Change |
|---|---|---|
| **D8** MCP SSE streams leak across turns | `runtime-build/vite.config.mjs` | A new `exposeMultiServerMcpClient` build plugin exports the package's own bundled `MultiServerMCPClient` as `NsdeployMultiServerMCPClient`. It **fails the build** if the class is missing, so a runtime without the fix cannot be produced. This is the same technique nsDeploy already uses for `BaseToolFactory`. |
| D8 | `runtime-build/neuro-san-session.mjs` | Records every `MultiServerMCPClient` when it loads its tools, and exports `closeMcpSessions()`, which closes them. Closing ends each transport and its SSE stream. No session `DELETE` is sent, because `getClient()` would re-initialise connections; a stateful server expires the session itself. |
| D8 | `nsdeploy/runtime/ts-package/engine.js` (`runTurn`) | Calls `closeMcpSessions()` in the turn's `finally`, and notes `mcp_sessions_closed` in the trace. |
| **D7** consent fails open | `nsdeploy/runtime/ts-package/engine.js` (`requestConsent`) | Returns `"decline"` when no consent hook is attached, when the hook throws, or when it returns anything other than `"allow"` or `"always"`. Previously the default, and an empty answer, both meant allow. |
| **D6** demo credential | `nsdeploy/runtime/ui.js` | The stock UI no longer injects `sly_data.backend_token = "demo-customer-token-123"` on every turn. |
| **Q1** publisher-funded default router | `nsdeploy/runtime/ts-package/engine.js` (`selectTopRouter`, `selectPeerRouter`, `assertRouterKey`, `_compile`) | A manifest may declare `llm_router.proxy: true`: the declared proxy then needs no visitor key. A visitor's own key (BYOK) always goes to `byok_router`, never to the proxy. A peer network always runs on the **caller's** router, with the caller's proxy flag; a peer manifest cannot set it. |
| Q1 | `nsdeploy/runtime/ui.js` (`needsByok`, `validateConfiguredModel`) | The settings panel does not demand a key when the active router is the declared proxy. |
| **T1** third-party tokenizer fetch | `nsdeploy/runtime/ts-package/engine.js` (`_observeModelCalls`) | LangChain's token counter downloads tokenizer tables from `tiktoken.pages.dev` in the visitor's browser. The fetch wrapper refuses it with an error carrying status 404, which LangChain's AsyncCaller does not retry, so no third party is contacted and LangChain uses its own token estimate. Without T1, an offline or blocked fetch stalled every real-router turn for about a minute (found by the W2 rehearsal, P2). |
| Error hygiene | `nsdeploy/runtime/ts-package/engine.js` (`_scheduleTool`, `sanitizeToolResult`) | Removes JavaScript stack frames from tool results before they reach the model, and through it the user. The full text goes to `console.debug` for developers. |

Not included: the local Windows build fix for D1 (`vite.config.mjs`, `chunkFor`). Linux CI does not need it.

## Apply, verify, reverse

```
git -C <nsdeploy> rev-parse HEAD                       # must print 1a3d3ba8241b01c308ca519c2594db7c04d9a6db
git -C <nsdeploy> apply --check patches/nsdeploy/0001-actgrid-runtime-fixes.patch
git -C <nsdeploy> apply patches/nsdeploy/0001-actgrid-runtime-fixes.patch
cd <nsdeploy>/runtime-build && npm ci --ignore-scripts && npm run build
git -C <nsdeploy> apply --reverse patches/nsdeploy/0001-actgrid-runtime-fixes.patch   # to undo
```

**Enforcement:**

- `scripts/build_network.py` refuses to build unless the clone is at the pinned commit and the patch reverse-applies cleanly, which means it is applied.
- After building, it checks the bundle for the patch markers and for the absence of the demo token (`patch_errors`).
- `scripts/validate_network.mjs --self-test` checks D6, D7 and D8 in the built bundle.
- The bundle check also requires the Q1 and T1 markers. The browser suites exercise Q1 and T1 at run time (`tests/browser/drive_w2.mjs`: P1–P4, K1–K6, L1).
- CI (`.github/workflows/build.yml`) applies and verifies the patch before building the runtime.
