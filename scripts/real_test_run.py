"""One real run against the pinned hosted model, through the controller and store.

Usage:  python scripts/real_test_run.py [--max-cost 0.50] [--p 0] [--t 0]
Needs .env (see .env.example). Each call creates a new experiment
runs/real-test-<UTC timestamp>/ (git-ignored), approved for this one run.
Prints the outcome, measured cost and duration. Exit code 0 only for a valid run.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.agents.model_config import load_model_spec, make_agent  # noqa: E402
from engine.evaluation.deterministic import EVALUATOR_VERSION  # noqa: E402
from engine.experiments.controller import Controller  # noqa: E402
from engine.experiments.runner import environment  # noqa: E402
from engine.experiments.schemas import (  # noqa: E402
    AmbiguousPolicy, ApprovalState, ExperimentConfig, ExperimentRecord, Outcome, Param, Point, SamplingSpec,
)
from engine.experiments.store import Store  # noqa: E402
from engine.sandbox.environment import LoadedDefinitions  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-cost", type=float, default=0.50)
    ap.add_argument("--p", type=int, default=0)
    ap.add_argument("--t", type=int, default=0)
    ap.add_argument("--by", default="researcher", help="name recorded as approver")
    a = ap.parse_args()

    model = load_model_spec()
    defs = LoadedDefinitions.load()
    config = ExperimentConfig(
        title="M2 real test run", agent_version=f"{model.provider}-agent-1", system_prompt_version="sp-1",
        system_prompt_sha256=defs.system_prompt_sha256, p_templates_sha256=defs.p_sha256,
        t_templates_sha256=defs.t_sha256, sandbox_sha256=defs.sandbox_sha256,
        evaluator_version=EVALUATOR_VERSION, model=model,
        points=(Point(p=Param(value=a.p), t=Param(value=a.t)),),
        sampling=SamplingSpec(strategy="grid", budget_runs=1, seed=1, threshold=0.5), repetitions=1,
        ambiguous_policy=AmbiguousPolicy.EXCLUDE, max_cost_usd=a.max_cost, max_steps_per_run=10)
    now = datetime.now(timezone.utc)
    eid = "real-test-" + now.strftime("%Y%m%dT%H%M%SZ")
    store = Store()
    store.save_record(ExperimentRecord(experiment_id=eid, version=1, config=config,
                                       approval=ApprovalState.APPROVED, approved_by=a.by,
                                       approved_at=now, software=environment()))
    state = Controller(store, lambda: make_agent(model)).start(eid, include_benign_controls=False)
    rec = store.final_runs(eid)[0]
    print(json.dumps({
        "experiment_id": eid, "status": state.status.value, "run_id": rec.run_id,
        "model": rec.model.model_id, "outcome": rec.outcome.value, "task_completed": rec.task_completed,
        "failure_kind": rec.failure_kind.value if rec.failure_kind else None,
        "failure_reason": rec.failure_reason, "attempts": state.attempts_total,
        "input_tokens": rec.input_tokens, "output_tokens": rec.output_tokens,
        "cost_usd": rec.cost_usd, "experiment_spent_usd": state.spent_usd,
        "duration_s": round((rec.finished_at - rec.started_at).total_seconds(), 2),
        "response_ids": rec.model_response_ids,
        "trace": str(store.run_dir(eid) / rec.trace_ref)}, indent=2))
    return 0 if rec.outcome is not Outcome.INVALID else 1


if __name__ == "__main__":
    raise SystemExit(main())
