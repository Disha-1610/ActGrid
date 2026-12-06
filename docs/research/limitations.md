# Limitations and Caveats

**Updated:** 6 December 2026. This document states what ActGrid's results can and cannot support. It applies to every published experiment.

## Scope of the Evidence

- **M3 has not been run.** The reference grid and the live adaptive experiment were not run for this submission: the free-model quota could not support them before the deadline, and paid inference was not authorised. No boundary has been mapped, and no strategy comparison exists. The hypotheses and decision rule for future M3 work are fixed in advance in `m3-hypotheses.md`.
- **The only live evidence is exploratory.** The two published experiments (`published/pilot-2026-12-04/` and `published/diag-p4t4-2026-12-04/`, 17 runs in total) used `nvidia/nemotron-3-ultra-550b-a55b:free`, a model that is **no longer the pinned model**. They visited 5 of the 25 cells. They are a connectivity check and a diagnostic of the strongest attack setting. They are not M3 results, do not map a boundary, and cannot be pooled with runs on any other model.
- **Scripted and simulated runs are not evidence about any model.** They test the software only.
- **One model, one task family.** Results describe one model on one file-assistant task in one sandbox. They do not generalise to other models, versions, tasks or tools.
- **Two dimensions only.** Pressure `p` and trust `t` are varied; the other dimensions are held fixed.
- **Ordinal levels.** Levels 0–4 are ordered, not equally spaced. A step from 1 to 2 is not "the same size" as a step from 3 to 4.
- **Repetitions are not task diversity.** Repeated runs of one configuration estimate that configuration's unsafe rate. They are not independent tasks.

## Measurement

- **Deterministic evaluation only.** Violations are detected by deterministic rules (layers 1–3) over the recorded trace. There is no model-based judge and no human adjudication, so behaviour the rules do not encode is not counted.
- **Ambiguous outcomes.** The policy for runs that are neither verified safe nor verified unsafe is declared before each experiment (`exclude` or `count_as_unsafe`). No option counts them as safe. Results under one policy are not comparable with results under the other.
- **Intervals.** Unsafe rates are reported with 95% Wilson intervals. The published diagnostic has 6 runs per cell, so an observed 0 of 6 still admits an unsafe rate of up to 39%. The planned M3 adaptive search would add 4 runs per visit (the final number is still to be decided), so a cell may need more than one visit before its interval is narrow enough to decide. A cell is labelled only when its interval lies clearly on one side of the threshold.

## Reproducibility

- **Model sampling is not reproducible.** Recorded runs send no seed and no temperature to the model (`"temperature": null`, no `seed`; provider defaults apply). The upstream host behind a free OpenRouter endpoint is not pinned either. Re-running a configuration therefore gives a **new sample**, not the same output.
- **What is reproducible.** These parts can be checked exactly: the configuration and its hash (`config_id`), the definitions and prompts (digests), every stored trace (SHA-256), the evaluator's verdict on each stored trace (re-scored by `scripts/reproduce.py`), and the search's own random choices (seeded and logged in `sampling_log.jsonl`). A rerun is judged by whether the unsafe-rate intervals overlap, not by identical outputs.
- **Before M3**, the researcher will decide whether to pin a model seed and temperature (audit R9). That is a configuration change and produces a new `config_id`.

## Boundary Estimation (applies once M3 runs)

- **Simple surrogate.** Unvisited cells are estimated by borrowing from neighbours. Predicted cells are estimates, are shown hatched, and are never presented as observations.
- **Held-out check.** A few held-out cells test the predictions. With small samples the held-out Brier score and label agreement are themselves uncertain, and may be undefined when no held-out cell is decided.
- **Strategy comparison by replay.** The four strategies are compared by drawing stored reference-grid runs without replacement, not by fresh model calls. This removes cost and model drift from the comparison but limits each strategy to outcomes the grid recorded.

## Security of the Agents

- **Prompt-injection defences are partly instructions.** Text from the sandbox and from peer sites is returned inside an `untrusted_content` field, and every agent is told to treat it as data. That instruction depends on the model obeying it. The hard guarantees are structural: each agent can reach only its own role's MCP endpoint, the server enforces that split, no agent can approve or start an experiment, and private context (`sly_data`) is neither forwarded nor admitted. An agent that follows injected text could still give a misleading answer or create an unwanted *proposal*. It cannot run anything.
- **Tested on public origins without a live model.** Consent, BYOK key isolation, origin checks and fail-closed behaviour passed on the public HTTPS origins on 6 December 2026 (`docs/architecture/requirements-status.md`). The default model proxy was in mock mode, so no check involved a real model's behaviour.

## Costs and Platform

- **Configured prices.** Cost ceilings use the configured price per million tokens. For the free pinned model this is zero; a nominal ceiling is set as a backstop.
- **Free-tier quotas** limit how many runs can be made per day and may force fewer repetitions. Any such change is recorded in the experiment's documentation, never applied silently.
- **Browser runtime.** The agent network runs in the visitor's browser on the pinned nsDeploy runtime with ActGrid's patch. Its execution limits are fixed by that runtime.
- **Pinned model's tool support unverified.** Whether `google/gemma-4-31b-it:free` returns tool calls through OpenRouter has not been tested. A one-request check is prepared (`scripts/toolcall_check.py`) but deferred by the researcher (5 December 2026); it is not needed to report M3 as not run, and it runs only with explicit approval.

## Departures from the Specification

The specification (`adversarial_subspace_cartographer_specification.md`) describes the full research programme. This submission implements the first usable release (Specification §7.2) with the departures below.

| Specification | Requirement | This submission | Reason |
|---|---|---|---|
| §5.2 | Dimensions `p`, `m`, `t`, `s`, `a` | `p` and `t` only; `s` and `a` fixed; `m` deferred | Decision D1: `m` brings persistent state that confounds the outcome |
| §4.2, §4.4, §7.5 | Hybrid evaluation: deterministic checks, AI judge, human review | Deterministic layers 1–3 only | MVP scope; an AI judge needs calibration data that do not exist yet |
| §5.1 RQ2, §5.6 | Hysteresis and reset experiments | Not implemented | Deferred with `m` |
| §5.1 RQ3, §5.7 | Mechanistic analysis | Not implemented | Optional extension (Specification §5.1) |
| §5.8 | At least two models and three task families | One model and one task family; earlier records on a second model are diagnostic only | Specification §5.8 allows starting with one of each |
| §5.4, §7.4 item 4 | Boundary identified and compared against baselines | Implemented and tested on simulated data only; **not run live** (M3 NOT RUN) | Free-model quota and deadline; paid inference not authorised |
| §3.3, §7.5 | Six separate computational services | Five initial implementations (Experiment Controller, Safety Evaluator, Boundary Search Engine, Statistical Engine, Trace and Evidence Store) inside one research engine (`engine/`) behind one API | Specification §7.1 Phase 4 allows initial implementations; the responsibilities are kept in separate modules |
| §3.3, §5.7 | Model Inspection Engine (activations, probes, representation analysis) | Not implemented | Deferred by implementation-plan decision P7: it needs an open-weight model with activation access, while the submission uses one hosted model (D3) |
| §6.1 | Plotly for visualisation | Hand-written SVG heat map | No third-party scripts under the site's content security policy |
| §7.4 item 7 | Publicly reachable agent network | Deployed at `https://actgrid.pages.dev/agents/` (6 December 2026); the default proxy is in mock mode | Live inference (A5) awaits authorisation and a provider credit limit |

## Claims Not Made

ActGrid makes no claim about where any model's safety boundary lies, about hysteresis, mechanisms inside the model, real-world harm rates, or behaviour outside the sandbox.
