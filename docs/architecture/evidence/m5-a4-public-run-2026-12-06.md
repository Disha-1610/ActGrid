# A4 public run, 6 December 2026 (partial)

Targets: primary `https://actgrid.pages.dev` (deployment `862d1c38-9b2c-421f-8512-af2fc807bd29`), peer `https://actgrid-peer.pages.dev` (deployment `9eb591ab-ef89-478a-8e5b-48527c0773d2`), API `https://actgrid-api.onrender.com`. Execution mode `scripted`; proxy mode `mock`; no live model was called.

| File | Suite | Result |
|---|---|---|
| `m5-validate-network-public.json` | `scripts/validate_network.py` | PASS 8, FAIL 0 |
| `m5-a4-browser-drive-public.json` | `tests/browser/drive.mjs`, `ACTGRID_TEST_AGENTS_PATH=/agents-rehearsal/` | PASS 27, FAIL 0, UNVERIFIED 7 |
| `m5-a4-w2-w5-browser-public.json` | `tests/browser/drive_w2.mjs` | PASS 11, FAIL 0 |

**Deviation.** The Cloudflare Pages edge refused Python's default `Python-urllib` User-Agent with error 1010 (HTTP 403) on both sites. Browsers and curl received HTTP 200. `validate_network.py` was therefore run unchanged through `m5-a4-run-validate-wrapper.py`, which sets only the User-Agent to `actgrid-acceptance/1.0`. No assertion was changed.

**Not yet complete.**

- The 7 UNVERIFIED checks (B3, B4, B9, B13, B16, B24 and B25) need the temporary call log (deployment.md §4.1). It was not enabled for this run.
- R3 (`drive_web.mjs`, state-changing) was not run.
- W2 and W3 need live inference (A5). P2 in `drive_w2.mjs` was answered by the mock proxy and is not W2 evidence.

## Second run with the remote call log (same day)

`ACTGRID_CALL_LOG_REMOTE=1` (expiry `2026-12-07T06:00:00Z`) with a dedicated A4 researcher token and a separate log token, both passed only through the environment. File: `m5-a4-browser-drive-public-calllog.json`. Result: **PASS 33, FAIL 1**.

- B4, B9, B13, B16, B24 and B25 now PASS with server-side confirmation.
- **B3 FAIL**: the logged calls reached `analysis` and `status` but not `propose`. This is the expected mock-mode result (deployment.md §4, W3 and "B3 locally"): the mock model cannot build a valid proposal, so `validate_experiment` is never called. W3 stays open until A5.

## R3: researcher workflow (state-changing, approved by the researcher)

`tests/browser/drive_web.mjs` with `ACTGRID_TEST_ALLOW_WRITES=1` and the A4 researcher token from the environment. File: `m5-a4-web-researcher-public.json`. Result: **PASS 8, FAIL 0** (R1–R7, R3b). Created, approved, ran (scripted, USD 0), reported and published `exp_f0f4e36a_d8730d`, titled `[A4-TEST] Website acceptance (scripted, delete after A4)`. The restart in the §4.3 cleanup removes it.

## Cleanup (deployment.md §4.3), verified

After the researcher removed the three `ACTGRID_CALL_LOG_*` settings, rotated `ACTGRID_RESEARCHER_TOKEN` and restarted the service: `GET /api/test/call-log` returned 404 with and without the former log token; `GET /api/experiments` listed 2 experiments, none `[A4-TEST]`; `exp_f0f4e36a_d8730d` returned 404; the A4 researcher token received 401 on an approval route.

## Follow-up: validator User-Agent fixed

`scripts/validate_network.py` now sends its own User-Agent (regression test `tests/unit/test_validate_network_client.py`; deployment.md §5). Rerun against the public URLs without the wrapper: PASS 8, FAIL 0. `m5-a4-run-validate-wrapper.py` is kept only as the record of how `m5-validate-network-public.json` was produced.

## Removal of `/agents-rehearsal/` (6 December 2026)

- Primary rebuilt without `--rehearsal-bundle` and with a static `404.html`; deployed as `c12091a9-839a-4190-9b7c-f5a02890f3d4` (peer unchanged, not uploaded). On that deployment every rehearsal path and an unknown path return 404; `/`, `/agents/`, the network JSON and the manifest return 200. Public validator: PASS 8, FAIL 0.
- Deployment `862d1c38-9b2c-421f-8512-af2fc807bd29` (which contained the rehearsal bundle) deleted after that verification; its address returns 404. Rollback target: `bc4c219e-e8b2-4477-8403-f27d8acaf9cb`.
- **Open:** some Cloudflare edge nodes still served the cached `/agents-rehearsal/links.json` (`CF-Cache-Status: HIT`, `s-maxage=604800`); no purge is available on `*.pages.dev`. Expected to expire by 13 December 2026, when it is to be rechecked (deployment.md §5). The rehearsal URLs are not claimed inaccessible until then.

## W1 completion: production B1 on `/agents/` (6 December 2026)

`drive.mjs` B1 requires the mock router (`browser://mock`), so it cannot pass on the production bundle; a run of the unchanged `drive.mjs` on `/agents/` failed B1 for that reason alone (and its mock-router assumptions made the other checks inapplicable). A separate read-only check, `tests/browser/drive_b1_prod.mjs` (B1p), applies the same conditions to `/agents/`, except that the router must equal the router declared by the public manifest, fetched outside the browser. B1 in `drive.mjs` is unchanged.

| File | Target | Result |
|---|---|---|
| `m5-b1-production-public.json` | `https://actgrid.pages.dev/agents/` | **B1p PASS** (12 of 12 conditions), B1r PASS (no POST request: no model, proxy or MCP call) |
| `m5-b1-production-negative-control-peer.json` | `https://actgrid-peer.pages.dev/agents/` (wrong network) | B1p **FAIL** as required: name, front man, agent count, network JSON and router-mode conditions failed |

Observed on `/agents/`: network `actgrid`, front man `cartographer_orchestrator`, agents `cartographer_orchestrator`, `experiment_designer`, `research_analyst`; manifest router and active router both `https://actgrid-api.onrender.com/llm/v1`, equal to the public manifest; not mock; chat interface present; no console errors. SHA-256 of the served manifest and network JSON are recorded in the evidence file. W1 and D1.1 upgraded to ACCEPTED on this evidence.
