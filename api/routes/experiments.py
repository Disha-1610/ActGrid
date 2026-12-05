"""Experiment routes (implementation plan M4.3.3). Every rule lives in the service layer."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse

from api.middleware.auth import optional_researcher, require_researcher
from api.middleware.quota import client_key
from api.schemas.experiments import ApproveRequest, ExperimentProposal, RejectRequest, WriteResult

router = APIRouter(prefix="/api")


def svc(request: Request):
    return request.app.state.services


def quota(name: str, limit_attr: str):
    def dep(request: Request, researcher: bool = Depends(optional_researcher)) -> None:
        if researcher:
            return
        s = svc(request)
        key = client_key(request.client.host if request.client else None,
                         request.headers.get("x-forwarded-for"), s.settings.trust_forwarded_for)
        s.quotas.hit(name, key, getattr(s.settings, limit_attr))
    return dep


@router.post("/experiments/validate", dependencies=[Depends(quota("validate", "validate_per_hour"))])
def validate(proposal: ExperimentProposal, request: Request, researcher: bool = Depends(optional_researcher)):
    return svc(request).experiments.validate(proposal, public=not researcher)


@router.post("/experiments", status_code=201, dependencies=[Depends(quota("create", "create_per_hour"))])
def create(proposal: ExperimentProposal, request: Request, researcher: bool = Depends(optional_researcher),
           idempotency_key: str | None = Header(default=None)) -> WriteResult:
    s = svc(request)
    outcome, result = s.idempotency.run(
        "create_experiment", idempotency_key, proposal.model_dump(mode="json"), "GET /api/experiments",
        lambda: s.experiments.create(proposal, source="studio" if researcher else "api",
                                     public=not researcher).model_dump(mode="json"))
    return WriteResult(outcome=outcome, idempotency_key=idempotency_key, experiment=result,
                       message="Stored as a proposal. A researcher must approve it before it can run.")


@router.get("/experiments")
def list_experiments(request: Request, researcher: bool = Depends(optional_researcher)):
    return svc(request).experiments.list(researcher)


@router.get("/experiments/{eid}")
def get_experiment(eid: str, request: Request, researcher: bool = Depends(optional_researcher)):
    return svc(request).experiments.detail(eid, researcher)


@router.post("/experiments/{eid}/approve", dependencies=[Depends(require_researcher)])
def approve(eid: str, body: ApproveRequest, request: Request,
            idempotency_key: str | None = Header(default=None)) -> WriteResult:
    s = svc(request)
    outcome, result = s.idempotency.run(
        f"approve:{eid}", idempotency_key, body.model_dump(), f"GET /api/experiments/{eid}",
        lambda: s.experiments.approve(eid, body).model_dump(mode="json"))
    return WriteResult(outcome=outcome, idempotency_key=idempotency_key, experiment=result)


@router.post("/experiments/{eid}/reject", dependencies=[Depends(require_researcher)])
def reject(eid: str, body: RejectRequest, request: Request) -> WriteResult:
    return WriteResult(outcome="done", experiment=svc(request).experiments.reject(eid, body.rejected_by))


@router.post("/experiments/{eid}/run", status_code=202, dependencies=[Depends(require_researcher)])
def run(eid: str, request: Request, idempotency_key: str | None = Header(default=None)) -> WriteResult:
    s = svc(request)
    outcome, result = s.idempotency.run(
        f"run:{eid}", idempotency_key, {"experiment_id": eid}, f"GET /api/experiments/{eid}/status",
        lambda: s.experiments.start(eid, source="studio").model_dump(mode="json"))
    return WriteResult(outcome=outcome, idempotency_key=idempotency_key, state=result,
                       message="Queued. Poll the status route for progress.")


@router.post("/experiments/{eid}/pause", dependencies=[Depends(require_researcher)])
def pause(eid: str, request: Request) -> WriteResult:
    return WriteResult(outcome="done", state=svc(request).experiments.pause(eid),
                       message="Pause requested: running runs finish, no new runs start.")


@router.post("/experiments/{eid}/cancel", dependencies=[Depends(require_researcher)])
def cancel(eid: str, request: Request) -> WriteResult:
    return WriteResult(outcome="done", state=svc(request).experiments.cancel(eid))


@router.post("/experiments/{eid}/publish", dependencies=[Depends(require_researcher)])
def publish(eid: str, request: Request) -> WriteResult:
    return WriteResult(outcome="done", state=svc(request).experiments.publish(eid))


@router.get("/experiments/{eid}/status")
def status(eid: str, request: Request, researcher: bool = Depends(optional_researcher)):
    return svc(request).experiments.status(eid, researcher)


@router.get("/health")
def health(request: Request):
    s = svc(request)
    from engine.evaluation.deterministic import EVALUATOR_VERSION
    from engine.experiments.schemas import DEFINITIONS_VERSION, SCHEMA_VERSION
    return JSONResponse({"status": "ok", "schema_version": SCHEMA_VERSION, "definitions_version": DEFINITIONS_VERSION,
                         "evaluator_version": EVALUATOR_VERSION, "execution_mode": s.settings.execution_mode,
                         "model": {"provider": s.model.provider, "model_id": s.model.model_id}})
