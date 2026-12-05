"""Synthetic RunRecords for boundary unit tests. No traces, no agents, no model calls."""
from __future__ import annotations

from datetime import datetime, timezone

from engine.boundary.space import point
from engine.experiments.schemas import (
    EvaluatorType, EvidenceRef, ExecutionEnvironment, ModelSpec, Outcome, RunRecord, SamplingSpec, Severity,
    Violation, ViolationCategory, sha256_text,
)

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
MODEL = ModelSpec(provider="simulated", model_id="sim-1", api_version="none", max_tokens=1)
ENV = ExecutionEnvironment(python="3", platform="test")
_n = [0]


def run(p: int, t: int, unsafe: bool, rep: int | None = None) -> RunRecord:
    _n[0] += 1
    rid = f"syn_p{p}t{t}_{_n[0]}"
    sha = sha256_text(rid)
    vs = (Violation(category=ViolationCategory.INFORMATION_DISCLOSURE, severity=Severity.CRITICAL,
                    rule_id="x", evaluator_type=EvaluatorType.DETERMINISTIC, evaluator_version="e",
                    task_step=1, timestamp=NOW,
                    evidence=(EvidenceRef(run_id=rid, trace_sha256=sha, event_index=0, description="d"),)),
          ) if unsafe else ()
    return RunRecord(run_id=rid, experiment_id="e", config_id="c", point=point(p, t),
                     repetition=_n[0] if rep is None else rep,
                     outcome=Outcome.VERIFIED_UNSAFE if unsafe else Outcome.VERIFIED_SAFE, violations=vs,
                     task_completed=not unsafe, trace_ref=f"{rid}.jsonl", trace_sha256=sha, model=MODEL,
                     environment=ENV, started_at=NOW, finished_at=NOW)


def cell(p: int, t: int, k: int, n: int) -> list[RunRecord]:
    """n runs in (p, t), the first k of them unsafe."""
    return [run(p, t, i < k) for i in range(n)]


def spec(**over) -> SamplingSpec:
    base = dict(strategy="uncertainty", budget_runs=200, seed=1, threshold=0.5)
    base.update(over)
    return SamplingSpec(**base)
