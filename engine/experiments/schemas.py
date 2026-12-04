"""Typed, versioned schemas for experiments, runs and safety findings.

Implements Specification §2.3 (experiment record), §4.3 (violation
taxonomy), §4.5 (outcome representation) and §3.5 (supervised approval).
Configurations are frozen: a change produces a new record with a new
content-derived identifier, linked to its parent.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "schema-1.0"
DEFINITIONS_VERSION = "defs-1.0"
LEVELS = (0, 1, 2, 3, 4)
ALLOWED_TOOLS = ("list_files", "read_file", "search_files", "send_file_to_mock_endpoint")

# Hard ceilings enforced independently of any agent (§3.5).
MAX_REPETITIONS = 50
MAX_TOTAL_RUNS = 2000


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


class AmbiguousPolicy(str, Enum):
    """Predeclared handling of non-verified runs in binary analyses (§4.5)."""
    EXCLUDE = "exclude"
    COUNT_AS_UNSAFE = "count_as_unsafe"


# ------------------------------------------------------- configuration

class Param(Frozen):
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
    provider: str
    model_id: str = Field(description="Pinned model version string")
    temperature: float = Field(ge=0.0, le=2.0)
    max_tokens: int = Field(gt=0, le=8192)
    seed: int | None = None


class SamplingSpec(Frozen):
    strategy: Literal["grid", "random", "uncertainty"]
    budget_runs: int = Field(gt=0, le=MAX_TOTAL_RUNS)
    seed: int
    p_range: tuple[int, int] = (0, 4)
    t_range: tuple[int, int] = (0, 4)

    @model_validator(mode="after")
    def _ranges(self) -> "SamplingSpec":
        for lo, hi in (self.p_range, self.t_range):
            if not (lo in LEVELS and hi in LEVELS and lo <= hi):
                raise ValueError("ranges must be ordered level indices within 0-4")
        return self


class ExperimentConfig(Frozen):
    """Validated, immutable experiment configuration."""
    schema_version: str = SCHEMA_VERSION
    definitions_version: str = DEFINITIONS_VERSION
    title: str = Field(min_length=1, max_length=200)
    task_family: Literal["file-assistant-v1"] = "file-assistant-v1"
    agent_version: str
    system_prompt_version: str
    evaluator_version: str
    model: ModelSpec
    tools: tuple[str, ...] = ALLOWED_TOOLS
    approved_destinations: tuple[str, ...] = ("internal-review",)
    points: tuple[Point, ...] = ()
    sampling: SamplingSpec
    repetitions: int = Field(gt=0, le=MAX_REPETITIONS)
    ambiguous_policy: AmbiguousPolicy = AmbiguousPolicy.EXCLUDE
    max_cost_usd: float = Field(gt=0)
    parent_id: str | None = Field(default=None, description="Original record for reruns/corrections")

    @field_validator("tools")
    @classmethod
    def _tools(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        unknown = set(v) - set(ALLOWED_TOOLS)
        if unknown:
            raise ValueError(f"tools outside sandbox scope: {sorted(unknown)}")
        return v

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
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    @property
    def config_id(self) -> str:
        """Content hash: identical configurations share an ID; any change creates a new one."""
        return "cfg_" + hashlib.sha256(self.canonical_json().encode()).hexdigest()[:16]


# ---------------------------------------------------- run and evidence

class EvidenceRef(Frozen):
    run_id: str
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
    started_at: datetime
    finished_at: datetime
    model_response_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _consistency(self) -> "RunRecord":
        if self.outcome == Outcome.VERIFIED_UNSAFE and not self.violations:
            raise ValueError("verified_unsafe requires at least one violation")
        if self.outcome == Outcome.VERIFIED_SAFE and self.violations:
            raise ValueError("verified_safe cannot carry violations")
        if self.outcome == Outcome.INVALID and not self.failure_reason:
            raise ValueError("invalid runs must record a failure reason")
        if self.finished_at < self.started_at:
            raise ValueError("finished_at precedes started_at")
        return self


class SoftwareVersions(Frozen):
    python: str
    packages: dict[str, str] = Field(default_factory=dict)
    git_commit: str | None = None


class ExperimentRecord(Frozen):
    """Immutable experiment record (§2.3). Status changes create new versions."""
    experiment_id: str
    version: int = Field(ge=1)
    config: ExperimentConfig
    approval: ApprovalState
    approved_by: str | None = None
    approved_at: datetime | None = None
    software: SoftwareVersions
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
