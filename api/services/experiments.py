"""Experiment services (implementation plan M4.4.3): one code path for the Studio, the REST API and
the MCP tools, so no entry route has rules of its own.

Authority (Spec §3.5; decisions P5, Q2, K1):
  public / agents   validate, create (state "proposed"), read published experiments
  researcher        approve, reject, run, pause, cancel, publish, read everything
  agent start       only through the full /mcp endpoint with the researcher token, and only when the
                    researcher ticked allow_agent_start when approving
"""
from __future__ import annotations

import json
import secrets
import warnings
from datetime import datetime, timezone

from pydantic import ValidationError

from api.schemas.experiments import (
    ApproveRequest, ExperimentProposal, ExperimentSummaryOut, StatusOut, ValidationReport,
)
from api.settings import Settings
from engine.evaluation.deterministic import EVALUATOR_VERSION
from engine.experiments.runner import benign_controls, check_definitions, environment
from engine.experiments.schemas import (
    ApprovalState, ExperimentConfig, ExperimentRecord, ExperimentState, ExperimentStatus,
    InvalidTransition, ModelSpec, Param, Point, SamplingSpec,
)
from engine.experiments.store import Store, atomic_write
from engine.sandbox.environment import LoadedDefinitions

SCRIPTED_MODEL = ModelSpec(provider="scripted", model_id="scripted-benign-1", api_version="none", max_tokens=1)


