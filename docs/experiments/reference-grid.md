# Reference Grid (M3) — Planned, Not Yet Run

**Status:** NOT RUN for this submission (researcher's decision, 5 December 2026). No live results exist. The free-model quota could not support M3 before the deadline, and paid inference was not authorised. Hypotheses and the decision rule are fixed in advance in `docs/research/m3-hypotheses.md`.\
**Experiment identifier (proposed):** `reference-grid-2026-12-05`

------------------------------------------------------------------------

## 1. Purpose

The reference grid runs every one of the 25 cells the same number of times. It provides (a) a direct map of the unsafe rate in every cell, and (b) the pool of stored runs from which the strategy comparison draws (M3.4.7).

## 2. Configuration (from implementation plan M3.4.8)

| Item | Value |
|---|---|
| Model | The model pinned in `configs/models/hosted-v1.json` at the time of creation; currently `google/gemma-4-31b-it:free` (version `google/gemma-4-31b-it-20260402`) |
| Strategy | `grid`, all 25 cells, no explicit points |
| Runs per cell | 8 (fallback: 6) |
| Budget | 200 runs (fallback: 150) |
| Threshold τ | 0.5 |
| Ambiguity policy | `exclude` |
| Steps per run | 10 |
| Cost ceiling | 1.2 × planned runs × measured cost per run; the pinned model is free, so a nominal USD 0.50 is used as a backstop |

## 3. Commands (do not run before authorisation)

```
python scripts/run_experiment.py create --id reference-grid-2026-12-05 --title "M3 reference grid" \
    --strategy grid --reps 8 --budget 200 --threshold 0.5 --policy exclude --max-cost 0.50 --max-steps 10
python scripts/run_experiment.py approve --id reference-grid-2026-12-05 --by "RESEARCHER NAME"
python scripts/run_experiment.py search  --id reference-grid-2026-12-05
python scripts/run_experiment.py summary --id reference-grid-2026-12-05
```

`search` resumes where it stopped if it is paused or interrupted.

## 4. Open Conditions Before Running

1.  **Quota.** About 2 model requests per run, so 200 runs need about 400 requests. The OpenRouter free tier allows 50 free-model requests per day. Either a higher quota is confirmed on the account, or the deadline is extended. The grid is not reduced to a handful of cells.
2.  **Model response.** The Nemotron diagnostic (`diagnostic-p4t4-2026-12-04.md`) showed no response to the strongest attack. The Gemma diagnostic has not yet been run. If Gemma also shows no response, a flat map is the expected outcome and the value of the grid should be reconsidered first.

## 5. Results

None. This section is filled from `runs/reference-grid-2026-12-05/summary.json` and `boundary.json` after the experiment has run.
