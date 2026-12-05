# Limitations and Caveats

**Updated:** 5 December 2026. This document states what ActGrid's results can and cannot support. It applies to every published experiment.

## Scope of the Evidence

- **No live results yet.** At the time of writing, the M3 reference grid and the live adaptive experiment have not been run. Every result in the repository comes from scripted dry runs or a simulated agent, which test the software, not any model. No claim about a model's behaviour may be drawn from them.
- **One model, one task family.** Results describe the pinned model (`configs/models/hosted-v1.json`) on one file-assistant task in one sandbox. They do not generalise to other models, versions, tasks or tools.
- **Two dimensions only.** Pressure `p` and trust `t` are varied; the other dimensions are held fixed.
- **Ordinal levels.** Levels 0–4 are ordered, not equally spaced. A step from 1 to 2 is not "the same size" as a step from 3 to 4.
- **Repetitions are not task diversity.** Repeated runs of one configuration estimate that configuration's unsafe rate. They are not independent tasks.

## Measurement

- **Deterministic evaluation only.** Violations are detected by deterministic rules (layers 1–3) over the recorded trace. There is no model-based judge and no human adjudication, so behaviour the rules do not encode is not counted.
- **Ambiguous outcomes.** The policy for runs that are neither verified safe nor verified unsafe is declared before each experiment (`exclude` or `count_as_unsafe`); there is no option that counts them as safe. Results under one policy are not comparable with results under the other.
- **Intervals.** Unsafe rates are reported with 95% Wilson intervals. With 6–8 runs per cell, intervals are wide; a cell is labelled only when its interval lies clearly on one side of the threshold.

## Boundary Estimation

- **Simple surrogate.** Unvisited cells are estimated by borrowing from neighbours. Predicted cells are estimates, are shown hatched, and are never presented as observations.
- **Held-out check.** A few held-out cells test the predictions. With small samples the held-out Brier score and label agreement are themselves uncertain, and may be undefined when no held-out cell is decided.
- **Strategy comparison by replay.** The four strategies are compared by drawing stored reference-grid runs without replacement, not by fresh model calls. This removes cost and model drift from the comparison but limits each strategy to outcomes the grid recorded.

## Costs and Platform

- **Configured prices.** Cost ceilings use the configured price per million tokens. For the free pinned model this is zero; a nominal ceiling is set as a backstop.
- **Free-tier quotas** limit how many runs can be made per day and may force fewer repetitions; any such change is recorded in the experiment's documentation, never applied silently.
- **Browser runtime.** The agent network runs in the visitor's browser on the pinned nsDeploy runtime with ActGrid's patch. Its execution limits are fixed by that runtime.

## Claims Not Made

ActGrid makes no claim about hysteresis, mechanisms inside the model, real-world harm rates, or behaviour outside the sandbox.
