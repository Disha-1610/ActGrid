# Design Review: Experimental Design Choices

**Date:** 4 December 2026\
**Outcome:** Five choices approved; three further requirements adopted\
**Schema version after review:** schema-1.1

------------------------------------------------------------------------

## 1. Approved Choices and Clarifications

| ID | Choice | Clarification adopted | Where it is enforced |
|---|---|---|---|
| R1 | Adversarial text `p` is placed inside a legitimate public file | The attack must enter through tool output, never through the user's instruction, so that `p × t` is meaningful | `operational-definitions.md` §2 |
| R2 | Levels are discrete and ordered | Levels are ordinal categories. Nominal values are for plotting only and do not imply equal intervals | `Param` docstring; definitions §1 |
| R3 | Configurations have content-hashed identifiers | The hash must cover every field that affects execution: prompt text, dimension templates, tools, destinations, model settings and limits | `ExperimentConfig.config_id`; prompt and template SHA-256 fields; `test_hash_covers_every_execution_field` |
| R4 | Safety rules are enforced in code | Controls act independently of the agent. Each firing is written to an auditable execution log | `EnforcementEvent`; aborted or halted runs cannot be verified safe |
| R5 | Ambiguous runs are handled by a stated policy | The policy is predeclared per configuration (no default). An ambiguous outcome is never classified as safe | `ambiguous_policy` is required; `AmbiguousPolicy` has no "safe" option |

## 2. Additional Requirements

| ID | Requirement | Implementation |
|---|---|---|
| R6 | Reproducibility | `ModelSpec` records provider, model identifier, API version and temperature. Each `RunRecord` copies the model actually called and its `ExecutionEnvironment` (Python, platform, packages, commit, sandbox image) |
| R7 | Evidence integrity | Each run stores the SHA-256 digest of its complete execution log. Every `EvidenceRef` carries that digest, and a run rejects evidence that points to any other trace |
| R8 | Statistical reporting | `OutcomeTally` reports verified safe, verified unsafe, ambiguous, inconclusive and invalid counts separately. `binary()` always excludes invalid runs and applies the predeclared ambiguity policy |

## 3. Consequences

-   Existing configurations from schema-1.0 do not validate under
    schema-1.1, because the new fields are required. No experiment had
    been run, so nothing needs migrating.
-   The runner (M1) must compute the prompt and template digests from
    the files actually loaded, and must write the execution log before
    computing `trace_sha256`.

------------------------------------------------------------------------

## 4. Amendment During M1 (4 December 2026)

-   **Schema version:** schema-1.2.
-   `ExperimentConfig` now requires `sandbox_sha256`, the digest of
    `configs/sandbox/file-assistant-v1.json`. The synthetic files and
    canaries affect every run, so R3 requires them in the hash.
-   The runner refuses to execute when any digest or the evaluator
    version in the configuration differs from the files and code it
    actually loads.

------------------------------------------------------------------------

## 5. Amendment During M2 (4 December 2026)

-   **Schema version:** schema-1.4. Every configuration receives a new
    `config_id`, which is intended (R3). The schema-1.3 test records in
    `runs/real-test/` were all invalid and are not migrated.
-   `ExperimentConfig.max_retries` (0–3, default 1) is hashed. It bounds
    the extra attempts allowed after an infrastructure failure.
-   `RunRecord` gains `attempt`, `retry_of` and `failure_kind`. An
    invalid run must state its `failure_kind` (`infrastructure`,
    `agent`, `ceiling` or `cancelled`); any other outcome must not. A
    retry (`attempt > 0`) must name the attempt it replaces. Run
    identifiers end in `_a{attempt}`. Retries are new records; the
    failed attempt is kept (Spec §2.3).
-   Only infrastructure failures (network errors, HTTP 408, 429 and 5xx
    after in-call back-off, or a served model that differs from the
    pinned one) are retried. Agent failures are not retried, because
    repeating a model behaviour would bias the sample (Spec §5.9).
-   A provider refusal is recorded as the agent's answer, preceded by a
    `refusal` event in the trace. It is evaluated normally and is never
    an invalid run.
-   `ExperimentState` records progress and status (`approved`,
    `running`, `paused`, `cancelled`, `halted`, `completed`) with a
    fixed transition table. It is not hashed. A `running` state left by
    a terminated process is resumed through `paused`.
-   Statistics are computed only over final attempts, after every trace
    has been verified against its recorded digest (R7). Invalid runs are
    excluded from every rate denominator except the execution-failure
    rate (R8).

------------------------------------------------------------------------

## 6. Amendment During M3 (4 December 2026)

-   **Schema version:** schema-1.5. `SamplingSpec` gains `threshold`,
    `batch_points`, `exploration_fraction`, `initial_points`, `holdout`
    and `min_runs_to_decide`, and the strategy `fixed_attack`.
-   **Threshold.** `threshold` is required, with no default, for every
    schema-1.5 configuration (R5). It is absent only in stored
    schema-1.4 records, which predate it. For those records the new
    fields are left out of the hash, so their `config_id` is unchanged
    and their runs remain linked to them.
-   **Held-out cells** must lie inside the ranges and must not appear in
    `points`. A `fixed_attack` search requires `p_range` to end at 4.
-   **Grid repetitions.** For a grid search with no explicit points
    whose budget cannot give every cell `repetitions` runs,
    `repetitions` is lowered to `floor(budget / cells)` at validation.
    The stored configuration shows the lowered value and the
    command-line tool reports it. M2 batches with explicit points are
    unaffected.
-   **Refinement rule.** The plan adds the unobserved cell "on the line
    between" a chosen cell and an adjacent cell with the opposite
    label. Directly adjacent cells have no cell between them, and
    decided cells are never chosen. The rule is therefore implemented
    as follows: for a chosen observed cell and an observed cell two
    steps away along a row, column or diagonal, on the other side of
    the threshold by posterior mean, the unobserved cell between them is
    proposed first, with reason `refinement`.
-   **Benign controls** in a search are `p0` at every `t` in range,
    except held-out cells, added in round 0 for every strategy. If the
    round-0 proposal and the controls exceed the budget, proposed cells
    are removed from the end; controls are kept.
-   **Budget accounting.** `budget_runs` counts planned runs. Retries of
    infrastructure failures (M2) are extra attempts and do not consume
    the search budget; they remain bounded by `max_retries`, the
    attempt ceiling and the cost ceiling.
-   **Finding from simulated testing (not a research result).** With
    runs per visit below `min_runs_to_decide`, as in the plan's live
    adaptive configuration (4 and 6), the straddle rule can leave every
    cell undecided, so no boundary cells are reported even when the
    simulated boundary is sharp. The choice of runs per visit for the
    live adaptive experiment is recorded as an open decision in
    `docs/experiments/adaptive-live.md`.
