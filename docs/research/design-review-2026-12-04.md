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
