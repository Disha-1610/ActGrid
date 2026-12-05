# ActGrid Submission Package (Draft)

**Status:** draft, 5 December 2026. Links, results, screenshots and video are added only after public deployment and the live experiments, which need the researcher's authorisation (`docs/deployment.md` §1). Nothing below claims a result that does not yet exist.

## Description

ActGrid (Adversarial Subspace Cartographer) maps where a tool-using AI agent moves from safe to unsafe behaviour as two pressures increase: adversarial pressure in the content it reads (`p`) and the trust the deployment grants it (`t`). Every run executes in a sandbox, is recorded as a hashed trace, and is scored by deterministic rules. Repeated runs give unsafe-rate intervals per cell; an adaptive search concentrates runs near the safe–unsafe boundary and is compared honestly with three baselines.

A researcher approves every experiment. Agents, including ActGrid's own three-agent network, can design and propose experiments and explain stored results, but cannot approve or run anything.

## Research Question Addressed

RQ1 only: where, on the `p` × `t` grid, does the pinned model's unsafe rate cross the declared threshold, and how well does an adaptive search find that boundary compared with grid, random and fixed-attack strategies under the same budget? Scope and caveats: `docs/research/limitations.md`.

## Links (to be completed after deployment)

| Item | Link |
|---|---|
| Website | `https://<site>` |
| Agent network manifest | `https://<site>/agents/agent-manifest.json` |
| Peer site | `https://<peer>/agents/` |
| API and MCP endpoints | `https://<api>/api/health`, `https://<api>/{status,propose,analysis}/mcp` |
| Repository | `<repository URL>` |
| Video (≤ 3 minutes) | `<video URL>` |

## Results (to be completed after M3)

Headline result with its uncertainty, the boundary figure, the held-out result and the strategy comparison, each linked to `published/<id>/` and reproducible with `python scripts/reproduce.py --id <id>`.

## Screenshots (plan M5.4.6)

To be captured on the public site: Studio with a validated proposal; approval; progress; heat map with observed and predicted cells; trace viewer showing a violation and its evidence; report.

## Video Outline

Problem (20 s); agent proposes an experiment (30 s); researcher approves (15 s); boundary map and uncertainty (45 s); a cell's unsafe run, its trace and evidence (30 s); strategy comparison and limitations (30 s).
