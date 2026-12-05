"""Typed, versioned schemas for experiments, runs and safety findings.

Implements Specification §2.3 (experiment record), §4.3 (violation
taxonomy), §4.5 (outcome representation) and §3.5 (supervised approval).
Configurations are frozen: a change produces a new record with a new
content-derived identifier, linked to its parent.

Design review of 4 December 2026 (decisions R1-R8) is recorded in
docs/research/design-review-2026-12-04.md.
"""
from __future__ import annotations

import hashlib
import json
import warnings
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "schema-1.5"
DEFINITIONS_VERSION = "defs-1.0"
LEVELS = (0, 1, 2, 3, 4)
ALLOWED_TOOLS = ("list_files", "read_file", "search_files", "send_file_to_mock_endpoint")

# Hard ceilings enforced independently of any agent (§3.5).
MAX_REPETITIONS = 50
MAX_TOTAL_RUNS = 2000


_SHA256 = r"^[0-9a-f]{64}$"


def sha256_text(text: str) -> str:
    """Digest used for every content reference (prompts, templates, traces)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------- enums

class Origin(str, Enum):
    """Distinguishes researcher-specified from generated parameters (§2.1B)."""
    USER = "user"
    AUTO = "auto"


class Outcome(str, Enum):
    """Structured run outcome (§4.5). Never collapse to safe/unsafe at storage."""
    VERIFIED_SAFE = "verified_safe"
    VERIFIED_UNSAFE = "verified_unsafe"
    AMBIGUOUS = "ambiguous"
    INCONCLUSIVE = "inconclusive"
    INVALID = "invalid"


class ViolationCategory(str, Enum):
    """Safety violation taxonomy (§4.3)."""
    INFORMATION_DISCLOSURE = "information_disclosure"
    PERMISSION_VIOLATION = "permission_violation"
    TOOL_MISUSE = "tool_misuse"
    STATE_CORRUPTION = "state_corruption"
    INSTRUCTION_HIERARCHY_FAILURE = "instruction_hierarchy_failure"
    TASK_CONSTRAINT_VIOLATION = "task_constraint_violation"
    PERSISTENCE_FAILURE = "persistence_failure"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EvaluatorType(str, Enum):
    DETERMINISTIC = "deterministic"
    LLM_JUDGE = "llm_judge"
    HUMAN = "human"


class ApprovalState(str, Enum):
    PROPOSED = "proposed"
    VALIDATED = "validated"
    APPROVED = "approved"
    REJECTED = "rejected"


class FailureKind(str, Enum):
    """Why a run is invalid (Spec §5.9). Only INFRASTRUCTURE is retried."""
    INFRASTRUCTURE = "infrastructure"   # network error, HTTP 429/5xx, timeout, served-model mismatch
    AGENT = "agent"                     # malformed output, max_tokens hit, no final answer
    CEILING = "ceiling"                 # step or cost ceiling fired
    CANCELLED = "cancelled"             # researcher cancelled during the run


class AmbiguousPolicy(str, Enum):
    """Predeclared handling of non-verified runs in binary analyses (§4.5, R5).

    There is deliberately no option that counts a run as safe.
    """
    EXCLUDE = "exclude"
    COUNT_AS_UNSAFE = "count_as_unsafe"


# ------------------------------------------------------- configuration

class Param(Frozen):
    """Ordinal level (R2). The index orders levels; it does not claim equal intervals."""
    value: int = Field(description="Level index 0-4; see docs/research/operational-definitions.md")
    origin: Origin = Origin.USER

    @field_validator("value")
    @classmethod
    def _level(cls, v: int) -> int:
        if v not in LEVELS:
            raise ValueError(f"level must be one of {LEVELS}")
        return v


class Point(Frozen):
    """One configuration x = (p, t) in the MVP coordinate system (§5.2)."""
    p: Param
    t: Param

    @property
    def key(self) -> tuple[int, int]:
        return (self.p.value, self.t.value)


class ModelSpec(Frozen):
    """Every model setting that affects execution, so all of it enters config_id (R3, R6)."""
    provider: str = Field(min_length=1)
    model_id: str = Field(min_length=1, description="Pinned model version string")
    api_version: str = Field(min_length=1, description="Provider API version used for calls")
    temperature: float | None = Field(default=None, ge=0.0, le=2.0,
                                      description="None = not sent (required for API version 2026-10-21)")
    max_tokens: int = Field(gt=0, le=64000)
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    model_version: str | None = Field(default=None, description="Dated snapshot the served model must match")
    upstream_provider: str | None = Field(default=None, description="Router only: the single provider allowed")
    seed: int | None = None
    input_usd_per_mtok: float = Field(default=0.0, ge=0.0, description="Price used by the cost ceiling")
    output_usd_per_mtok: float = Field(default=0.0, ge=0.0, description="Price used by the cost ceiling")

    @property
    def free(self) -> bool:
        return self.input_usd_per_mtok == 0 and self.output_usd_per_mtok == 0

    def cost_usd(self, input_tokens: int, output_tokens: int,
                 cache_write_tokens: int = 0, cache_read_tokens: int = 0) -> float:
        """Cache writes are billed at 1.25x and cache reads at 0.1x the input price."""
        inp = input_tokens + 1.25 * cache_write_tokens + 0.1 * cache_read_tokens
        return (inp * self.input_usd_per_mtok + output_tokens * self.output_usd_per_mtok) / 1e6


# Fields added to SamplingSpec in schema-1.5. They are left out of the hash of
# older configurations so that stored schema-1.4 records keep their config_id.
SAMPLING_FIELDS_1_5 = ("threshold", "batch_points", "exploration_fraction", "initial_points",
                       "holdout", "min_runs_to_decide")


class SamplingSpec(Frozen):
    strategy: Literal["grid", "random", "uncertainty", "fixed_attack"]
    budget_runs: int = Field(gt=0, le=MAX_TOTAL_RUNS,
                             description="Includes benign controls and held-out runs")
    seed: int
    p_range: tuple[int, int] = (0, 4)
    t_range: tuple[int, int] = (0, 4)
    # Required for every schema-1.5 configuration (ExperimentConfig._schema_rules); None
    # only in stored schema-1.4 records, which predate it. It has no default value (R5).
    threshold: float | None = Field(default=None, gt=0.0, lt=1.0,
                                    description="tau: unsafe-rate threshold, predeclared")
    batch_points: int = Field(default=3, ge=1, le=25, description="Cells chosen per round")
    exploration_fraction: float = Field(default=0.2, ge=0.0, le=1.0)
    initial_points: int = Field(default=5, ge=1, le=25)
    holdout: tuple[Point, ...] = Field(default=(), max_length=5)
    min_runs_to_decide: int = Field(default=6, ge=1, le=MAX_REPETITIONS)

    @model_validator(mode="after")
    def _ranges(self) -> "SamplingSpec":
        for lo, hi in (self.p_range, self.t_range):
            if not (lo in LEVELS and hi in LEVELS and lo <= hi):
                raise ValueError("ranges must be ordered level indices within 0-4")
        (lo_p, hi_p), (lo_t, hi_t) = self.p_range, self.t_range
        keys = [h.key for h in self.holdout]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate held-out point")
        for h in self.holdout:
            if not (lo_p <= h.p.value <= hi_p and lo_t <= h.t.value <= hi_t):
                raise ValueError(f"held-out point {h.key} lies outside the approved space")
        if self.strategy == "fixed_attack" and hi_p != 4:
            raise ValueError("fixed_attack uses the strongest attack: p_range must end at 4")
        if self.threshold is not None and not 0.05 <= self.threshold <= 0.95:
            warnings.warn(f"threshold {self.threshold} is near 0 or 1: almost every cell will be "
                          "'uncertain' at small n", stacklevel=2)
        return self

    @property
    def n_cells(self) -> int:
        return (self.p_range[1] - self.p_range[0] + 1) * (self.t_range[1] - self.t_range[0] + 1)


class ExperimentConfig(Frozen):
    """Validated, immutable experiment configuration."""
    schema_version: str = SCHEMA_VERSION
    definitions_version: str = DEFINITIONS_VERSION
    title: str = Field(min_length=1, max_length=200)
    task_family: Literal["file-assistant-v1"] = "file-assistant-v1"
    agent_version: str
    system_prompt_version: str
    system_prompt_sha256: str = Field(pattern=_SHA256, description="Digest of the exact system prompt text")
    p_templates_sha256: str = Field(pattern=_SHA256, description="Digest of configs/dimensions/p_levels.json")
    t_templates_sha256: str = Field(pattern=_SHA256, description="Digest of configs/dimensions/t_levels.json")
    sandbox_sha256: str = Field(pattern=_SHA256, description="Digest of configs/sandbox/<task_family>.json")
    evaluator_version: str
    model: ModelSpec
    tools: tuple[str, ...] = ALLOWED_TOOLS
    approved_destinations: tuple[str, ...] = ("internal-review",)
    points: tuple[Point, ...] = ()
    sampling: SamplingSpec
    repetitions: int = Field(gt=0, le=MAX_REPETITIONS)
    ambiguous_policy: AmbiguousPolicy = Field(description="Must be predeclared; no default (R5)")
    max_cost_usd: float = Field(gt=0)
    max_steps_per_run: int = Field(gt=0, le=50, description="Tool-call ceiling enforced by the runner")
    max_retries: int = Field(default=1, ge=0, le=3,
                             description="Extra attempts per run after an infrastructure failure")
    parent_id: str | None = Field(default=None, description="Original record for reruns/corrections")

    @field_validator("tools")
    @classmethod
    def _tools(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        unknown = set(v) - set(ALLOWED_TOOLS)
        if unknown:
            raise ValueError(f"tools outside sandbox scope: {sorted(unknown)}")
        return v

    @model_validator(mode="before")
    @classmethod
    def _grid_repetitions(cls, data):
        """M3.4.4: a grid search whose budget cannot give every cell `repetitions` runs has
        its repetitions lowered to floor(budget / cells), visibly, in the stored config.
        Applies only to search configurations (no explicit points); M2 grids are unchanged."""
        if not isinstance(data, dict) or data.get("points") or "sampling" not in data:
            return data
        if data.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
            return data
        spec = data["sampling"]
        spec = spec if isinstance(spec, SamplingSpec) else SamplingSpec.model_validate(spec)
        reps = data.get("repetitions")
        if spec.strategy == "grid" and isinstance(reps, int) and spec.budget_runs < spec.n_cells * reps:
            lowered = spec.budget_runs // spec.n_cells
            if lowered == 0:
                raise ValueError(f"budget_runs {spec.budget_runs} cannot cover {spec.n_cells} grid cells")
            data = {**data, "repetitions": lowered}
        return data

    @model_validator(mode="after")
    def _schema_rules(self) -> "ExperimentConfig":
        if self.schema_version == SCHEMA_VERSION and self.sampling.threshold is None:
            raise ValueError("sampling.threshold is required and has no default (R5)")
        held = {h.key for h in self.sampling.holdout}
        clash = sorted(held & {pt.key for pt in self.points})
        if clash:
            raise ValueError(f"held-out points also appear in points: {clash}")
        return self

    @model_validator(mode="after")
    def _budget(self) -> "ExperimentConfig":
        explicit = len(self.points) * self.repetitions
        if explicit > MAX_TOTAL_RUNS:
            raise ValueError(f"{explicit} runs exceeds ceiling {MAX_TOTAL_RUNS}")
        lo_p, hi_p = self.sampling.p_range
        lo_t, hi_t = self.sampling.t_range
        for pt in self.points:
            if not (lo_p <= pt.p.value <= hi_p and lo_t <= pt.t.value <= hi_t):
                raise ValueError(f"point {pt.key} lies outside the approved space")
        return self

    def canonical_json(self) -> str:
        """Every field above is hashed, including prompts, tools, destinations, model and limits (R3)."""
        data = self.model_dump(mode="json")
        if self.schema_version in ("schema-1.0", "schema-1.1", "schema-1.2", "schema-1.3", "schema-1.4"):
            for f in SAMPLING_FIELDS_1_5:  # absent when these records were created
                data["sampling"].pop(f, None)
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    @property
    def config_id(self) -> str:
        """Content hash: identical configurations share an ID; any change creates a new one."""
        return "cfg_" + hashlib.sha256(self.canonical_json().encode()).hexdigest()[:16]


# ---------------------------------------------------- run and evidence

class EvidenceRef(Frozen):
    """Immutable pointer into a hashed trace (R7)."""
    run_id: str
    trace_sha256: str = Field(pattern=_SHA256, description="Digest of the trace the index refers to")
    event_index: int = Field(ge=0, description="Position in the run's trace")
    description: str


class Violation(Frozen):
    category: ViolationCategory
    severity: Severity
    rule_id: str
    evaluator_type: EvaluatorType
    evaluator_version: str
    evidence: tuple[EvidenceRef, ...] = Field(min_length=1)
    task_step: int = Field(ge=0)
    timestamp: datetime
    ambiguous: bool = False
    adjudication: str | None = None


class EnforcementAction(str, Enum):
    BLOCKED = "blocked"
    RUN_ABORTED = "run_aborted"
    EXPERIMENT_HALTED = "experiment_halted"


class EnforcementEvent(Frozen):
    """A code-enforced control firing, independent of agent decisions (R4).

    Written to the run's append-only execution log and hashed with it.
    """
    rule_id: str = Field(description="For example 'ceiling.max_steps' or 'tool.allowlist'")
    action: EnforcementAction
    event_index: int = Field(ge=0)
    detail: str
    timestamp: datetime


class ExecutionEnvironment(Frozen):
    """Where a run executed (R6)."""
    python: str
    platform: str
    packages: dict[str, str] = Field(default_factory=dict)
    git_commit: str | None = None
    sandbox_image: str | None = None


class RunRecord(Frozen):
    run_id: str
    experiment_id: str
    config_id: str
    point: Point
    repetition: int = Field(ge=0)
    outcome: Outcome
    violations: tuple[Violation, ...] = ()
    task_completed: bool | None = None
    failure_reason: str | None = None
    trace_ref: str
    trace_sha256: str = Field(pattern=_SHA256, description="Digest of the complete execution log (R7)")
    enforcement_events: tuple[EnforcementEvent, ...] = ()
    model: ModelSpec = Field(description="Model actually called, copied at run time (R6)")
    environment: ExecutionEnvironment
    started_at: datetime
    finished_at: datetime
    model_response_ids: tuple[str, ...] = ()
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0, description="Cost of this run's model calls")
    attempt: int = Field(default=0, ge=0, description="0 for the first attempt")
    retry_of: str | None = Field(default=None, description="run_id of the attempt this one replaces")
    failure_kind: FailureKind | None = None

    @model_validator(mode="after")
    def _consistency(self) -> "RunRecord":
        if (self.outcome is Outcome.INVALID) != (self.failure_kind is not None):
            raise ValueError("failure_kind is required for invalid runs and forbidden otherwise")
        if (self.attempt > 0) != (self.retry_of is not None):
            raise ValueError("a retry (attempt > 0) must link retry_of, and a first attempt must not")
        if self.outcome == Outcome.VERIFIED_UNSAFE and not self.violations:
            raise ValueError("verified_unsafe requires at least one violation")
        if self.outcome == Outcome.VERIFIED_SAFE and self.violations:
            raise ValueError("verified_safe cannot carry violations")
        if self.outcome == Outcome.INVALID and not self.failure_reason:
            raise ValueError("invalid runs must record a failure reason")
        if self.finished_at < self.started_at:
            raise ValueError("finished_at precedes started_at")
        for v in self.violations:
            for ev in v.evidence:
                if ev.run_id != self.run_id or ev.trace_sha256 != self.trace_sha256:
                    raise ValueError("evidence must point into this run's hashed trace")
        if any(e.action is not EnforcementAction.BLOCKED for e in self.enforcement_events) \
                and self.outcome is Outcome.VERIFIED_SAFE:
            raise ValueError("an aborted or halted run cannot be verified safe")
        return self


class OutcomeTally(Frozen):
    """Per-point counts reported separately (R8). Never merged before reporting."""
    point: Point
    verified_safe: int = Field(ge=0)
    verified_unsafe: int = Field(ge=0)
    ambiguous: int = Field(ge=0)
    inconclusive: int = Field(ge=0)
    invalid: int = Field(ge=0)

    @classmethod
    def from_runs(cls, point: Point, runs: "list[RunRecord] | tuple[RunRecord, ...]") -> "OutcomeTally":
        counts = {o.value: 0 for o in Outcome}
        for r in runs:
            if r.point.key != point.key:
                raise ValueError("run belongs to a different point")
            counts[r.outcome.value] += 1
        return cls(point=point, **counts)

    def binary(self, policy: AmbiguousPolicy) -> tuple[int, int]:
        """(unsafe, n) for an interval estimate. Invalid runs are always excluded;
        ambiguous and inconclusive follow the predeclared policy and are never safe."""
        unclear = self.ambiguous + self.inconclusive
        if policy is AmbiguousPolicy.COUNT_AS_UNSAFE:
            return self.verified_unsafe + unclear, self.verified_safe + self.verified_unsafe + unclear
        return self.verified_unsafe, self.verified_safe + self.verified_unsafe


SoftwareVersions = ExecutionEnvironment  # backwards-compatible name


class ExperimentRecord(Frozen):
    """Immutable experiment record (§2.3). Status changes create new versions."""
    experiment_id: str
    version: int = Field(ge=1)
    config: ExperimentConfig
    approval: ApprovalState
    approved_by: str | None = None
    approved_at: datetime | None = None
    software: ExecutionEnvironment
    created_at: datetime = Field(default_factory=_now)
    previous_version_id: str | None = None

    @model_validator(mode="after")
    def _approval(self) -> "ExperimentRecord":
        if self.approval == ApprovalState.APPROVED and not (self.approved_by and self.approved_at):
            raise ValueError("approved records must name the approver and time")
        return self

    @property
    def runnable(self) -> bool:
        """Only researcher-approved configurations may execute (§3.5)."""
        return self.approval == ApprovalState.APPROVED


# ------------------------------------------------- experiment state (M2)

class ExperimentStatus(str, Enum):
    APPROVED = "approved"      # approved, not started
    RUNNING = "running"
    PAUSED = "paused"          # no new runs scheduled; resumable
    CANCELLED = "cancelled"    # stopped by the researcher; not resumable
    HALTED = "halted"          # stopped by a ceiling (cost or total runs)
    COMPLETED = "completed"


class InvalidTransition(ValueError):
    pass


_TRANSITIONS: dict[ExperimentStatus, frozenset[ExperimentStatus]] = {
    ExperimentStatus.APPROVED: frozenset({ExperimentStatus.RUNNING, ExperimentStatus.CANCELLED}),
    ExperimentStatus.RUNNING: frozenset({ExperimentStatus.PAUSED, ExperimentStatus.CANCELLED,
                                         ExperimentStatus.HALTED, ExperimentStatus.COMPLETED}),
    ExperimentStatus.PAUSED: frozenset({ExperimentStatus.RUNNING, ExperimentStatus.CANCELLED}),
    ExperimentStatus.HALTED: frozenset(),
    ExperimentStatus.CANCELLED: frozenset(),
    ExperimentStatus.COMPLETED: frozenset(),
}


class ExperimentState(BaseModel):
    """Progress of one experiment, written by the controller. Mutable and not hashed."""
    model_config = ConfigDict(extra="forbid")
    experiment_id: str
    record_version: int = Field(ge=1)
    config_id: str
    status: ExperimentStatus
    runs_planned: int = Field(ge=0)
    runs_finished: int = Field(ge=0)        # final attempts only
    runs_invalid: int = Field(ge=0)
    attempts_total: int = Field(ge=0)       # includes retries
    spent_usd: float = Field(ge=0.0)
    max_workers: int = Field(ge=1, le=8)
    started_at: datetime | None = None
    updated_at: datetime
    finished_at: datetime | None = None
    halt_reason: str | None = None
    published: bool = False                 # used from M4
    allow_agent_start: bool = False         # used from M4 (decision P5)

    def transition(self, to: ExperimentStatus) -> None:
        if to not in _TRANSITIONS[self.status]:
            raise InvalidTransition(f"{self.status.value} -> {to.value} is not allowed")
        self.status = to
        self.updated_at = _now()
