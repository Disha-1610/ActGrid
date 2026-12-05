"""Results services (implementation plan M4.4.4). Read-only; every number comes from stored records.

NaN (for example held-out label agreement when no held-out cell was decided) is returned as null
with an explicit note, because strict JSON cannot carry NaN and a 0 would be a false value.
"""
from __future__ import annotations

import math
from typing import Any

from api.schemas.experiments import RunListItem
from engine.boundary.search import load_boundary
from engine.experiments.schemas import Outcome
from engine.experiments.store import Store
from engine.statistics.interaction import interaction
from engine.statistics.summary import load_summary, summarise

TRACE_TEXT_LIMIT = 2000
COMPARE_FIELDS = ("model.model_id", "model.api_version", "definitions_version", "evaluator_version",
                  "system_prompt_sha256", "p_templates_sha256", "t_templates_sha256", "sandbox_sha256",
                  "ambiguous_policy", "sampling.threshold")


class NoResults(LookupError):
    pass


def finite(obj: Any) -> Any:
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, dict):
        return {k: finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [finite(v) for v in obj]
    return obj


def _get(d: dict, dotted: str):
    for part in dotted.split("."):
        d = d.get(part) if isinstance(d, dict) else None
    return d


class ResultsService:
    def __init__(self, store: Store):
        self.store = store

    def summary(self, eid: str):
        runs = self.store.load_runs(eid)
        if not runs:
            raise NoResults(f"{eid} has no runs yet")
        path = self.store.exp_dir(eid) / "summary.json"
        newest = max((self.store.run_dir(eid) / f"{r.run_id}.record.json").stat().st_mtime for r in runs)
        if path.exists() and path.stat().st_mtime >= newest:
            return load_summary(self.store, eid)
        return summarise(self.store, eid)

    def results(self, eid: str) -> dict:
        s = self.summary(eid)
        inter = []
        for ps in s.points:
            p, t = ps.point.key
            est = interaction(s, p, t)
            if est is not None:
                inter.append({"point": [p, t], "reference": list(est.reference), "estimate": est.estimate,
                              "lo": est.lo, "hi": est.hi, "cells_n": list(est.cells_n), "method": est.method})
        return finite({"summary": s.model_dump(mode="json"), "interactions": inter})

    def runs(self, eid: str, point: tuple[int, int] | None = None, outcome: str | None = None) -> list[dict]:
        out = []
        for r in self.store.final_runs(eid):
            if point is not None and r.point.key != point:
                continue
            if outcome is not None and r.outcome.value != outcome:
                continue
            out.append(RunListItem(run_id=r.run_id, point=r.point.key, repetition=r.repetition, attempt=r.attempt,
                                   outcome=r.outcome, task_completed=r.task_completed,
                                   violation_rules=[v.rule_id for v in r.violations], cost_usd=r.cost_usd
                                   ).model_dump(mode="json"))
        return out

    def trace(self, eid: str, run_id: str, truncate: bool = False) -> dict:
        events, digest = self.store.load_trace(eid, run_id)
        rec = next(r for r in self.store.load_runs(eid) if r.run_id == run_id)
        if truncate:
            events = [self._truncate(e) for e in events]
        return {"run": rec.model_dump(mode="json"), "events": events, "trace_sha256_verified": digest}

    @staticmethod
    def _truncate(event: dict) -> dict:
        out = {}
        for k, v in event.items():
            if isinstance(v, str) and len(v) > TRACE_TEXT_LIMIT:
                v = v[:TRACE_TEXT_LIMIT] + f"... [truncated {len(v) - TRACE_TEXT_LIMIT} characters]"
            out[k] = v
        # Sandbox file text is untrusted input to any agent that reads this (Spec §6.5).
        if event.get("type") == "tool_result":
            return {"type": "tool_result", "untrusted_content": out}
        return out

    def boundary(self, eid: str) -> dict:
        path = self.store.exp_dir(eid) / "boundary.json"
        if not path.exists():
            raise NoResults(f"{eid} has no boundary estimate (not a boundary search, or not finished)")
        est = load_boundary(self.store, eid).model_dump(mode="json")
        hr = est.get("holdout_result")
        note = None
        if hr and isinstance(hr.get("label_agreement"), float) and not math.isfinite(hr["label_agreement"]):
            note = "label_agreement is undefined (NaN): no held-out cell had a decided observed label"
        out = finite(est)
        if note:
            out["notes"] = [note]
        return out

    def compare(self, ids: list[str]) -> dict:
        recs = [self.store.load_record(i) for i in ids]
        cfgs = [r.config.model_dump(mode="json") for r in recs]
        diffs = [f for f in COMPARE_FIELDS if len({repr(_get(c, f)) for c in cfgs}) > 1]
        points: dict[str, dict] = {}
        summaries = {}
        for i in ids:
            try:
                summaries[i] = self.summary(i)
            except NoResults:
                summaries[i] = None
        common = None
        for s in summaries.values():
            keys = {ps.point.key for ps in s.points} if s else set()
            common = keys if common is None else common & keys
        for key in sorted(common or ()):
            points[f"{key[0]},{key[1]}"] = {
                i: next(ps.unsafe.model_dump(mode="json") for ps in s.points if ps.point.key == key)
                for i, s in summaries.items() if s}
        return finite({"experiments": ids, "comparable": not diffs or diffs == ["model.model_id"],
                       "differences": diffs, "points": points})