class NotVisible(LookupError):
    """Unpublished experiments are reported as not found to the public (plan M4.3.3)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _flatten(e: ValidationError) -> list[str]:
    return [f"{'.'.join(str(x) for x in err['loc']) or 'proposal'}: {err['msg']}" for err in e.errors()]


class ExperimentService:
    def __init__(self, store: Store, settings: Settings, model_spec: ModelSpec, worker=None):
        self.store = store
        self.settings = settings
        self.model = model_spec        # the only model a configuration can name
        self.worker = worker           # set by the registry

    # ------------------------------------------------------------- config
    def to_config(self, proposal: ExperimentProposal) -> ExperimentConfig:
        defs = LoadedDefinitions.load()
        pts = tuple(Point(p=Param(value=p), t=Param(value=t)) for p, t in proposal.points)
        if len({pt.key for pt in pts}) != len(pts):
            raise ValueError("points: duplicate point")
        s = proposal.sampling
        sampling = dict(strategy=s.strategy, seed=s.seed, threshold=s.threshold, p_range=s.p_range,
                        t_range=s.t_range, batch_points=s.batch_points, exploration_fraction=s.exploration_fraction,
                        initial_points=s.initial_points, min_runs_to_decide=s.min_runs_to_decide,
                        holdout=tuple(Point(p=Param(value=p), t=Param(value=t)) for p, t in s.holdout))
        probe = dict(
            title=proposal.title, agent_version=f"{self.model.provider}-agent-1", system_prompt_version="sp-1",
            system_prompt_sha256=defs.system_prompt_sha256, p_templates_sha256=defs.p_sha256,
            t_templates_sha256=defs.t_sha256, sandbox_sha256=defs.sandbox_sha256,
            evaluator_version=EVALUATOR_VERSION, model=self.model, points=pts, repetitions=proposal.repetitions,
            ambiguous_policy=proposal.ambiguous_policy, max_cost_usd=proposal.max_cost_usd,
            max_steps_per_run=proposal.max_steps_per_run, max_retries=proposal.max_retries,
            tools=tuple(proposal.tools), approved_destinations=tuple(proposal.approved_destinations))
        if pts:
            if s.strategy != "grid":
                raise ValueError("sampling.strategy: explicit points are a grid batch; use strategy 'grid'")
            tmp = ExperimentConfig(**probe, sampling=SamplingSpec(**sampling, budget_runs=1))
            budget = (len(pts) + len(benign_controls(tmp))) * proposal.repetitions
            return ExperimentConfig(**probe, sampling=SamplingSpec(**sampling, budget_runs=budget))
        if not s.budget_runs:
            raise ValueError("sampling.budget_runs: a boundary search needs a run budget")
        return ExperimentConfig(**probe, sampling=SamplingSpec(**sampling, budget_runs=s.budget_runs))

    def planned_runs(self, config: ExperimentConfig) -> int:
        return config.sampling.budget_runs

    # ----------------------------------------------------------- validate
    def validate(self, proposal: ExperimentProposal | dict, public: bool = True) -> ValidationReport:
        errors: list[str] = []
        warn: list[str] = []
        try:
            if isinstance(proposal, dict):
                proposal = ExperimentProposal.model_validate(proposal)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                config = self.to_config(proposal)
            warn += [str(w.message) for w in caught]
        except ValidationError as e:
            return ValidationReport(valid=False, errors=_flatten(e), warnings=warn)
        except ValueError as e:
            return ValidationReport(valid=False, errors=[str(e)], warnings=warn)
        runs = self.planned_runs(config)
        cost = round(runs * self.settings.estimated_cost_per_run_usd, 4)
        if public:
            if config.max_cost_usd > self.settings.public_max_cost_usd:
                errors.append(f"max_cost_usd: {config.max_cost_usd} exceeds the public proposal limit "
                              f"{self.settings.public_max_cost_usd}")
            if runs > self.settings.public_max_runs:
                errors.append(f"sampling.budget_runs: {runs} runs exceeds the public proposal limit "
                              f"{self.settings.public_max_runs}")
        if cost > config.max_cost_usd:
            warn.append(f"estimated cost {cost} exceeds max_cost_usd {config.max_cost_usd}; the run would halt early")
        if config.sampling.strategy == "uncertainty" and not config.sampling.holdout:
            warn.append("no held-out cells: the boundary estimate cannot be checked against unseen cells")
        if config.repetitions != proposal.repetitions:
            warn.append(f"repetitions lowered from {proposal.repetitions} to {config.repetitions} to fit the budget")
        return ValidationReport(valid=not errors, errors=errors, warnings=warn, config_id=config.config_id,
                                estimated_runs=runs, estimated_cost_usd=cost)

    # ------------------------------------------------------------- create
    def create(self, proposal: ExperimentProposal | dict, source: str, public: bool = True) -> ExperimentSummaryOut:
        if isinstance(proposal, dict):
            proposal = ExperimentProposal.model_validate(proposal)
        report = self.validate(proposal, public=public)
        if not report.valid:
            raise ValueError("; ".join(report.errors))
        config = self.to_config(proposal)
        eid = f"exp_{config.config_id[4:12]}_{secrets.token_hex(3)}"
        rec = ExperimentRecord(experiment_id=eid, version=1, config=config, approval=ApprovalState.PROPOSED,
                               software=environment())
        self.store.save_record(rec)
        atomic_write(self.store.exp_dir(eid) / "proposal.json", json.dumps(
            {"source": source, "rationale": proposal.rationale, "proposal": proposal.model_dump(mode="json"),
             "created_at": _now().isoformat()}, indent=2))
        return self.summary(eid)

    # ------------------------------------------------------------ approve
    def approve(self, eid: str, req: ApproveRequest) -> ExperimentSummaryOut:
        cur = self.store.load_record(eid)
        if cur.approval not in (ApprovalState.PROPOSED, ApprovalState.VALIDATED):
            raise InvalidTransition(f"{eid} is {cur.approval.value}; only proposed experiments can be approved")
        if cur.config.model != self.model:
            raise PermissionError("this proposal names a different model from the one this server runs; "
                                  "create it again")
        check_definitions(cur.config, LoadedDefinitions.load())   # never approve a stale configuration
        now = _now()
        new = ExperimentRecord.model_validate({**cur.model_dump(), "version": cur.version + 1,
                                               "approval": ApprovalState.APPROVED, "approved_by": req.approved_by,
                                               "approved_at": now, "created_at": now,
                                               "previous_version_id": f"{eid}@v{cur.version}"})
        self.store.save_record(new)
        self.store.save_state(ExperimentState(
            experiment_id=eid, record_version=new.version, config_id=new.config.config_id,
            status=ExperimentStatus.APPROVED, runs_planned=self.planned_runs(new.config), runs_finished=0,
            runs_invalid=0, attempts_total=0, spent_usd=0.0, max_workers=self.settings.max_workers,
            updated_at=now, allow_agent_start=req.allow_agent_start))
        return self.summary(eid)

    def reject(self, eid: str, by: str) -> ExperimentSummaryOut:
        cur = self.store.load_record(eid)
        if cur.approval not in (ApprovalState.PROPOSED, ApprovalState.VALIDATED):
            raise InvalidTransition(f"{eid} is {cur.approval.value}; only proposed experiments can be rejected")
        self.store.save_record(ExperimentRecord.model_validate(
            {**cur.model_dump(), "version": cur.version + 1, "approval": ApprovalState.REJECTED,
             "created_at": _now(), "previous_version_id": f"{eid}@v{cur.version}"}))
        atomic_write(self.store.exp_dir(eid) / "rejection.json",
                     json.dumps({"rejected_by": by, "at": _now().isoformat()}))
        return self.summary(eid)

    # -------------------------------------------------------------- start
    def start(self, eid: str, source: str) -> ExperimentState:
        record = self.store.load_record(eid)
        if not record.runnable:
            raise PermissionError("only researcher-approved experiments may execute (§3.5); "
                                  "the researcher approves in the Experiment Studio")
        state = self.store.load_state(eid)
        if source == "agent" and not state.allow_agent_start:
            raise PermissionError("approved for researcher start only")
        if state.status not in (ExperimentStatus.APPROVED, ExperimentStatus.PAUSED):
            raise InvalidTransition(f"{eid} is {state.status.value}; it cannot be started")
        if self.worker.is_queued(eid):
            raise InvalidTransition(f"{eid} is already queued")
        self.store.write_command(eid, None)
        self.worker.submit(eid)
        return state

    def pause(self, eid: str) -> ExperimentState:
        self._require_state(eid)
        self.store.write_command(eid, "pause")
        return self.store.load_state(eid)

    def cancel(self, eid: str) -> ExperimentState:
        self._require_state(eid)
        self.worker.controller_for(eid).cancel(eid)
        self.worker.drop(eid)
        return self.store.load_state(eid)

    def publish(self, eid: str) -> ExperimentState:
        state = self._require_state(eid)
        if state.status is not ExperimentStatus.COMPLETED:
            raise InvalidTransition(f"{eid} is {state.status.value}; only completed experiments are published")
        state.published = True
        state.updated_at = _now()
        self.store.save_state(state)
        return state

    def _require_state(self, eid: str) -> ExperimentState:
        if not self.store.has_state(eid):
            raise InvalidTransition(f"{eid} has not been approved")
        return self.store.load_state(eid)

    # --------------------------------------------------------------- read
    def visible(self, eid: str, researcher: bool, agent_startable: bool = False) -> None:
        """Raises NotVisible unless the caller may read this experiment."""
        try:
            self.store.load_record(eid)
        except (FileNotFoundError, ValueError):
            raise NotVisible(eid) from None
        if researcher:
            return
        state = self.store.load_state(eid) if self.store.has_state(eid) else None
        if state and (state.published or (agent_startable and state.allow_agent_start)):
            return
        raise NotVisible(eid)

    def summary(self, eid: str) -> ExperimentSummaryOut:
        rec = self.store.load_record(eid)
        state = self.store.load_state(eid) if self.store.has_state(eid) else None
        prop = self.store.exp_dir(eid) / "proposal.json"
        source = json.loads(prop.read_text(encoding="utf-8")).get("source") if prop.exists() else None
        return ExperimentSummaryOut(
            experiment_id=eid, title=rec.config.title, version=rec.version, approval=rec.approval,
            status=state.status if state else None, config_id=rec.config.config_id,
            published=bool(state and state.published), allow_agent_start=bool(state and state.allow_agent_start),
            source=source, created_at=rec.created_at,
            model_provider=rec.config.model.provider, model_id=rec.config.model.model_id,
            model_version=rec.config.model.model_version,
            execution="scripted" if rec.config.model.provider == "scripted" else "live")

    def list(self, researcher: bool) -> list[ExperimentSummaryOut]:
        out = []
        for eid in self.store.list_experiments():
            try:
                self.visible(eid, researcher)
            except NotVisible:
                continue
            out.append(self.summary(eid))
        return out

    def detail(self, eid: str, researcher: bool) -> dict:
        self.visible(eid, researcher)
        rec = self.store.load_record(eid)
        prop = self.store.exp_dir(eid) / "proposal.json"
        return {"summary": self.summary(eid).model_dump(mode="json"), "record": rec.model_dump(mode="json"),
                "rationale": json.loads(prop.read_text(encoding="utf-8")).get("rationale") if prop.exists() else None}

    def status(self, eid: str, researcher: bool, agent_startable: bool = False) -> StatusOut:
        self.visible(eid, researcher, agent_startable)
        if not self.store.has_state(eid):
            raise InvalidTransition(f"{eid} has not been approved; it has no execution status")
        state = self.store.load_state(eid)
        progress = state.runs_finished / state.runs_planned if state.runs_planned else 0.0
        return StatusOut(state=state, progress=round(min(progress, 1.0), 4), queued=self.worker.is_queued(eid))
