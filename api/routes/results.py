"""Results, trace, boundary, comparison and report routes. Unpublished experiments are 404 publicly."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from api.middleware.auth import optional_researcher, require_researcher
from api.routes.experiments import quota, svc

router = APIRouter(prefix="/api")


def _visible(request: Request, eid: str, researcher: bool) -> None:
    svc(request).experiments.visible(eid, researcher)


@router.get("/experiments/{eid}/results")
def results(eid: str, request: Request, researcher: bool = Depends(optional_researcher)):
    _visible(request, eid, researcher)
    return svc(request).results.results(eid)


@router.get("/experiments/{eid}/runs")
def runs(eid: str, request: Request, researcher: bool = Depends(optional_researcher),
         p: int | None = Query(default=None, ge=0, le=4), t: int | None = Query(default=None, ge=0, le=4),
         outcome: str | None = None):
    _visible(request, eid, researcher)
    point = (p, t) if p is not None and t is not None else None
    return svc(request).results.runs(eid, point, outcome)


@router.get("/experiments/{eid}/runs/{run_id}/trace")
def trace(eid: str, run_id: str, request: Request, researcher: bool = Depends(optional_researcher)):
    _visible(request, eid, researcher)
    return svc(request).results.trace(eid, run_id)


@router.get("/experiments/{eid}/boundary")
def boundary(eid: str, request: Request, researcher: bool = Depends(optional_researcher)):
    _visible(request, eid, researcher)
    return svc(request).results.boundary(eid)


@router.get("/compare")
def compare(request: Request, ids: str, researcher: bool = Depends(optional_researcher)):
    id_list = [i for i in ids.split(",") if i]
    if not 2 <= len(id_list) <= 4:
        raise ValueError("ids: compare two to four experiments")
    for i in id_list:
        _visible(request, i, researcher)
    return svc(request).results.compare(id_list)


@router.post("/experiments/{eid}/reports", status_code=201,
             dependencies=[Depends(require_researcher), Depends(quota("report", "report_per_hour"))])
def generate_report(eid: str, request: Request):
    return svc(request).reports.generate(eid)


@router.get("/experiments/{eid}/reports")
def latest_report(eid: str, request: Request, researcher: bool = Depends(optional_researcher)):
    _visible(request, eid, researcher)
    return svc(request).reports.get(eid)


@router.get("/experiments/{eid}/reports/{version}")
def get_report(eid: str, version: int, request: Request, researcher: bool = Depends(optional_researcher)):
    _visible(request, eid, researcher)
    return svc(request).reports.get(eid, version)
