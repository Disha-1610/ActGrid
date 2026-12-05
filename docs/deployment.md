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

# 4. Webroots: root _headers (CORS, CSP with hashed inline scripts), favicon; checks run automatically
python scripts/assemble_site.py --api-origin https://<api> --primary-origin https://<site> --peer-origin https://<peer>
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

The browser suites (`tests/browser/drive.mjs`, `drive_w2.mjs`, `drive_web.mjs`) read their targets from `tests/browser/targets.mjs` (prepared 5 December 2026, E2). With no settings they use the loopback values, unchanged; the loopback rehearsal after the change gave the recorded results (33/34 with B3 FAIL, 11/11, 8/8). For the public run, set:

```
ACTGRID_TEST_SITE=https://<site>  ACTGRID_TEST_PEER=https://<peer>  ACTGRID_TEST_API=https://<api>
ACTGRID_TEST_EXPERIMENT=diag-p4t4-2026-12-04     # published record; ref-grid-1 exists only locally
ACTGRID_TEST_TOKEN=<researcher token>            # drive_web.mjs only; never written to evidence
node tests/browser/drive_w2.mjs <chrome> <out>/w2
node tests/browser/drive_web.mjs <chrome> <out>/web
```

Chrome then resolves only those three hosts (and 127.0.0.1); public origins must be HTTPS and distinct. No assertion changed. Checks that also need the server-side MCP call log (B3, B4, B9, B13, B16, B24, B25) report **UNVERIFIED**, never PASS, when no log is available, because the public API runs without `ACTGRID_CALL_LOG`.

**Open before A4 (decisions for the deployment review):**

1. `drive.mjs` drives the keyless **mock-router** build of ActGrid (B1 expects `browser://mock`; B2, B6, B7 and B13 rely on the deterministic mock model). The deployed `/agents/` network uses the default-model proxy, whose mock mode returns text without tool calls, so these checks cannot pass against it. Option: also publish the identical agent graph built with `--mock-llm` at a separate path (for example `/agents-rehearsal/`, selected with `ACTGRID_TEST_AGENTS_PATH`), clearly labelled as a rehearsal build. WAW Tenet 3 allows the router to change without changing the graph.
2. B11 (invalid network stopped) needs the deliberate fixture `tests/browser/fixtures/bad/` at `https://<peer>/bad/`, with CORS. The peer upload in A3 does not include it yet.
3. Server-side evidence for the UNVERIFIED checks: either accept browser-side evidence only, or enable a call log on the API for the acceptance window (needs a protected read route; not implemented).
4. `drive_web.mjs` R3 creates, approves and runs one experiment through the public API (scripted dry run, no model, USD 0). It writes to the public service.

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
