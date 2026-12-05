# M4b and M5: Local Completion Record

**Date:** 5 December 2026\
**Scope:** the unpaid local work authorised on 5 December 2026 (website, real-API integration, default proxy and BYOK, M5 preparation, documentation, local test suites, clean-copy build and local W1–W7 rehearsal).\
**Not done (needs separate authorisation):** commit, push, deployment, live model calls, paid or quota-consuming inference.

## 1. What Was Built

| Area | Files | Notes |
|---|---|---|
| Website | `web/` (React 19.2.3, Vite 7.3.0, TypeScript 5.9.3) | Overview, Experiment Studio, Boundary Explorer, Analytics, Reports, Agents. Hash routes. Token in `sessionStorage` only. |
| API integration | `api/` | Real FastAPI service used by the website and the agents; scripted execution by default |
| Default proxy and BYOK | `api/proxy.py`; nsDeploy patch Q1; `scripts/build_network.py --proxy-url` | Proxy modes disabled, mock and live; live refuses to start without key, cap, prices and an https upstream |
| Runtime patch T1 | `patches/nsdeploy/0001-actgrid-runtime-fixes.patch` | Stops the runtime's third-party tokenizer download (§3.2) |
| Reproduction | `scripts/reproduce.py`, `scripts/export_published.py`, `published/` | Plan M5.4.1–M5.4.2 |
| Read-only mode | `ACTGRID_READ_ONLY=1` | Optional hosted profile; every write route and write tool refused |
| Site assembly | `scripts/assemble_site.py` | Root `_headers` with CORS and per-route CSP, favicon, checks |
| HTTP validator | `scripts/validate_network.py` | Same checks for the rehearsal and the public deployment |
| Deployment | `render.yaml`, `docs/deployment.md` | Prepared only |
| Documents | `docs/research/limitations.md`, `docs/submission.md` (draft), `network/README.md`, `patches/nsdeploy/README.md`, `requirements-status.md` | |

## 2. Deviations from the Implementation Plan

| Plan | Implemented | Reason |
|---|---|---|
| React 18 with Plotly heat map | React 19 with a hand-written SVG heat map | No third-party chart library on a page that shares its origin with BYOK keys (gap analysis G11); smaller bundle; same encodings (observed solid, predicted hatched, boundary outlined, held-out dotted) |
| Hosted API read-only | Read-only is an option; the default hosted profile accepts public proposals and runs scripted dry runs only | A read-only host cannot accept the agents' proposals that W3 needs. No paid run can execute on the host either way. |
| `scripts/validate_network.py` writes `docs/architecture/network.md` | Writes a JSON evidence file | Evidence files are kept under `docs/architecture/evidence/` |

## 3. Defects Found and Fixed During the Rehearsal

### 3.1 MCP tool schemas used `$ref`

The browser's MCP adapter could not use `$ref`/`$defs` in the propose tools' input schemas. The advertised schemas are now self-contained (`portable_schema` in `api/mcp_server.py`). Server-side validation is unchanged.

### 3.2 Third-party tokenizer download (patch T1)

With a real router, LangChain's token counter downloaded `https://tiktoken.pages.dev/js/<encoding>.json` in the visitor's browser. Two consequences: every visitor would contact a third party, and when the download failed, LangChain retried with back-off for about a minute, so each turn stalled. Patch T1 refuses that download inside the runtime's fetch wrapper with a non-retryable error; LangChain falls back to its own estimate. Checks P2 and L1 cover it.

### 3.3 Proxy CORS preflight

The browser's OpenAI SDK sends `x-stainless-*` headers, which the proxy's preflight did not allow, so every keyless model call failed in the browser. On `/llm/` routes only, and only for the site's own origins, the preflight now allows a fixed pattern of SDK headers; the proxy never reads or forwards them. Test: `test_sdk_headers_allowed_only_for_site_on_llm_routes`.

### 3.4 Open: B3 cannot pass with the mock model against the real API

The deterministic mock model passes the user's sentence as each tool's arguments. Against the stub (which accepted any value) B3 passed; against the real API, the adapter rejects a string `proposal` before sending, so the propose endpoint is listed but never called. B3 is **not** weakened: it stays FAIL in the real-API run and is recorded as needing a live model (W3).

## 4. Test Results (5 December 2026)

| Suite | Environment | Result | Evidence |
|---|---|---|---|
| `python -m pytest -q` | Working tree | 338 passed | — |
| `python -m pytest -q` | Clean copy (tracked and untracked files only, no ignored files) | 338 passed | — |
| HTTP checks `validate_network.py` | Loopback, real API, assembled sites | 8/8 | `evidence/m5-validate-network-local.json` |
| Browser B-suite | Real API, assembled sites with CSP | 33/34 (B3, §3.4) | `evidence/m4b-browser-real-api-run6.json` |
| Browser B-suite | Stub MCP (regression of M4a) | 34/34 | `evidence/m4a-browser-run5-stub-regression.json` |
| W2/W5 suite | Proxy-router site, proxy **mock** mode | 11/11 | `evidence/m4b-w2-w5-browser-rehearsal.json` |
| Website suite | React site, real API, deployed CSP | 8/8 | `evidence/m4b-web-researcher-suite.json` |
| Same four suites | Clean copy, rebuilt from scratch | Identical results | — |

Every browser run blocks all non-loopback hosts. No model provider was called; the only external attempt (the BYOK request to `api.openai.com` with a dummy key) is observed and fails to resolve by design (L1).

## 5. Local W1–W7 Rehearsal

| Check | Result | Notes |
|---|---|---|
| W1 | PASS | B1; S1–S3 |
| W2 | PASS (mock) | P1–P3 with the proxy in mock mode. **Not live evidence.** |
| W3 | PARTIAL | Status and analysis endpoints called from the browser; propose endpoint not called (§3.4) |
| W4 | PASS | B5, B6, B14–B16; S4 |
| W5 | PASS | B24, B25; K1–K6; P4 |
| W6 | PASS | B19–B22, B20p, B22p, B21u; R2 |
| W7 | PASS | B7, B9–B12b |

These are local results. Under the agreed rules they do not count towards acceptance, which requires the public HTTPS deployment (`requirements-status.md`).
