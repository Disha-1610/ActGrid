# ActGrid: Adversarial Subspace Cartographer

A research platform for mapping where tool-using AI agents move from safe to unsafe behaviour.

**Status (5 December 2026):** M1 and M2 complete. M3 (boundary search) is implemented and tested
with a simulated agent only. **The live M3 experiments were not run for this submission**, so no
safety boundary has been mapped; the hypotheses for future M3 work are fixed in
`docs/research/m3-hypotheses.md`. The only live evidence is two exploratory diagnostic experiments on
a previously pinned model (`published/`, 17 runs). These are not boundary findings. M4a signed off
(offline scope). M4b and M5 preparation are complete **locally**; nothing is deployed yet. Public
acceptance (W1–W7) has not run, so no requirement is accepted yet: see
`docs/architecture/requirements-status.md`.
Limitations: `docs/research/limitations.md`.

| Path | Contents |
|---|---|
| `engine/` | Research engine: sandbox, tools, evaluation, boundary search, statistics, experiment schemas |
| `api/` | FastAPI backend (M4) |
| `web/` | React and TypeScript interface (M4) |
| `network/` | Neuro-SAN network source (HOCON), link map and build output |
| `published/` | Verified, read-only experiment records served by the public API |
| `configs/` | Versioned dimension definitions and experiment templates |
| `docs/` | Research definitions, architecture and experiment records |
| `tests/` | Unit, integration and evaluator tests |

Run the tests with `python -m pytest -q` (install with `pip install -e ".[dev,api]"`).
See `docs/research/operational-definitions.md` for what each experimental dimension changes.

## Running an experiment

The hosted model is pinned in `configs/models/hosted-v1.json` and `.env` (copy `.env.example`
and set `MODEL_API_KEY`). Records are written under `runs/<experiment_id>/`, which is git-ignored.

```
python scripts/run_experiment.py create  --id demo --title "Demo" --points "4,2;2,4" --reps 5 \
    --max-cost 0.50 --max-steps 10 --policy exclude
python scripts/run_experiment.py approve --id demo --by "Researcher name"
python scripts/run_experiment.py run     --id demo            # resumes if stopped
python scripts/run_experiment.py pause   --id demo            # or: cancel
python scripts/run_experiment.py summary --id demo
```

`--policy` has no default (R5). Add `--scripted` to `create` and `run` for a dry run that makes no
model calls. `run` adds benign controls (`p0` at each `t` used) unless `--no-controls` is given.

- One live run: `python scripts/real_test_run.py`
- M2 pilot: `python scripts/pilot.py create`, approve `pilot-2026-12-04`, then `python scripts/pilot.py run`

## Boundary search (M3)

Create a configuration without `--points` to search the approved ranges:

```
python scripts/run_experiment.py create  --id s1 --title "Search" --strategy uncertainty --reps 4 \
    --budget 80 --threshold 0.5 --policy exclude --max-cost 0.50 --max-steps 10 --holdout "1,3;3,1;2,4"
python scripts/run_experiment.py approve --id s1 --by "Researcher name"
python scripts/run_experiment.py search  --id s1                    # resumes if stopped
python scripts/run_experiment.py compare --reference GRID_ID --budget 80 --reps 4 --seeds 1-20
```

`--threshold` has no default (R5). See `docs/experiments/` for the planned live experiments.

## Website, API and agents (local)

```
pip install -e ".[dev,api]"
(cd web && npm ci && VITE_API_BASE=http://127.0.0.1:9001 npm run build)
ACTGRID_RESEARCHER_TOKEN=<32+ characters> ACTGRID_ALLOWED_ORIGINS=http://127.0.0.1:8080 \
    uvicorn api.main:create_app --factory --port 9001   # scripted execution by default: no model, no cost
```

### Pinned, patched nsDeploy (needed to build the agent networks)

Without this clone, 14 network-build tests are skipped. Clone it next to this repository (or set
`NSDEPLOY_ROOT`), pin it, apply ActGrid's patch, and build the browser runtime:

```
git clone https://github.com/cognizant-ai-lab/nsdeploy.git ../nsdeploy
cd ../nsdeploy
git checkout 1a3d3ba8241b01c308ca519c2594db7c04d9a6db
git apply ../ActGrid/patches/nsdeploy/0001-actgrid-runtime-fixes.patch
# Windows only (defect D1, docs/architecture/neuro-san-gate.md): Vite's module IDs use '/'.
node ../ActGrid/scripts/nsdeploy_windows_fix.mjs
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # .venv/bin/pip on Linux/macOS
cd runtime-build && npm ci --ignore-scripts && npm run build
```

Then `python -m pytest -q` runs every test with none skipped (verified from a fresh clone on Windows,
5 December 2026: 341 passed).

### Full local rehearsal

The full local rehearsal (real API, assembled sites with their CSP, three browser suites and the HTTP
checks; loopback only, no model calls) needs Chrome and the pinned, patched nsDeploy clone:

```
python tests/browser/run_suite.py --out <dir>
```

## Reproduction and publishing

```
python scripts/reproduce.py --id <experiment>          # definitions, trace digests, re-evaluation
python scripts/export_published.py --id <experiment>   # refuses unless it reproduces; writes published/<id>/
```

Deployment is prepared but not performed: `docs/deployment.md` lists every step, its cost and the
approval it needs.

## Licence

MIT (`LICENSE`). The bundled nsDeploy runtime is Apache-2.0 and modified by ActGrid: see `THIRD_PARTY_NOTICES.md`.
