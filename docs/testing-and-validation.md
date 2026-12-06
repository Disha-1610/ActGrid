# Testing and Validation

**Updated:** 6 December 2026

This document describes how ActGrid is tested, what the public acceptance run showed, and where the evidence is kept. A **structural** check tests the software, files and protections without a real model. A **live-model** check needs real model inference. Mock-mode results are never counted as live evidence.

## 1. Automated Tests (`tests/`)

| Folder | Covers |
|---|---|
| `tests/unit/` | Schemas, intervals, summaries, surrogate, acquisition, strategies, replay, network build, site assembly, validator client, A4 harness |
| `tests/integration/` | Controller, CLI, boundary search, reproduction, REST and MCP API, proxy, remote call log |
| `tests/evaluation/` | Sandbox and evaluator, cost ceiling, model adapter, and the simulated agent used by the search tests |
| `tests/browser/` | Browser suites run against real sites (section 3); not part of `pytest` |

```
pip install -e ".[dev,api]"
python -m pytest -q --ignore=tests/browser
```

Result on 6 December 2026: **410 passed**. The network-build tests need the pinned nsDeploy clone ([README](../README.md#quick-start)); without it they are skipped. No test calls a model.

**Continuous integration.** The GitHub Actions workflow `build` runs on every push to `main`: it installs the project, builds the patched runtime and both networks from a clean checkout, and runs the tests. It has no deployment step.

## 2. Build Checks

| Check | Command | What it verifies |
|---|---|---|
| Network build | `scripts/build_network.py` | The compiled network, manifest fields, secret scan, patch presence |
| Network validator | `node scripts/validate_network.mjs <network.json> --self-test` | 30 conformance and safety checks (for example R0 and D6–D8) |
| Site assembly | `scripts/assemble_site.py --public …` | `_headers` and favicon at the webroot, CORS on public files, a CSP on every page, no third-party script, no secrets, no mock router in production |
| HTTP validator | `scripts/validate_network.py --site … --peer … --api …` | S1–S4 (site and peer files), A1–A2 (API CORS and credentials), M1 (MCP endpoints), P1 (proxy status) |

## 3. Browser Suites (`tests/browser/`)

| Suite | Checks | Notes |
|---|---|---|
| `drive.mjs` | B1–B28: loading, delegation, MCP calls, consent, peer calls, cycles, fail-closed cases, private context, UI path, console and stream hygiene | Public run used `/agents-rehearsal/`, the same agent graph with the mock router |
| `drive_w2.mjs` | P1–P4 (default proxy), K1–K6 (BYOK key isolation), L1 | Runs on `/agents/` |
| `drive_b1_prod.mjs` | B1p: the production bundle at `/agents/` loads in a fresh browser; name, front man, three agents, interface, and router equal to the public manifest's. B1r: no POST request | Read-only; B1 in `drive.mjs` needs the mock router and cannot judge `/agents/` |
| `drive_web.mjs` | R1–R7: every page under the CSP, Explorer traces, researcher workflow, idempotent retry, token handling | R3 is **state-changing** and needs approval |

`tests/browser/run_suite.py` runs a full local rehearsal on loopback addresses. Public targets are set with `ACTGRID_TEST_SITE`, `ACTGRID_TEST_PEER` and `ACTGRID_TEST_API` ([deployment.md §4](deployment.md)).

## 4. Public Acceptance (A4, 6 December 2026)

| Run | Result |
|---|---|
| `validate_network.py` on the public URLs | 8 passed, 0 failed |
| `drive.mjs` with the temporary server call log | 33 passed, **1 failed (B3)** |
| `drive_w2.mjs` | 11 passed, 0 failed |
| `drive_web.mjs` including R3 (approved) | 8 passed, 0 failed |
| `drive_b1_prod.mjs` on `/agents/` (and on the peer as a negative control) | 2 passed, 0 failed (negative control failed as required) |
| Cleanup (call log removed, token rotated, test record cleared) | Verified |

**B3 failed as the runbook predicts:** the mock model cannot build a valid proposal, so the agents never call the `propose` endpoint. W3 therefore needs a live model.

| WAW check | Public result | Kind |
|---|---|---|
| W1 Manifest and network load and validate | PASS (S1–S3 and B1p on `/agents/`) | Structural |
| W2 Keyless visitor gets a model answer | **Outstanding**: answered by the mock proxy only (P2) | Live-model |
| W3 Agents call all three role endpoints | **Outstanding**: B3 failed in mock mode | Live-model |
| W4 Cross-site loading and calling | PASS (B5, B6, B14–B16, S4) | Structural |
| W5 Consent and key isolation | PASS (B24, B25, K1–K6) | Structural |
| W6 Private context and verified evidence | PASS (B19–B22, B21u, R2) | Structural |
| W7 Fail-closed cases | PASS (B7, B9–B12b) | Structural |

Evidence files and the run note: [architecture/evidence/m5-a4-public-run-2026-12-06.md](architecture/evidence/m5-a4-public-run-2026-12-06.md). Requirement-by-requirement state: [requirements-status.md](architecture/requirements-status.md).

## 5. Known Testing Limitations

- **Cloudflare error 1010.** The Pages edge refuses Python's default `Python-urllib` client name. `validate_network.py` therefore sends its own (`tests/unit/test_validate_network_client.py`). The first public validator run used a wrapper to do the same ([deployment.md §5](deployment.md)).
- **Stale cache of `/agents-rehearsal/`.** After the rehearsal build was removed, some edge nodes still served cached copies. A one-time read-only recheck is scheduled for 14 January 2027; until it passes, the rehearsal URLs are not claimed to be inaccessible.
- **R3 changes public state** and clears only on the next API restart.
