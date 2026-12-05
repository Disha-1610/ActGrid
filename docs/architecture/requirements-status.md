# ActGrid Requirements Status (Live Checklist)

**Updated:** 5 December 2026 (after the readiness audit corrections)\
**Matrix:** the 32 rows of `gap-analysis-2026-12-04.md` §6.\
**Local completion record:** `m4b-m5-local-completion-2026-12-05.md`.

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
| D1.1 | Public manifest | TESTED | B1; `validate_network.py` S2 (local HTTP). Public W1 pending. |
| D1.2 | Working `llm_router` metadata | TESTED (mock proxy) | Deployment build declares the proxy (`proxy: true`) and `byok_router`; P1, P2 with the proxy in mock mode. Live answer needs paid inference. |
| D1.3 | Peer policy declared | TESTED | B12 (denied origin) |
| D1.4 | Resolved, data-only network JSON | TESTED | `validate_network.mjs` (N15); S2, S3 |
| D1.5 | Three agents with descriptions and instructions | TESTED | B1, B2; S3 |
| D1.6 | Invocation schemas | TESTED | Validator N9–N11. MCP input schemas are now self-contained (no `$ref`), so browser clients keep every tool. |
| D1.7 | Private-context rules, deny by default | TESTED | B19–B22, B20p, B22p, B21u; N13–N20 |
| D1.8 | Passes neuro-san validators | TESTED | `validate_network.mjs` ALL PASS; rebuilt from a clean copy. GitHub Actions on `main`: latest run 47542697331 succeeded (5 December 2026, commit `17c0d15`). An earlier packaging failure was fixed in commit `bdba4fe` (run 47486776175). |
| D1.9 | CORS `*` on public artefacts; HTTPS | TESTED (local) | S2, S4, A1 over HTTP with a foreign Origin. HTTPS needs deployment. |
| D1.10 | `links.json` published | TESTED (local) | S2, S4. Public W4 pending. |
| D2.1 | Browser runtime runs the network | TESTED | Real API run 6: 33/34 (B3, see below); stub regression run 5: 34/34 |
| D2.2 | Reproducible runtime build | TESTED | Clean-copy build and rehearsal reproduce every result. CI builds the patched runtime and both networks from a clean checkout (latest run 47542697331, commit `17c0d15`). |
| D2.3 | Bounded execution limits | TESTED | B7, B12b; public budget limits; proxy caps |
| D3.1 | Five-section interface, trace viewer, heat map | TESTED | `web/`; website suite R1 (all pages under the deployed CSP), R2 (heat map → runs → verified trace) |
| D3.2 | Interface invokes the network | TESTED (local) | Agents page embeds `/agents/` (R6); agent turns B2, B13 |
| D3.3 | MCP tools | TESTED | `test_api.py`; `validate_network.py` M1 over HTTP |
| D3.4 | Agent workflow on the public URL | BLOCKED | Needs deployment and a live model. The browser propose call (B3) cannot be made by the mock model. |
| D3.5 | Approval cannot be bypassed by any entry route | TESTED | REST 401 without token; MCP role split; `run_experiment` needs token and `allow_agent_start`; read-only mode refuses every write (`test_read_only_mode`); website flow R3 |
| D4.1 | Default inference path (proxy) | TESTED (mock) / BLOCKED (live) | `api/proxy.py`, 20 tests; P1–P3 in the browser. Live mode needs paid inference (your approval). |
| D4.2 | BYOK UI; key stays local | TESTED | K1–K6: key upgrades to `byok_router`, never reaches the proxy, API or peer, absent from peer storage and URL |
| D5.1 | Network uses its own site's capabilities | TESTED (partial) | Real API: status and analysis endpoints called from the browser (B2, B4, B16); propose endpoint listed but not called (B3, mock limitation) |
| D5.2 | Loadable by another site | TESTED (loopback) | B14–B16; public W4 pending |
| D5.3 | Invokes another site | TESTED (loopback) | B5, B6; public W4 pending |
| D5.4 | Consent, key isolation, private context at peers | TESTED (loopback) | B5, B8, B9, B24, B25, B20–B22; K3–K5, P4 |
| D5.5 | Fail-closed demonstrations | TESTED (loopback) | B7, B10, B11, B12, B12b; public W7 pending |
| D5.6 | External MCP clients | TESTED | `/mcp` tests; M1 over HTTP |
| D5.7 | Accurate write outcomes; no blind retry | TESTED | Idempotency (REST, MCP); unknown outcomes never re-run; browser retry R4 |
| D6.1 | Public HTTPS URL | BLOCKED | Deployment not authorised |
| D6.2 | No secrets in public files | TESTED | Build key scan; assembly check; S3 |
| D6.3 | CSP; no third-party scripts | TESTED (local) | Root `_headers` with per-route CSP (hash-allowed inline scripts); R1 and B18 show no violation; patch T1 removes the runtime's third-party tokenizer fetch (L1) |
| R-Eng | Research engine | TESTED | `pytest` 341 passed (5 December 2026, after the audit corrections). M3 NOT RUN for this submission (researcher's decision, 5 December 2026). |
| R-Pub | Published, verifiable records | TESTED | `reproduce.py`, `export_published.py`, read-only API: 10 tests. Two live **exploratory diagnostic** experiments (Nemotron, 17 runs) exported to `published/` after verification. No M3 results exist. |

**Accepted: 0 of 32.** No row can be ACCEPTED before W1–W7 run on public URLs.

## Acceptance checks W1–W7

| Check | Local rehearsal (5 December 2026, clean copy) | Public |
|---|---|---|
| W1 | PASS (B1; S1–S3) | UNTESTED |
| W2 | PASS with the proxy in **mock** mode (P1–P3). Not live evidence. | UNTESTED (live proxy needs paid inference) |
| W3 | PARTIAL: status and analysis endpoints PASS; propose endpoint not called by the mock model (B3 FAIL against the real API; PASS against the stub) | UNTESTED (needs a live model) |
| W4 | PASS (B5, B6, B14–B16; S4) | UNTESTED |
| W5 | PASS (B24, B25; K1–K6; P4) | UNTESTED |
| W6 | PASS (B19–B22, B20p, B22p, B21u; R2) | UNTESTED. R2 on the public site will use the published diagnostic records (`published/`), since no M3 records exist. |
| W7 | PASS (B7, B9–B12b) | UNTESTED |

## Milestone gates

| Milestone | State |
|---|---|
| M4a | **Signed off (offline scope)**, 5 December 2026 (`m4a-plan` §11) |
| M4b | **Locally complete**: API, website, proxy (mock), BYOK, idempotency tested. Live items await approval. |
| M3 | **NOT RUN for this submission** (researcher's decision, 5 December 2026). Hypotheses fixed in `docs/research/m3-hypotheses.md`; R6–R9 deferred until M3 is authorised. |
| M5 | **Prepared locally**: reproduction, export, read-only mode, site assembly, HTTP validator, deployment documents. Deployment not authorised. |
