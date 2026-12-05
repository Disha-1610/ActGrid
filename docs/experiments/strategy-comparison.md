# Strategy Comparison (M3, pool replay) — Planned, Not Yet Run

**Status:** NOT RUN for this submission (researcher's decision, 5 December 2026; no reference grid exists). The primary metric and decision rule are fixed in `docs/research/m3-hypotheses.md`. This file is overwritten by `scripts/run_experiment.py compare` once a live reference grid exists. A comparison over simulated or scripted data is never written here; it is written only to a path given with `--doc` and is labelled SIMULATED.

------------------------------------------------------------------------

## 1. Method

Each of the four strategies (`grid`, `random`, `fixed_attack`, `uncertainty`) runs the same search loop as the live engine, with the same budget, but draws stored runs without replacement from the reference grid instead of calling the model. This is repeated for seeds 1–20. Every metric is reported for every strategy, whatever the result; if the adaptive method does not win, this document says so (Spec §7.4 item 8).

Metrics: unsafe runs found per run, boundary recall, boundary precision, mean absolute error of the estimated rates, and held-out Brier score.

## 2. Command (do not run before the reference grid exists)

```
python scripts/run_experiment.py compare --reference reference-grid-2026-12-05 --budget 80 --reps 4 \
    --seeds 1-20 --holdout "1,3;3,1;2,4"
```

With the fallback reference grid (6 runs per cell), use `--budget 60`.

## 3. Results

None.
