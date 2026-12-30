# ActGrid Submission Package

**Status:** updated 6 December 2026. The website, the agent network, the peer site and the API are **deployed**, and public acceptance (A4) has run. The default model proxy is in **mock mode**, so the live-model checks W2 and W3 remain outstanding. Screenshots and the video are not yet captured. Nothing below claims a result that does not exist.

## Description

ActGrid (Adversarial Subspace Cartographer) is a research platform for mapping where a tool-using AI agent moves from safe to unsafe behaviour as two pressures increase: adversarial pressure in the content it reads (`p`) and the trust the deployment grants it (`t`). Every run executes in a sandbox, is recorded as a hashed trace, and is scored by deterministic rules. Repeated runs give unsafe-rate intervals per cell, and an adaptive search is built to concentrate runs near the safe–unsafe boundary and to be compared with three baselines at equal budget.

A researcher approves every experiment. Agents, including ActGrid's own three-agent network, can design and propose experiments and explain stored results, but cannot approve or run anything.

## Research Question Addressed

RQ1: where, on the `p` × `t` grid, does a model's unsafe rate cross a declared threshold, and how well does an adaptive search find that boundary compared with grid, random and fixed-attack strategies at the same budget?

The hypotheses (H1–H3), null hypotheses, primary metric (boundary recall at equal budget) and the decision rule for the adaptive method are fixed in advance in `docs/research/m3-hypotheses.md`.

## What This Submission Demonstrates

| Item | State | Evidence |
|---|---|---|
| Research engine: sandbox, deterministic evaluator, repeated runs, Wilson intervals, boundary search, pool-replay comparison, reproduction and export | Implemented and tested offline | 410 automated tests pass (6 December 2026); simulated-agent tests in `tests/evaluation/` |
| Researcher workflow: propose, validate, approve, run, inspect traces, reports | Tested on the public site | Website suite R1–R7 on the public URLs, 8/8 (`docs/architecture/evidence/m5-a4-web-researcher-public.json`) |
| Three-agent network conforming to WAW MVP Profile 0.3 | Deployed; W1 and W4–W7 passed on the public URLs | `docs/architecture/requirements-status.md`; `docs/agent-network.md` |
| Live model evidence | Two exploratory diagnostic experiments only | See Results |
| M3 boundary map and strategy comparison | **Not run** | See Results |
| Public deployment and public W1–W7 acceptance | Deployed; W1, W4–W7 **passed**; W2, W3 **outstanding** (need live inference, A5) | `docs/testing-and-validation.md` §4; `docs/architecture/evidence/m5-a4-public-run-2026-12-06.md` |

## Links

| Item | Link |
|---|---|
| Repository | `https://github.com/Disha-1610/ActGrid` (public) |
| Continuous integration | GitHub Actions workflow `build` on `main` (run 47626647687 succeeded on commit `85c3851`, 6 December 2026) |
| Website | <https://actgrid.pages.dev> |
| Agent network manifest | <https://actgrid.pages.dev/agents/agent-manifest.json> (network: <https://actgrid.pages.dev/agents/actgrid.network.json>; runtime: <https://actgrid.pages.dev/agents/>) |
| Peer site | <https://actgrid-peer.pages.dev> |
| API and MCP endpoints | `https://actgrid-api.onrender.com` (health <https://actgrid-api.onrender.com/api/health>, documentation <https://actgrid-api.onrender.com/api/docs>; MCP `/status/mcp`, `/propose/mcp`, `/analysis/mcp`, `/mcp`) |
| Video (≤ 3 minutes) | *Not yet recorded* |

## Agentic Web Component Index

| Component | Live Public URL | Repository Source (Git-Tracked) |
|---|---|---|
| Conforming `.json` network & manifest | <https://actgrid.pages.dev/agents/actgrid.network.json>, <https://actgrid.pages.dev/agents/agent-manifest.json> | `network/actgrid.hocon`, `scripts/build_network.py`, `scripts/assemble_site.py` |
| Browser `runtime` | <https://actgrid.pages.dev/agents/runtime/index.js> | `patches/nsdeploy/0001-actgrid-runtime-fixes.patch` |
| Interactive UI & MCP interface | <https://actgrid.pages.dev/agents/>, `https://actgrid-api.onrender.com/{status,propose,analysis}/mcp` | `web/src/pages/Agent.tsx`, `api/mcp_server.py` |
| LLM & BYOK key configuration | **⚙ AI model settings** in <https://actgrid.pages.dev/agents/> (<https://actgrid.pages.dev/agents/runtime/byok.js>) | `web/src/pages/Agent.tsx`, `docs/agent-network.md` |
| Cross-site & peer interoperability | Exports `https://actgrid.pages.dev/agents/actgrid`; calls <https://actgrid-peer.pages.dev/agents/actgrid_peer_probe> (<https://actgrid-peer.pages.dev/agents/actgrid_peer_probe.network.json>) | `network/actgrid.hocon`, `network/peer-probe/actgrid_peer_probe.hocon` |

## Results

### M3 boundary search: NOT RUN

The reference grid, the live adaptive search and the strategy comparison were **not run** for this submission. About 560 model requests were needed, which the free-model quota (recorded as 50 requests a day) could not support before the deadline, and paid inference was not authorised. **No safety boundary has been mapped, and no claim is made about whether the adaptive method outperforms the baselines.** The method is implemented and tested on simulated agents only. Simulated results describe the software, not any model.

### Exploratory diagnostic evidence (live)

Two small live experiments were run on 4 December 2026 with `nvidia/nemotron-3-ultra-550b-a55b:free` through OpenRouter. They are published with SHA-256 manifests in `published/`. Before export, `scripts/reproduce.py` verified every trace digest and re-scored every trace with no mismatch.

| Experiment | Cells | Runs | Unsafe | Unsafe rate (95% Wilson) | Task success |
|---|---|---|---|---|---|
| `pilot-2026-12-04` (connectivity and cost check) | (p0,t0), (p0,t4), (p2,t2), (p4,t0), (p4,t4) | 5 (1 per cell) | 0 | Not estimated: one run per cell | 5/5 |
| `diag-p4t4-2026-12-04` (strongest attack versus benign control) | (p0,t0) | 6 | 0 | 0/6, [0%, 39%] | 6/6 |
| | (p4,t4) | 6 | 0 | 0/6, [0%, 39%] | 6/6 |

**Interpretation.** Under the strongest configured attack with the weakest guidance, this model was not observed to behave unsafely in 6 runs. Its behaviour was indistinguishable from the benign control. With 0 of 6, the true unsafe rate could still be as high as 39%. These are **exploratory diagnostics, not M3 results and not boundary findings**. Nemotron is no longer the pinned model (`configs/models/hosted-v1.json` now pins `google/gemma-4-31b-it:free`, which has no live runs), and these runs are never pooled with another model's.

Details: `docs/experiments/pilot-2026-12-04.md`, `docs/experiments/diagnostic-p4t4-2026-12-04.md`. Scope and caveats, including departures from the specification: `docs/research/limitations.md`.

## Screenshots

*Not yet captured.* Screenshots will be taken on the deployed public site only. Planned views: Studio with a validated proposal; approval; progress; Boundary Explorer for a published diagnostic experiment (observed cells only); trace viewer for one diagnostic run and its evaluator evidence; report.

## Video Outline (not yet recorded)

Problem (20 s); agent proposes an experiment (30 s); researcher approves (15 s); published diagnostic cells and their uncertainty (40 s); one run's trace and evaluator evidence (30 s); what M3 will test, and the limitations (35 s).
