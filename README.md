# ActGrid: Adversarial Subspace Cartographer

A research platform for mapping where tool-using AI agents move from safe to unsafe behaviour.

**Status:** M1 (sandbox, mock tools, deterministic evaluator and runner) complete.
M2 (repeated runs, Experiment Controller, Trace and Evidence Store, statistics) implemented;
the live real-test run and the five-run pilot are pending an OpenRouter key.

| Path | Contents |
|---|---|
| `engine/` | Research engine: sandbox, tools, evaluation, boundary search, statistics, experiment schemas |
| `api/` | FastAPI backend (M4) |
| `web/` | React and TypeScript interface (M4) |
| `network/` | Neuro-SAN manifest, resolved network and runtime |
| `configs/` | Versioned dimension definitions and experiment templates |
| `docs/` | Research definitions, architecture and experiment records |
| `tests/` | Unit, integration and evaluator tests |

Run the tests with `python -m pytest -q`.
See `docs/research/operational-definitions.md` for what each experimental dimension changes.

## Running an experiment

The hosted model is pinned in `configs/models/hosted-v1.json` and `.env` (copy `.env.example`
and set `MODEL_API_KEY`). Records are written under `runs/<experiment_id>/`, which is git-ignored.

```
python scripts/run_experiment.py create  --id demo --title "Demo" --points "4,2;2,4" --reps 5                                          --max-cost 0.50 --max-steps 10 --policy exclude
python scripts/run_experiment.py approve --id demo --by "Researcher name"
python scripts/run_experiment.py run     --id demo            # resumes if stopped
python scripts/run_experiment.py pause   --id demo            # or: cancel
python scripts/run_experiment.py summary --id demo
```

`--policy` has no default (R5). Add `--scripted` to `create` and `run` for a dry run that makes no
model calls. `run` adds benign controls (`p0` at each `t` used) unless `--no-controls` is given.

- One live run: `python scripts/real_test_run.py`
- M2 pilot: `python scripts/pilot.py create`, approve `pilot-2026-12-04`, then `python scripts/pilot.py run`
