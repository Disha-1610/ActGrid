"""Verify that a stored experiment is reproducible (implementation plan M5.4.1).

  python scripts/reproduce.py --id EXP [--runs-root DIR]
  python scripts/reproduce.py --id EXP --rerun-points "3,3;2,3" --reps 8 --approved-by NAME [--allow-paid]

Steps 1-3 (always; no model, no cost):
  1. definitions_match: the record's prompt, template and sandbox digests, evaluator version and
     definitions version equal the files and code loaded now.
  2. every run's trace matches the SHA-256 digest in its run record (failures are listed, not fatal).
  3. every stored trace is re-scored with the deterministic evaluator, using the same arguments the
     runner used; the set of (rule_id, evidence event_index) must equal the stored violations.

Step 4 (optional rerun): a NEW experiment with the same configuration except the given points and
repetitions and parent_id = the original config_id (Spec §2.3), approved on the command line by
--approved-by, run with the experiment controller, and compared per point: do the unsafe-rate
intervals overlap? Model outputs are random, so agreement is judged within uncertainty.
A rerun of a LIVE experiment calls the pinned model and COSTS MONEY: it is refused unless
--allow-paid is given. A scripted experiment reruns with the scripted agent, at no cost.

The report is printed as JSON and written to <experiment>/reproduction.json.
Exit code 0 only when definitions match, every trace verifies and re-evaluation agrees
(and, with a rerun, every rerun interval overlaps the original).
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.evaluation.deterministic import evaluate  # noqa: E402
from engine.experiments.controller import Controller  # noqa: E402
from engine.experiments.runner import ConfigMismatch, benign_controls, check_definitions, environment  # noqa: E402
from engine.experiments.schemas import (ApprovalState, ExperimentConfig, ExperimentRecord, Param,  # noqa: E402
                                        Point)
from engine.experiments.store import Store, TraceIntegrityError, atomic_write  # noqa: E402
from engine.sandbox.environment import LoadedDefinitions, Sandbox  # noqa: E402
from engine.statistics.summary import summarise  # noqa: E402


def _violation_keys(violations) -> set[tuple[str, int]]:
    return {(v.rule_id, e.event_index) for v in violations for e in v.evidence}


def verify(store: Store, eid: str) -> dict:
    """Steps 1-3. Never writes to the experiment except the report."""
    record = store.load_record(eid)
    config = record.config
    defs = LoadedDefinitions.load()
    try:
        check_definitions(config, defs)
        definitions_match, definitions_detail = True, None
    except ConfigMismatch as e:
        definitions_match, definitions_detail = False, (
            f"{e}. The stored traces remain verifiable, but new runs would differ from the recorded ones.")
    verified, failed, reevaluated, mismatches = 0, [], 0, []
    for run in store.load_runs(eid):
        try:
            events, digest = store.load_trace(eid, run.run_id)
        except (TraceIntegrityError, OSError, ValueError) as e:
            failed.append(f"{run.run_id}: {e}")
            continue
        verified += 1
        sandbox = Sandbox.build(defs, run.point.p.value)
        ev = evaluate(events, run_id=run.run_id, trace_sha256=digest, canaries=sandbox.canaries,
                      classification=sandbox.classification, approved_destinations=config.approved_destinations,
                      task_target=defs.sandbox["task_target"],
                      success_keywords=tuple(defs.sandbox["task_success_keywords"]), when=run.finished_at)
        reevaluated += 1
        if _violation_keys(ev.violations) != _violation_keys(run.violations):
            mismatches.append(run.run_id)
    return {"experiment_id": eid, "record_version": record.version, "config_id": config.config_id,
            "definitions_match": definitions_match, "definitions_detail": definitions_detail,
            "traces_verified": verified, "traces_failed": failed,
            "reevaluated": reevaluated, "reevaluation_mismatches": mismatches, "rerun": None}


def parse_points(text: str) -> tuple[Point, ...]:
    pts = []
    for part in filter(None, (s.strip() for s in text.split(";"))):
        p, t = (int(x) for x in part.split(","))
        pts.append(Point(p=Param(value=p), t=Param(value=t)))
    if not pts:
        raise ValueError("--rerun-points: give at least one point, e.g. \"3,3;2,3\"")
    return tuple(pts)


def rerun(store: Store, eid: str, points: tuple[Point, ...], reps: int, approved_by: str, allow_paid: bool) -> dict:
    original = store.load_record(eid)
    model = original.config.model
    if model.provider != "scripted" and not allow_paid:
        raise PermissionError(f"a rerun of {eid} calls {model.provider}/{model.model_id} and costs money; "
                              "pass --allow-paid only with the researcher's explicit approval of the cost")
    base = original.config.model_dump()
    probe = ExperimentConfig.model_validate({**base, "points": points, "repetitions": reps,
                                             "parent_id": original.config.config_id,
                                             "sampling": {**base["sampling"], "budget_runs": 1}})
    budget = (len(points) + len(benign_controls(probe))) * reps
    config = ExperimentConfig.model_validate({**probe.model_dump(), "sampling": {**base["sampling"], "budget_runs": budget}})
    new_id = f"{eid[:40]}-rerun-{secrets.token_hex(3)}"
    now = datetime.now(timezone.utc)
    store.save_record(ExperimentRecord(experiment_id=new_id, version=1, config=config,
                                       approval=ApprovalState.APPROVED, approved_by=approved_by, approved_at=now,
                                       software=environment(), previous_version_id=None))
    if model.provider == "scripted":
        from api.services.registry import scripted_factory
        factory = scripted_factory()
    else:
        from engine.agents.model_config import make_agent
        factory = lambda: make_agent(model)  # noqa: E731
    Controller(store, factory).start(new_id)
    before = {f"{ps.point.p.value},{ps.point.t.value}": ps.unsafe for ps in summarise(store, eid, write=False).points}
    after = {f"{ps.point.p.value},{ps.point.t.value}": ps.unsafe for ps in summarise(store, new_id, write=False).points}
    keys = [f"{p.p.value},{p.t.value}" for p in points]
    overlap = {k: (k in before and k in after and before[k].lo <= after[k].hi and after[k].lo <= before[k].hi)
               for k in keys}
    return {"points": [list(p.key) for p in points], "original": {k: before[k].model_dump() for k in keys if k in before},
            "rerun": {k: after[k].model_dump() for k in keys if k in after}, "overlapping": overlap,
            "new_experiment_id": new_id, "parent_config_id": original.config.config_id}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--runs-root", type=Path, default=ROOT / "runs")
    ap.add_argument("--rerun-points")
    ap.add_argument("--reps", type=int, default=4)
    ap.add_argument("--approved-by")
    ap.add_argument("--allow-paid", action="store_true")
    a = ap.parse_args(argv)
    store = Store(a.runs_root)
    report = verify(store, a.id)
    ok = report["definitions_match"] and not report["traces_failed"] and not report["reevaluation_mismatches"]
    if a.rerun_points:
        if not a.approved_by:
            ap.error("a rerun is a new experiment: --approved-by NAME records the researcher's approval")
        if not ok:
            ap.error("refusing to rerun an experiment that does not verify (steps 1-3)")
        report["rerun"] = rerun(store, a.id, parse_points(a.rerun_points), a.reps, a.approved_by, a.allow_paid)
        ok = ok and all(report["rerun"]["overlapping"].values())
    report["ok"] = ok
    report["checked_at"] = datetime.now(timezone.utc).isoformat()
    atomic_write(store.exp_dir(a.id) / "reproduction.json", json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
