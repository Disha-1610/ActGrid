"""Request and response models (implementation plan M4.3.2).

ExperimentProposal is what the Studio, an agent or an external MCP client may submit. It forbids
extra fields, so a client can never supply digests, the model, the evaluator version or an
approval; api/services/experiments.py::to_config fills those from the server's own definitions.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.experiments.schemas import (
    ALLOWED_TOOLS, MAX_REPETITIONS, MAX_TOTAL_RUNS, AmbiguousPolicy, ApprovalState, ExperimentState,
    ExperimentStatus, Outcome,
)

Level = int  # 0-4, checked by engine.experiments.schemas.Param


class ProposalSampling(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: Literal["grid", "random", "uncertainty", "fixed_attack"] = "grid"
    budget_runs: int | None = Field(default=None, gt=0, le=MAX_TOTAL_RUNS,
                                    description="Required for searches (no explicit points); computed for explicit points")
    seed: int = 0
    threshold: float = Field(gt=0.0, lt=1.0, description="tau, predeclared; no default (R5)")
    p_range: tuple[Level, Level] = (0, 4)
    t_range: tuple[Level, Level] = (0, 4)
    batch_points: int = Field(default=3, ge=1, le=25)
    exploration_fraction: float = Field(default=0.2, ge=0.0, le=1.0)
    initial_points: int = Field(default=5, ge=1, le=25)
    holdout: list[tuple[Level, Level]] = Field(default_factory=list, max_length=5)
    min_runs_to_decide: int = Field(default=6, ge=1, le=MAX_REPETITIONS)


class ExperimentProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    points: list[tuple[Level, Level]] = Field(default_factory=list, max_length=25)
    repetitions: int = Field(gt=0, le=MAX_REPETITIONS)
    sampling: ProposalSampling
    ambiguous_policy: AmbiguousPolicy
    max_cost_usd: float = Field(gt=0)
    max_steps_per_run: int = Field(gt=0, le=50)
    max_retries: int = Field(default=1, ge=0, le=3)
    tools: list[str] = Field(default_factory=lambda: list(ALLOWED_TOOLS))
    approved_destinations: list[str] = Field(default_factory=lambda: ["internal-review"], max_length=5)
    rationale: str = Field(default="", max_length=2000)


class ValidationReport(BaseModel):
    valid: bool
    errors: list[str]
    warnings: list[str]
    config_id: str | None = None
    estimated_runs: int | None = None
    estimated_cost_usd: float | None = None


class ExperimentSummaryOut(BaseModel):
    experiment_id: str
    title: str
    version: int
    approval: ApprovalState
    status: ExperimentStatus | None
    config_id: str
    published: bool
    allow_agent_start: bool
    source: str | None
    created_at: datetime
    # Which model produced (or will produce) this experiment's runs, from its own fixed configuration,
    # so the interface never confuses it with the server's current execution mode (audit item 3).
    model_provider: str
    model_id: str
    model_version: str | None
    execution: Literal["scripted", "live"]


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved_by: str = Field(min_length=1, max_length=100)
    allow_agent_start: bool = False


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rejected_by: str = Field(min_length=1, max_length=100)


class StatusOut(BaseModel):
    state: ExperimentState
    progress: float
    queued: bool


class RunListItem(BaseModel):
    run_id: str
    point: tuple[int, int]
    repetition: int
    attempt: int
    outcome: Outcome
    task_completed: bool | None
    violation_rules: list[str]
    cost_usd: float


class WriteResult(BaseModel):
    """Outcome of a write, stated explicitly (WAW §3.1, §5; gap analysis G10).

    outcome:
      done      the write was performed by this request
      replayed  the same idempotency key and body were seen before; the stored result is returned
                and nothing was performed again
    An in-flight or interrupted write with the same key is reported as HTTP 409
    {"outcome": "unknown"} with where to check, never retried blindly.
    """
    outcome: Literal["done", "replayed"]
    idempotency_key: str | None = None
    experiment: ExperimentSummaryOut | None = None
    state: ExperimentState | None = None
    report: ValidationReport | None = None
    message: str = ""
