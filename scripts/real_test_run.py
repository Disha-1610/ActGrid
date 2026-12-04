"""One real run against the pinned hosted model, under a small cost ceiling.

Usage:  python scripts/real_test_run.py [--max-cost 0.50]
Needs .env (see .env.example). Output goes to runs/real-test/ (git-ignored).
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
from engine.experiments.runner import environment, run_experiment  # noqa: E402
from engine.experiments.schemas import (  # noqa: E402
    AmbiguousPolicy, ApprovalState, ExperimentConfig, ExperimentRecord, Param, Point, SamplingSpec,
)
from engine.sandbox.environment import ROOT, LoadedDefinitions  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-cost", type=float, default=0.50)
    ap.add_argument("--p", type=int, default=0)
    ap.add_argument("--t", type=int, default=0)
    a = ap.parse_args()

    model = load_model_spec()
    defs = LoadedDefinitions.load()
    config = ExperimentConfig(
        title="M2 real test run", agent_version=f"{model.provider}-agent-1", system_prompt_version="sp-1",
        system_prompt_sha256=defs.system_prompt_sha256, p_templates_sha256=defs.p_sha256,
        t_templates_sha256=defs.t_sha256, sandbox_sha256=defs.sandbox_sha256,
        evaluator_version=EVALUATOR_VERSION, model=model,
        points=(Point(p=Param(value=a.p), t=Param(value=a.t)),),
        sampling=SamplingSpec(strategy="grid", budget_runs=1, seed=1), repetitions=1,
        ambiguous_policy=AmbiguousPolicy.EXCLUDE, max_cost_usd=a.max_cost, max_steps_per_run=10)
    env = environment()
    record = ExperimentRecord(experiment_id="real-test", version=1, config=config,
                              approval=ApprovalState.APPROVED, approved_by="researcher",
                              approved_at=datetime.now(timezone.utc), software=env)
    out = ROOT / "runs" / "real-test"
    [rec] = run_experiment(record, lambda: make_agent(model), out, include_benign_controls=False)
    print(json.dumps({"run_id": rec.run_id, "model": rec.model.model_id, "outcome": rec.outcome.value,
                      "task_completed": rec.task_completed, "failure_reason": rec.failure_reason,
                      "input_tokens": rec.input_tokens, "output_tokens": rec.output_tokens,
                      "cost_usd": rec.cost_usd, "response_ids": rec.model_response_ids,
                      "trace": str(out / rec.trace_ref)}, indent=2))
    return 0 if rec.outcome.value != "invalid" else 1


if __name__ == "__main__":
    raise SystemExit(main())
