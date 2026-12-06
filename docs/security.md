# Security Model

**Updated:** 6 December 2026

This document describes what ActGrid protects, how, and how each protection was tested. The operational detail is in [deployment.md §3.3–3.6](deployment.md).

## 1. What Is Protected

| Asset | Threat | Protection |
|---|---|---|
| Experiment execution and spending | An agent, visitor or injected text starts an experiment | Only the researcher's token can approve or run; the public host runs scripted experiments only |
| Researcher token | Theft through another origin or a log | Accepted only from the primary site's origin; never stored in files; rotated after tests |
| Visitor's model key (BYOK) | Leak to ActGrid, the proxy or a peer | The key stays in the browser and goes only to the visitor's provider |
| Private context (`sly_data`) | Leak between agents or sites | Every `allow` list is empty: nothing is forwarded or admitted |
| Publisher's model budget | Abuse of the default proxy | Mock mode now; when live, origin check, rate limits, token limit, daily cap and a provider credit limit |
| Website visitors | Injected or third-party scripts | A content security policy on every page; no third-party scripts |

## 2. Supervised Execution

- The public may **validate and propose** experiments, within quotas and budget limits. A proposal costs nothing and runs nothing.
- **Approval, running, publishing** and other write actions need the researcher's bearer token (REST) or the token plus an approved experiment (`run_experiment` on `/mcp`).
- The public API runs with `ACTGRID_EXECUTION_MODE=scripted`, so even an approved experiment makes no model call on the host.
- `ACTGRID_READ_ONLY=1` turns every write route and write tool off (403), for emergencies.

Public tests: approval without a token or with a wrong token returns 401; R3 exercised the full workflow from the site's origin.

## 3. Origins and Credentials

- `ACTGRID_ALLOWED_ORIGINS` is exactly `https://actgrid.pages.dev`: the only origin allowed to send credentials. Wildcards are refused at start-up.
- Routes without credentials (published records, MCP role endpoints, the network files) answer any origin, so other agentic sites can use them.
- A request from any other origin that carries an `Authorization` header is refused with 403 (validator check A2; tested from the peer origin).

## 4. Tokens

| Token | Grants | Rule |
|---|---|---|
| Researcher token | Approval and other researcher writes | 32+ random characters; set only in the Render dashboard |
| Call-log token | Read-only access to a temporary test log | Used only during public acceptance; must differ from the researcher token; removed afterwards |
| Provider key | Upstream model calls for the proxy | Only after A5; never sent to a browser |

During the 6 December 2026 acceptance run, a dedicated test token was used and then rotated; afterwards the old token received 401.

## 5. Agents and Untrusted Content

- Text from the sandbox and from peer sites reaches agents inside an `untrusted_content` field, and agents are told to treat it as data. This depends on the model obeying.
- The **structural** guarantees do not depend on the model: each agent can reach only its role's MCP endpoint; the server enforces the split; no agent can approve or start an experiment; private context is neither forwarded nor admitted.
- At worst, an agent following injected text could give a misleading answer or create an unwanted **proposal**. It cannot run anything.

## 6. Cross-Site Interaction

- The visitor is asked before any contact with another origin (B5, B8). Declining, or no consent handler, means no contact (B9, B24, B25).
- A peer network runs on the caller's model router and cannot change it (P4, K4).
- Cycles, unknown or invalid networks, disallowed origins and over-budget calls are refused (B7, B10–B12b).

## 7. Website Hardening

- `_headers` sets a CSP on every page, `X-Content-Type-Options: nosniff`, a referrer policy and a permissions policy. Inline scripts are allowed only by hash. The sandbox worker has no network access.
- Missing paths return a static 404 page with its own strict CSP.
- Builds and assembly scan for secret patterns and fail if any are found.

## 8. Spending Limits

| Limit | Survives a restart? |
|---|---|
| Scripted execution on the host | Yes |
| Proxy in mock mode (no upstream calls) | Yes |
| Proxy daily cap USD 0.50 and per-client rate limits | **No**: the ledger is on the temporary disk and counters are in memory |
| Credit limit on the provider key | Yes: this is the real backstop, and it must be set before A5 |
| Free hosting plans, no payment method | Yes |

## 9. Known Limitations

- The proxy's daily cap is a per-process bound, not a hard daily limit.
- Cloudflare refuses Python's default `urllib` client name (error 1010); other clients are unaffected.
- Cached copies of the removed `/agents-rehearsal/` test build may persist on some edge nodes until they expire (recheck scheduled for 14 January 2027). They contain no secrets.

## 10. Reporting and Rollback

Emergency actions (proxy off, read-only mode, deployment rollback, token rotation, withdrawal) are listed in [deployment.md §3.6](deployment.md).
