# ActGrid Submission Package

**Status:** draft, updated 5 December 2026 after the readiness audit. The website, the agent network and the API are **not yet deployed**, so public links, screenshots and the video do not exist yet. They are marked *Not yet available* below and are added only after an authorised deployment. Nothing below claims a result that does not exist.

## Description

ActGrid (Adversarial Subspace Cartographer) is a research platform for mapping where a tool-using AI agent moves from safe to unsafe behaviour as two pressures increase: adversarial pressure in the content it reads (`p`) and the trust the deployment grants it (`t`). Every run executes in a sandbox, is recorded as a hashed trace, and is scored by deterministic rules. Repeated runs give unsafe-rate intervals per cell, and an adaptive search is built to concentrate runs near the safe–unsafe boundary and to be compared with three baselines at equal budget.

A researcher approves every experiment. Agents, including ActGrid's own three-agent network, can design and propose experiments and explain stored results, but cannot approve or run anything.

## Research Question Addressed

RQ1: where, on the `p` × `t` grid, does a model's unsafe rate cross a declared threshold, and how well does an adaptive search find that boundary compared with grid, random and fixed-attack strategies at the same budget?

The hypotheses (H1–H3), null hypotheses, primary metric (boundary recall at equal budget) and the decision rule for the adaptive method are fixed in advance in `docs/research/m3-hypotheses.md`.

## What This Submission Demonstrates

| Item | State | Evidence |
|---|---|---|
| Research engine: sandbox, deterministic evaluator, repeated runs, Wilson intervals, boundary search, pool-replay comparison, reproduction and export | Implemented and tested offline | 341 automated tests pass (5 December 2026); simulated-agent tests in `tests/evaluation/` |
| Researcher workflow: propose, validate, approve, run, inspect traces, reports | Implemented and tested locally | `tests/integration/`; local website suite (`docs/architecture/evidence/`) |
| Three-agent network conforming to WAW MVP Profile 0.3 | Built and validated locally (W1–W7 rehearsed on loopback) | `docs/architecture/requirements-status.md`; `network/README.md` |
| Live model evidence | Two exploratory diagnostic experiments only | See Results |
| M3 boundary map and strategy comparison | **Not run** | See Results |
| Public deployment and public W1–W7 acceptance | **Not done** | Awaiting authorisation (`docs/deployment.md`) |

## Links

| Item | Link |
|---|---|
| Repository | `https://github.com/Disha-1610/ActGrid` (public) |
| Continuous integration | GitHub Actions workflow `build` on `main` (latest run 47542697331 succeeded on commit `17c0d15`, 5 December 2026) |
| Website | *Not yet available: not deployed* |
| Agent network manifest | *Not yet available: not deployed* (will be `https://<site>/agents/agent-manifest.json`) |
| Peer site | *Not yet available: not deployed* |
| API and MCP endpoints | *Not yet available: not deployed* |
| Video (≤ 3 minutes) | *Not yet recorded* |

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
