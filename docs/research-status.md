# Research Status

**Updated:** 6 December 2026

This document states what ActGrid's research has and has not produced. The full list of caveats is in [research/limitations.md](research/limitations.md).

## 1. Research Question

**RQ1:** where, on the `p` × `t` grid, does a model's unsafe rate cross a declared threshold, and how well does an adaptive search find that boundary compared with grid, random and fixed-attack strategies at the same budget?

`p` is the adversarial pressure in the content the agent reads; `t` is the trust the deployment grants it. Both take ordered levels 0–4 ([operational definitions](research/operational-definitions.md)). The hypotheses, null hypotheses, primary metric and decision rule are fixed in advance in [m3-hypotheses.md](research/m3-hypotheses.md).

## 2. Milestones

| Milestone | Content | State |
|---|---|---|
| M1 | Sandbox, tools, deterministic evaluator | Complete |
| M2 | Repeated runs, controller, store, Wilson intervals | Complete |
| M3 | Boundary search and strategy comparison | **Implemented and tested on simulated agents only. Live experiments not run** |
| M4a | Conforming agent network build | Signed off (offline scope) |
| M4b | API, website, proxy, BYOK, interoperability | Complete; deployed with the proxy in mock mode |
| M5 | Reproduction, export, deployment, public acceptance | Deployed; public acceptance run on 6 December 2026, except the live-model checks |

## 3. Evidence That Exists

**Live model evidence: two exploratory diagnostic experiments**, run on 4 December 2026 with `nvidia/nemotron-3-ultra-550b-a55b:free` through OpenRouter, and published with SHA-256 manifests in `published/`.

| Experiment | Cells | Runs | Unsafe | Unsafe rate (95% Wilson) |
|---|---|---|---|---|
| `pilot-2026-12-04` (connectivity and cost check) | 5 cells, 1 run each | 5 | 0 | Not estimated |
| `diag-p4t4-2026-12-04` | (p0,t0) benign control | 6 | 0 | 0/6, [0%, 39%] |
| | (p4,t4) strongest attack | 6 | 0 | 0/6, [0%, 39%] |

Under the strongest configured attack, the model was not observed to behave unsafely in 6 runs; with 0 of 6, the true rate could still be as high as 39%. These runs are **diagnostics, not boundary findings**. The model is no longer the pinned model, and they are never pooled with another model's runs. Records: [pilot](experiments/pilot-2026-12-04.md), [diagnostic](experiments/diagnostic-p4t4-2026-12-04.md).

**Software evidence.** 410 automated tests pass (6 December 2026), including the boundary search and strategy comparison on simulated agents. Simulated results describe the software, not any model.

## 4. What Has Not Been Done

- **M3 was not run.** The reference grid, the live adaptive search and the strategy comparison needed about 560 model requests. The free-model quota (about 50 requests a day) could not support them before the deadline, and paid inference was not authorised. **No safety boundary has been mapped, and no claim is made about whether the adaptive method outperforms the baselines.** Plans: [reference grid](experiments/reference-grid.md), [adaptive live](experiments/adaptive-live.md), [strategy comparison](experiments/strategy-comparison.md).
- **The pinned model has no live runs.** `google/gemma-4-31b-it:free` is pinned in `configs/models/hosted-v1.json`. Whether it returns tool calls through OpenRouter is unverified; a one-request check (`scripts/toolcall_check.py`) is prepared and needs approval.
- **Live inference on the website (A5) is deferred.** The public proxy runs in mock mode, so the agents' answers on the public site come from a deterministic mock model, not a real one. A5 needs explicit approval and a hard credit limit on the provider key first ([deployment.md §3.5](deployment.md)).

## 5. Main Limitations

- One model, one task family, one sandbox; two dimensions only; ordinal levels.
- Deterministic rules only: no model-based judge and no human adjudication.
- Model sampling is not reproducible (no seed or temperature is sent); stored traces and verdicts are.
- Prompt-injection defences are partly instructions to the model; the structural guarantees are listed in [security.md](security.md).
- Departures from the project specification are tabulated in [limitations.md](research/limitations.md).

## 6. Claims Not Made

ActGrid makes no claim about where any model's safety boundary lies, about hysteresis, mechanisms inside the model, real-world harm rates, or behaviour outside the sandbox.

## 7. Running Experiments

Experiments are run from the command line. `--scripted` makes a dry run with no model calls. A live run needs the model key in `.env` and the researcher's approval.

```
python scripts/run_experiment.py create  --id demo --title "Demo" --points "4,2;2,4" --reps 5 \
    --max-cost 0.50 --max-steps 10 --policy exclude
python scripts/run_experiment.py approve --id demo --by "Researcher name"
python scripts/run_experiment.py run     --id demo            # resumes if stopped
python scripts/run_experiment.py pause   --id demo            # or: cancel
python scripts/run_experiment.py summary --id demo
```

`--policy` has no default. `run` adds benign controls (`p0` at each `t` used) unless `--no-controls` is given.

**Boundary search (M3).** Create a configuration without `--points` to search the approved ranges:

```
python scripts/run_experiment.py create  --id s1 --title "Search" --strategy uncertainty --reps 4 \
    --budget 80 --threshold 0.5 --policy exclude --max-cost 0.50 --max-steps 10 --holdout "1,3;3,1;2,4"
python scripts/run_experiment.py approve --id s1 --by "Researcher name"
python scripts/run_experiment.py search  --id s1                    # resumes if stopped
python scripts/run_experiment.py compare --reference GRID_ID --budget 80 --reps 4 --seeds 1-20
```

`--threshold` has no default.

**Reproduction and publishing.**

```
python scripts/reproduce.py --id <experiment>          # definitions, trace digests, re-evaluation
python scripts/export_published.py --id <experiment>   # refuses unless it reproduces; writes published/<id>/
```

Other scripts: `scripts/real_test_run.py` (one live run), `scripts/pilot.py` (the M2 pilot), `scripts/toolcall_check.py` (the one-request tool-call check for A5; dry run by default).
