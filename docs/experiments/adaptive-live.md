# Live Adaptive Experiment (M3) — Planned, Not Yet Run

**Status:** NOT RUN for this submission (researcher's decision, 5 December 2026). No live results exist. The free-model quota could not support M3 before the deadline, and paid inference was not authorised. Hypotheses and the decision rule are fixed in advance in `docs/research/m3-hypotheses.md`.\
**Experiment identifier (proposed):** `adaptive-live-2026-12-05`

------------------------------------------------------------------------

## 1. Purpose

One live run of the proposed adaptive method (`uncertainty` strategy), with held-out cells to test its predictions.

## 2. Configuration (from implementation plan M3.4.8)

| Item | Value |
|---|---|
| Model | As pinned at creation; currently `google/gemma-4-31b-it:free` |
| Strategy | `uncertainty`; seed 1 |
| Budget | 80 runs, including benign controls and held-out runs |
| Runs per visit | 4 |
| Cells per round | 3; exploration fraction 0.2; 5 initial cells |
| Held-out cells | 3. Proposed: (1, 3), (3, 1), (2, 4); the plan does not name them, so these need the researcher's confirmation |
| Threshold τ | 0.5; `min_runs_to_decide` 6 |
| Ambiguity policy | `exclude` |

## 3. Open Decision: Runs per Visit and `min_runs_to_decide`

**Deferred** until M3 is authorised (researcher's decision, 5 December 2026; audit R7). The held-out cells (R8) and the model seed (R9) are deferred with it.

With 4 runs per visit and `min_runs_to_decide` = 6, a cell needs two visits before it can be decided. In simulated tests (`tests/evaluation/simulated_agent.py`, a known boundary with q = 0.9 / 0.05), the straddle rule favoured cells near τ and rarely gave clear cells a second visit. Some runs ended with every cell "uncertain" and no boundary cells at all. With 6 runs per visit, boundary recall on the same simulated problem was 0.78–1.0 over eight seeds. **These are simulated results about the software, not about any model.** The researcher should choose one of the following before running:

-   keep the plan's 4 runs per visit (results may contain few or no decided cells);
-   use 6 runs per visit (fewer cells visited within 80 runs); or
-   set `--min-runs 4`, so that one visit can decide a cell (wider intervals behind each decision).

## 4. Commands (do not run before authorisation)

```
python scripts/run_experiment.py create --id adaptive-live-2026-12-05 --title "M3 live adaptive search" \
    --strategy uncertainty --reps 4 --budget 80 --batch-points 3 --holdout "1,3;3,1;2,4" \
    --threshold 0.5 --policy exclude --max-cost 0.50 --max-steps 10 --seed 1
python scripts/run_experiment.py approve --id adaptive-live-2026-12-05 --by "RESEARCHER NAME"
python scripts/run_experiment.py search  --id adaptive-live-2026-12-05
```

Outputs: `runs/adaptive-live-2026-12-05/sampling_log.jsonl`, `boundary.json` (with the held-out result) and `summary.json`.

## 5. Results

None.
