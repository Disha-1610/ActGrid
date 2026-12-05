# ActGrid Deployment Runbook (M5)

**Status:** prepared and rehearsed locally on 5 December 2026. **Nothing has been deployed.** The source is already on a public GitHub repository (`https://github.com/Disha-1610/ActGrid`), and CI passes on `main`. Every step marked 🔒 needs the researcher's explicit authorisation first.

| Component | Host | Plan | Address (to be assigned) |
|---|---|---|---|
| Primary site: React website at `/`, ActGrid agents at `/agents/` | Cloudflare Pages | Free | `https://<site>` |
| Peer site: `actgrid_peer_probe` at `/agents/` | Cloudflare Pages (second project, second origin) | Free | `https://<peer>` |
| API, role MCP endpoints, default-model proxy | Render web service (`render.yaml`) | Free | `https://<api>` |

## 1. Approvals and Costs

| # | Action | Exact effect | Expected cost | Approval needed |
|---|---|---|---|---|
| A1 | 🔒 Commit and push the audit corrections | `main` was last pushed on 5 December 2026 (commit `17c0d15`; CI run 47542697331 succeeded). This step pushes only the later corrections, and CI re-runs | USD 0 (public repository, GitHub Actions free minutes) | "Commit and push" |
| A2 | 🔒 Create the Render service from `render.yaml` and set its secrets | Public API at `https://<api>`, scripted execution only, proxy in **mock** mode | USD 0 (free instance; sleeps after 15 minutes idle; disk is ephemeral) | "Deploy the API" |
| A3 | 🔒 Create the two Cloudflare Pages projects and upload `site/primary` and `site/peer` | Two public HTTPS origins | USD 0 (free plan) | "Deploy the sites" |
| A4 | 🔒 Run the public W1–W7 acceptance (§4) | Browser and HTTP checks against the public URLs; with the proxy in mock mode, W2 is **not** live evidence | USD 0 | "Run public acceptance" |
| A5 | 🔒 Switch the proxy to live (`ACTGRID_PROXY_MODE=live`) | Visitors without a key get answers from the pinned model through the publisher's key | Listed price of the pinned free model: USD 0.00. Consumes the account's free-model quota (recorded on 4 December 2026 as 50 requests a day). The nominal cap (`ACTGRID_PROXY_DAILY_CAP_USD=0.50` at USD 0.10/0.40 per million tokens) bounds volume. | "Enable the live default model", plus the upstream key and a model that supports tool calls (§5). Before A5, run the one-request tool-call check `python scripts/toolcall_check.py --approve-live-call` (separate approval) |
| A6 | M3 live experiments (reference grid, adaptive) | **Not run for this submission** (researcher's decision, 5 December 2026). Deferred until a suitable quota is available and M3 is authorised; R6–R9 are decided then | — | Not requested |
| A7 | 🔒 Deploy the published records | `published/` now holds two verified exploratory diagnostic experiments (Nemotron, 17 runs). They are served with the API source in A2; no further export is needed | USD 0 | Included in "Deploy the API" |

No step needs a paid plan. If the free-model quota cannot be raised in time, the only paid alternative is to pin a paid model; that changes `configs/models/hosted-v1.json`, and therefore every new `config_id`, and needs its own decision and price.

## 2. Build (local, no cost)

```
# 1. nsDeploy runtime, pinned and patched
git -C ../nsdeploy rev-parse HEAD     # 1a3d3ba8241b01c308ca519c2594db7c04d9a6db
git -C ../nsdeploy apply patches/nsdeploy/0001-actgrid-runtime-fixes.patch
(cd ../nsdeploy/runtime-build && npm ci --ignore-scripts && npm run build)

# 2. Agent networks with the public URLs
python scripts/build_network.py actgrid --proxy-url https://<api>/llm/v1 --agent-model <proxy model> \
    --mcp-base https://<api> --peer-url https://<peer>/agents/actgrid_peer_probe --site-url https://<site>/agents
python scripts/build_network.py peer-probe --mock-llm --primary-url https://<site>/agents/actgrid --site-url https://<peer>/agents
node scripts/validate_network.mjs network/dist/actgrid/actgrid.network.json --self-test

# 3. Website, built against the public API
(cd web && npm ci && VITE_API_BASE=https://<api> npm run build)

# 3b. Rehearsal build for A4 only: the SAME agent graph with the keyless mock router (no model, no cost)
python scripts/build_network.py actgrid --mock-llm --mcp-base https://<api> \
    --peer-url https://<peer>/agents/actgrid_peer_probe --site-url https://<site>/agents-rehearsal \
    --out network/dist-rehearsal/actgrid

# 4. Webroots: root _headers (CORS, CSP with hashed inline scripts), favicon; checks run automatically.
#    /agents/ = production (proxy router); /agents-rehearsal/ = mock build (noindex); peer /bad/ = B11 fixture.
#    --public refuses a mock-router /agents/ build and requires --production-bundle; the rehearsal build must
#    equal production in the complete network definition except model configuration (llm_config).
python scripts/assemble_site.py --public --api-origin https://<api> --primary-origin https://<site> --peer-origin https://<peer> \
    --production-bundle network/dist/actgrid --rehearsal-bundle network/dist-rehearsal/actgrid
```

`assemble_site.py` exits 1 if any check fails: `_headers` and `favicon.ico` at the webroot, CORS `*` on the manifest, network JSON and `links.json`, a CSP on every HTML route, no external script, every inline script hash-allowed, and no secret patterns.

## 3. Deploy (🔒 A2, A3)

1. Render: create the service from `render.yaml`. Set `ACTGRID_ALLOWED_ORIGINS=https://<site>`, a new random `ACTGRID_RESEARCHER_TOKEN` (32+ characters), and `ACTGRID_PROXY_MODEL` equal to `--agent-model`. Leave `ACTGRID_PROXY_MODE=mock` until A5.
2. Pages: upload `site/primary` to the primary project and `site/peer` to the peer project. Pages reads `_headers` only at the webroot; the assembly already places it there.
3. If an address differs from the one built in, rebuild (§2) and upload again; the URLs are part of the network JSON.

## 4. Public Acceptance (🔒 A4)

```
python scripts/validate_network.py --site https://<site> --peer https://<peer> --api https://<api> \
    --out docs/architecture/evidence/m5-validate-network-public.json
```

The browser suites (`tests/browser/drive.mjs`, `drive_w2.mjs`, `drive_web.mjs`) read their targets from `tests/browser/targets.mjs`. With no settings they use the loopback values, unchanged. Chrome resolves only the named hosts (and 127.0.0.1); public origins must be HTTPS and distinct. No assertion was changed for the public run.

### 4.1 Temporary A4 settings on the API (🔒 part of A4)

| Setting (Render dashboard) | Value | Purpose |
|---|---|---|
| `ACTGRID_RESEARCHER_TOKEN` | a **new** random value of 32+ characters, generated for A4 only | Dedicated A4 researcher token; used by R3 only |
| `ACTGRID_CALL_LOG_REMOTE` | `1` | Turns on the temporary call log (`api/test_call_log.py`) |
| `ACTGRID_CALL_LOG_EXPIRES` | ISO 8601 time with zone, at most 24 hours ahead, e.g. `2026-12-06T18:00:00Z` | Hard end of recording and of the route |
| `ACTGRID_CALL_LOG_TOKEN` | a **different** random value of 32+ characters | Read-only log token; grants nothing else |

**Start-up behaviour.** Fail-closed (the service refuses to start): switch on with the expiry or log token missing, a malformed or zone-less expiry, an expiry more than 24 hours ahead, a log token shorter than 32 characters or equal to the researcher token. Fail-safe (log off, warning, service starts): an expiry that has passed, or a leftover expiry or log token with the switch off. A forgotten cleanup therefore never stops the API.

**What is recorded.** Only MCP `tools/call` requests that passed the API's policy checks (origin, credentials, read-only, size) and that the MCP app accepted (2xx) within a session it issued. Each entry holds a sequence number, time, endpoint, tool name and `sha256(mcp-session-id)`. **No tool arguments, raw session IDs, IP addresses, headers or bodies are kept.** Bodies are buffered only up to the service's body limit (413 beyond it, also for chunked bodies). Memory only, at most 5,000 entries (then 409).

**Reading it.** `GET /api/test/call-log` with the log token only. The researcher token is refused there, and the log token is refused everywhere else. Responses carry `Cache-Control: no-store`, no CORS grant, and a random **process-instance ID** that changes on every restart, redeploy or crash.

**Trust boundary (per-run correlation).** The session ID is generated by the server and cannot be guessed, so forged or unrelated requests cannot be counted as the test browser's. `drive.mjs` counts only entries whose session hash matches a session ID its own browser received, as observed through DevTools. Nothing the client chooses for itself (User-Agent, custom headers) is used. Limits:

1. The harness's own observation of its browser is trusted.
2. Whoever holds a session ID (the test browser, the server, the TLS terminators at Render and Cloudflare) could add calls to that session.
3. The log shows that tool calls were accepted in sessions the test browser opened, not which agent made them. The local file log has the same limit.

### 4.2 Running the suites

```
export ACTGRID_TEST_SITE=https://<site> ACTGRID_TEST_PEER=https://<peer> ACTGRID_TEST_API=https://<api>
export ACTGRID_TEST_EXPERIMENT=diag-p4t4-2026-12-04     # published record; ref-grid-1 exists only locally
ACTGRID_TEST_AGENTS_PATH=/agents-rehearsal/ ACTGRID_TEST_CALL_LOG=remote ACTGRID_TEST_LOG_TOKEN=<log token> \
    node tests/browser/drive.mjs <chrome> <out>/b
node tests/browser/drive_w2.mjs <chrome> <out>/w2
ACTGRID_TEST_ALLOW_WRITES=1 ACTGRID_TEST_TOKEN=<A4 researcher token> \
    node tests/browser/drive_web.mjs <chrome> <out>/web                               # STATE-CHANGING (R3)
```

Tokens are passed only through the environment and are never written to evidence files.

- **`drive.mjs` (issue 1):** drives `/agents-rehearsal/`, the mock-router build of the same graph. With `--public`, the assembly refuses a mock `/agents/` build. It also refuses a rehearsal build whose complete network definition differs from production in anything other than `llm_config`. `/agents/` is never replaced. The rehearsal path carries `X-Robots-Tag: noindex` and is evidence for the mechanism checks (W4–W7) only. W1–W3 are judged on `/agents/`.
- **B11 (issue 2):** the peer site always carries the invalid-network fixture at `/bad/`, with CORS and `noindex`. The assembly checks it.
- **Server-side checks (issue 3):** with `ACTGRID_TEST_CALL_LOG=remote`, B3, B4, B9, B13, B16, B24 and B25 read the log through `tests/browser/call_log_client.mjs`. The suite **stops** if the log cannot be read, has overflowed or expired, or the process-instance ID changes mid-run. A reset log is never read as "no calls". Without the log these checks report **UNVERIFIED**, never PASS. Before A4, this mode can be rehearsed locally with a real browser: `python tests/browser/run_remote_log.py --out <dir> --repeat 5 --negative-control` runs `drive.mjs` against a loopback API with continuous unrelated traffic, checks that no unrelated entry is attributed in any check window, verifies that a restart aborts the run, and includes a negative control that must detect contamination. Its loopback override is refused for public targets.
- **R3 (issue 4):** in public mode `drive_web.mjs` refuses to start without `ACTGRID_TEST_ALLOW_WRITES=1` and a 32+ character researcher token. This is a safety interlock in the harness, not an access control; the API's own token checks are unchanged. R3 creates, approves, runs (scripted, no model, USD 0), reports and **publishes** one experiment titled `[A4-TEST] Website acceptance (scripted, delete after A4)`, approved by `a4-acceptance-test`. The evidence file records `state_changing: true` and the experiment id.

### 4.3 Cleanup after A4 (🔒 same approval)

1. In the Render dashboard, delete `ACTGRID_CALL_LOG_REMOTE`, `ACTGRID_CALL_LOG_EXPIRES` and `ACTGRID_CALL_LOG_TOKEN`. If any is forgotten, the API still starts: an expired or switched-off log stays off with a warning.
2. Replace `ACTGRID_RESEARCHER_TOKEN` with a new random value. The A4 researcher token then opens nothing.
3. Restart the service. This clears the in-memory log and the `[A4-TEST]` records: `ACTGRID_RUNS_ROOT=published` is on Render's temporary disk, so a restart restores the repository's `published/` exactly.
4. Verify:
   - `GET https://<api>/api/test/call-log` returns 404;
   - `GET /api/experiments` lists no `[A4-TEST]` record;
   - the old researcher token gets 401 on an approval route.
5. To remove `/agents-rehearsal/`, rebuild and upload the primary site without `--rehearsal-bundle`. The peer's `/bad/` fixture is **always** part of the peer site (B11 needs it); it is labelled `noindex`, holds no code, and removing it means deleting `bad/` from `site/peer` by hand before upload.

| WAW check | Evidence required on the public URLs |
|---|---|
| W1 | Manifest and network load and validate in a fresh browser (B1; S1–S3) |
| W2 | A keyless visitor gets a model answer through the proxy. **Live only after A5**; a mock answer is not W2 evidence. |
| W3 | The agents call all three role endpoints, including `validate_experiment` (B3). Needs a live model, because the mock model cannot build a proposal. |
| W4 | The peer origin loads ActGrid's agents and ActGrid calls the peer (B5, B6, B14–B16) |
| W5 | Consent before any third-party contact; a BYOK key reaches only the visitor's provider (B24, B25, K1–K6) |
| W6 | Private context and evidence: B19–B22, B21u; a published cell traces to a verified run (R2) |
| W7 | Fail-closed cases: cycle, decline, unknown network, invalid network, denied origin, budget (B7, B9–B12b) |

## 5. Known Constraints

- **Free Render instance:** sleeps when idle (first request about 30–60 seconds); the disk is ephemeral, so public proposals are lost on restart. Published records are part of the deployed source and survive.
- **Proxy model:** the agents need a model that supports tool calls through the OpenAI chat-completions format. Whether the pinned free model does so through OpenRouter has not been verified (no live call was authorised). Verify it in A5 with one call before W2.
- **B3 locally:** the deterministic mock model passes the user's sentence as the `proposal` argument; the browser adapter rejects it against the real schema before sending. Only a real model can complete W3's propose step.
- **Runtime limits** are fixed by nsDeploy (12 peer calls, 48 agent invocations, 180 seconds per query).
