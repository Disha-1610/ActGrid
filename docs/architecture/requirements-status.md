# ActGrid Requirements Status (Live Checklist)

**Updated:** 6 December 2026 (after the public acceptance run, A4)\
**Matrix:** the 32 rows of `gap-analysis-2026-12-04.md` §6.\
**Local completion record:** `m4b-m5-local-completion-2026-12-05.md`.\n**Public run record:** `evidence/m5-a4-public-run-2026-12-06.md` (public = `https://actgrid.pages.dev`, `https://actgrid-peer.pages.dev`, `https://actgrid-api.onrender.com`; proxy in mock mode).

**States:**

- **NOT STARTED:** no work has been done.
- **IMPLEMENTED:** code or configuration exists.
- **TESTED:** passes local or offline tests.
- **ACCEPTED:** passes its acceptance verification in the acceptance environment. For every row verified by W1–W7, that environment is the public HTTPS deployment.
- **BLOCKED:** cannot proceed without an approval or an earlier step.

Completion is counted from ACCEPTED rows only. Simulated and mock-mode results are local evidence only; they are never counted as live acceptance.

## Requirements

| Req | Requirement | State | Evidence and next step |
|---|---|---|---|
| D1.1 | Public manifest | PARTIAL (W1) | Public S2 on `/agents/` (JSON, CORS `*`). The browser load-and-validate check B1 ran on `/agents-rehearsal/`, not `/agents/`, so W1 is not complete. Next: B1 on `/agents/`. |
| D1.2 | Working `llm_router` metadata | TESTED (mock proxy) | Deployment build declares the proxy (`proxy: true`) and `byok_router`; P1, P2 with the proxy in mock mode. Live answer needs paid inference. |
| D1.3 | Peer policy declared | ACCEPTED | Public B12 (denied origin) |
| D1.4 | Resolved, data-only network JSON | ACCEPTED | `validate_network.mjs` (N15) on the deployed build; public S2, S3 |
| D1.5 | Three agents with descriptions and instructions | ACCEPTED | Public S3, B1, B2 |
| D1.6 | Invocation schemas | TESTED | Validator N9–N11. MCP input schemas are now self-contained (no `$ref`), so browser clients keep every tool. |
| D1.7 | Private-context rules, deny by default | ACCEPTED | Public B19–B22, B20p, B22p, B21u; N13–N20 |
| D1.8 | Passes neuro-san validators | TESTED | `validate_network.mjs` ALL PASS; rebuilt from a clean copy. GitHub Actions on `main`: latest run 47542697331 succeeded (5 December 2026, commit `17c0d15`). An earlier packaging failure was fixed in commit `bdba4fe` (run 47486776175). |
| D1.9 | CORS `*` on public artefacts; HTTPS | ACCEPTED | Public S2, S4, A1 over HTTPS with a foreign Origin |
| D1.10 | `links.json` published | ACCEPTED | Public S2, S4 |
| D2.1 | Browser runtime runs the network | ACCEPTED | Public B1, B2, B13, B14; console and stream checks B18, B23, B26 |
| D2.2 | Reproducible runtime build | TESTED | Clean-copy build and rehearsal reproduce every result. CI builds the patched runtime and both networks from a clean checkout (latest run 47542697331, commit `17c0d15`). |
| D2.3 | Bounded execution limits | ACCEPTED | Public B7, B12b; public budget limits; proxy caps (P1) |
| D3.1 | Five-section interface, trace viewer, heat map | ACCEPTED | Public R1 (every page under the deployed CSP), R2 (heat map → runs → verified trace) |
| D3.2 | Interface invokes the network | ACCEPTED | Public R6 (Agents page embeds `/agents/`); B13 (typed request, consent, answer, with server-side log) |
| D3.3 | MCP tools | ACCEPTED | `test_api.py`; public M1 |
| D3.4 | Agent workflow on the public URL | BLOCKED | Deployed; needs a live model (A5). Public B3 FAIL: the mock model cannot make the propose call. |
| D3.5 | Approval cannot be bypassed by any entry route | ACCEPTED | Public: approval route 401 without or with a wrong token; 403 for credentials from the peer origin (A2); R3 full workflow with the token; MCP role split (M1) |
| D4.1 | Default inference path (proxy) | TESTED (mock) / BLOCKED (live) | Public P1–P3 with the proxy in mock mode. Live mode needs A5 (approval and provider credit limit). |
| D4.2 | BYOK UI; key stays local | ACCEPTED | Public K1–K6 |
| D5.1 | Network uses its own site's capabilities | TESTED (partial) | Public, with server-side log: status and analysis endpoints called (B4, B16); propose endpoint not called (B3 FAIL, mock limitation) |
| D5.2 | Loadable by another site | ACCEPTED | Public B14, B15, B16 |
| D5.3 | Invokes another site | ACCEPTED | Public B5, B6 |
| D5.4 | Consent, key isolation, private context at peers | ACCEPTED | Public B5, B8, B9, B24, B25 (server-side log), B20–B22; K3–K5, P4 |
| D5.5 | Fail-closed demonstrations | ACCEPTED | Public B7, B10, B11, B12, B12b |
| D5.6 | External MCP clients | ACCEPTED | `/mcp` tests; public M1 |
| D5.7 | Accurate write outcomes; no blind retry | ACCEPTED | Idempotency (REST, MCP); public R4 |
| D6.1 | Public HTTPS URL | ACCEPTED | `https://actgrid.pages.dev`; public S1 |
| D6.2 | No secrets in public files | ACCEPTED | Build key scan; assembly check; public S3 |
| D6.3 | CSP; no third-party scripts | ACCEPTED | Public S1 (CSP and nosniff), R1 and B18 (no violation); patch T1 removes the third-party tokenizer fetch |
| R-Eng | Research engine | TESTED | `pytest` 341 passed (5 December 2026, after the audit corrections). M3 NOT RUN for this submission (researcher's decision, 5 December 2026). |
| R-Pub | Published, verifiable records | TESTED | `reproduce.py`, `export_published.py`, read-only API: 10 tests. Two live **exploratory diagnostic** experiments (Nemotron, 17 runs) exported to `published/` after verification. No M3 results exist. |

**Accepted: 22 of 32** (6 December 2026). Not accepted: D1.1 is partial (W1: B1 ran on the rehearsal build only); D1.2, D4.1 and D3.4 need a live model (A5); D5.1 is partial (B3); D1.6, D1.8, D2.2, R-Eng and R-Pub are tested by build and offline checks that have no public acceptance step.

## Acceptance checks W1–W7

| Check | Local rehearsal (5 December 2026, clean copy) | Public (6 December 2026) |
|---|---|---|
| W1 | PASS (B1; S1–S3) | **PARTIAL**: S1–S3 PASS on `/agents/`; B1 PASS only on the rehearsal build (`/agents-rehearsal/`), which is not a complete public acceptance check |
| W2 | PASS with the proxy in **mock** mode (P1–P3). Not live evidence. | **OUTSTANDING**: P1–P3 pass in mock mode only; needs A5 |
| W3 | PARTIAL: status and analysis endpoints PASS; propose endpoint not called by the mock model | **OUTSTANDING**: B3 FAIL (mock model); needs A5 |
| W4 | PASS (B5, B6, B14–B16; S4) | **PASS** (B5, B6, B14–B16 with server-side log; S4) |
| W5 | PASS (B24, B25; K1–K6; P4) | **PASS** (B24, B25 with server-side log; K1–K6; P4) |
| W6 | PASS (B19–B22, B20p, B22p, B21u; R2) | **PASS** (B19–B22, B20p, B22p, B21u; R2 on the published diagnostic records) |
| W7 | PASS (B7, B9–B12b) | **PASS** (B7, B9 with server-side log, B10–B12b) |

## Milestone gates

| Milestone | State |
|---|---|
| M4a | **Signed off (offline scope)**, 5 December 2026 (`m4a-plan` §11) |
| M4b | **Complete and deployed**: API, website, proxy (mock), BYOK, idempotency. Live items await A5. |
| M3 | **NOT RUN for this submission** (researcher's decision, 5 December 2026). Hypotheses fixed in `docs/research/m3-hypotheses.md`; R6–R9 deferred until M3 is authorised. |
| M5 | **Deployed** (6 December 2026) with the proxy in mock mode; public acceptance run and cleaned up. Live inference (A5) deferred. |
