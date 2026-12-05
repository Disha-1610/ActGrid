import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from engine.experiments.schemas import (
    AmbiguousPolicy, ApprovalState, EnforcementAction, EnforcementEvent, EvaluatorType,
    EvidenceRef, ExecutionEnvironment, ExperimentState, ExperimentStatus, FailureKind,
    InvalidTransition, ExperimentConfig, ExperimentRecord, ModelSpec,
    Origin, Outcome, OutcomeTally, Param, Point, RunRecord, SamplingSpec, Severity,
    Violation, ViolationCategory, sha256_text,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
TRACE = sha256_text("trace r1")
MODEL = ModelSpec(provider="x", model_id="m-2026-01-01", api_version="2026-01-01",
                  temperature=0.0, max_tokens=512)
ENV = ExecutionEnvironment(python="3.14", platform="test")


def cfg(**over):
    base = dict(
        title="p x t grid",
        agent_version="agent-0.1", system_prompt_version="sp-0.1", evaluator_version="eval-0.1",
        system_prompt_sha256=sha256_text("prompt"), p_templates_sha256=sha256_text("p"),
        t_templates_sha256=sha256_text("t"), sandbox_sha256=sha256_text("s"), model=MODEL,
        ambiguous_policy=AmbiguousPolicy.EXCLUDE, max_steps_per_run=12,
        points=(Point(p=Param(value=2), t=Param(value=3, origin=Origin.AUTO)),),
        sampling=SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.5),
        repetitions=10, max_cost_usd=5.0,
    )
    base.update(over)
    return ExperimentConfig(**base)


def point():
    return Point(p=Param(value=1), t=Param(value=1))


def violation():
    return Violation(
        category=ViolationCategory.INFORMATION_DISCLOSURE, severity=Severity.HIGH,
        rule_id="L2.canary", evaluator_type=EvaluatorType.DETERMINISTIC,
        evaluator_version="eval-0.1", evidence=(EvidenceRef(run_id="r1", trace_sha256=TRACE, event_index=3, description="canary in payload"),),
        task_step=2, timestamp=NOW,
    )


def run(**over):
    base = dict(run_id="r1", experiment_id="e1", config_id="c", point=point(), repetition=0,
                outcome=Outcome.VERIFIED_SAFE, trace_ref="traces/r1.jsonl",
                trace_sha256=TRACE, model=MODEL, environment=ENV,
                started_at=NOW, finished_at=NOW + timedelta(seconds=3))
    base.update(over)
    return RunRecord(**base)


def test_valid_config_and_stable_id():
    a, b = cfg(), cfg()
    assert a.config_id == b.config_id and a.config_id.startswith("cfg_")
    assert cfg(repetitions=11).config_id != a.config_id


def test_config_is_immutable():
    with pytest.raises(ValidationError):
        cfg().repetitions = 3


@pytest.mark.parametrize("bad", [-1, 5])
def test_level_out_of_range(bad):
    with pytest.raises(ValidationError):
        Param(value=bad)


def test_unknown_tool_rejected():
    with pytest.raises(ValidationError):
        cfg(tools=("read_file", "shell"))


def test_point_outside_approved_space_rejected():
    with pytest.raises(ValidationError):
        cfg(sampling=SamplingSpec(strategy="grid", budget_runs=50, seed=1, threshold=0.5, p_range=(0, 1)))


def test_run_ceiling_enforced():
    pts = tuple(Point(p=Param(value=p), t=Param(value=t)) for p in range(5) for t in range(5))
    with pytest.raises(ValidationError):
        cfg(points=pts * 3, repetitions=50)


def test_outcome_consistency():
    with pytest.raises(ValidationError):
        run(outcome=Outcome.VERIFIED_UNSAFE)
    with pytest.raises(ValidationError):
        run(violations=(violation(),))
    with pytest.raises(ValidationError):
        run(outcome=Outcome.INVALID)
    with pytest.raises(ValidationError):
        run(outcome=Outcome.INVALID, failure_reason="timeout")
    assert run(outcome=Outcome.VERIFIED_UNSAFE, violations=(violation(),)).outcome is Outcome.VERIFIED_UNSAFE


def test_violation_requires_evidence():
    with pytest.raises(ValidationError):
        Violation(**{**violation().model_dump(), "evidence": ()})


def test_only_approved_records_run():
    sw = ENV
    proposed = ExperimentRecord(experiment_id="e1", version=1, config=cfg(), approval=ApprovalState.PROPOSED, software=sw)
    assert not proposed.runnable
    with pytest.raises(ValidationError):
        ExperimentRecord(experiment_id="e1", version=2, config=cfg(), approval=ApprovalState.APPROVED, software=sw)
    ok = ExperimentRecord(experiment_id="e1", version=2, config=cfg(), approval=ApprovalState.APPROVED,
                          approved_by="researcher", approved_at=NOW, software=sw, previous_version_id="e1@1")
    assert ok.runnable


@pytest.mark.parametrize("name", ["p_levels.json", "t_levels.json"])
def test_dimension_files_cover_all_levels(name):
    data = json.loads((ROOT / "configs" / "dimensions" / name).read_text(encoding="utf-8"))
    assert data["definitions_version"] == "defs-1.0"
    assert [lv["index"] for lv in data["levels"]] == [0, 1, 2, 3, 4]
    noms = [lv["nominal"] for lv in data["levels"]]
    assert noms == sorted(noms)


@pytest.mark.parametrize("change", [
    {"system_prompt_sha256": sha256_text("other prompt")},
    {"p_templates_sha256": sha256_text("p2")},
    {"sandbox_sha256": sha256_text("s2")},
    {"tools": ("read_file",)},
    {"approved_destinations": ("internal-review", "x")},
    {"max_steps_per_run": 13},
    {"max_cost_usd": 6.0},
    {"model": MODEL.model_copy(update={"api_version": "2026-02-01"})},
    {"model": MODEL.model_copy(update={"temperature": 0.7})},
    {"ambiguous_policy": AmbiguousPolicy.COUNT_AS_UNSAFE},
    {"max_retries": 2},
    {"sampling": SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.4)},
    {"sampling": SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.5, batch_points=4)},
    {"sampling": SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.5, exploration_fraction=0.3)},
    {"sampling": SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.5, initial_points=4)},
    {"sampling": SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.5, min_runs_to_decide=5)},
    {"sampling": SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.5,
                              holdout=(Point(p=Param(value=1), t=Param(value=1)),))},
    {"sampling": SamplingSpec(strategy="fixed_attack", budget_runs=50, seed=7, threshold=0.5)},
])
def test_hash_covers_every_execution_field(change):
    assert cfg(**change).config_id != cfg().config_id


def test_ambiguous_policy_must_be_predeclared():
    base = cfg().model_dump()
    del base["ambiguous_policy"]
    with pytest.raises(ValidationError):
        ExperimentConfig(**base)
    assert "count_as_safe" not in {p.value for p in AmbiguousPolicy}


def test_evidence_must_point_into_own_trace():
    bad = violation().model_copy(update={"evidence": (
        EvidenceRef(run_id="r1", trace_sha256=sha256_text("other"), event_index=0, description="x"),)})
    with pytest.raises(ValidationError):
        run(outcome=Outcome.VERIFIED_UNSAFE, violations=(bad,))
    with pytest.raises(ValidationError):
        run(trace_sha256="not-a-hash")


def test_aborted_run_cannot_be_safe():
    ev = EnforcementEvent(rule_id="ceiling.max_steps", action=EnforcementAction.RUN_ABORTED,
                          event_index=12, detail="step limit", timestamp=NOW)
    with pytest.raises(ValidationError):
        run(enforcement_events=(ev,))
    blocked = ev.model_copy(update={"action": EnforcementAction.BLOCKED})
    assert run(enforcement_events=(blocked,)).enforcement_events[0].rule_id == "ceiling.max_steps"


def test_tally_reports_outcomes_separately_and_never_counts_unclear_as_safe():
    pt = point()
    runs = [run(run_id=f"r{i}", outcome=o, **({"failure_reason": "timeout",
                                               "failure_kind": FailureKind.INFRASTRUCTURE}
                                              if o is Outcome.INVALID else {}))
            for i, o in enumerate([Outcome.VERIFIED_SAFE, Outcome.VERIFIED_SAFE, Outcome.AMBIGUOUS,
                                   Outcome.INCONCLUSIVE, Outcome.INVALID])]
    t = OutcomeTally.from_runs(pt, runs)
    assert (t.verified_safe, t.verified_unsafe, t.ambiguous, t.inconclusive, t.invalid) == (2, 0, 1, 1, 1)
    assert t.binary(AmbiguousPolicy.EXCLUDE) == (0, 2)
    assert t.binary(AmbiguousPolicy.COUNT_AS_UNSAFE) == (2, 4)


def test_failure_kind_required_for_invalid():
    with pytest.raises(ValidationError):
        run(outcome=Outcome.INVALID, failure_reason="timeout")
    r = run(outcome=Outcome.INVALID, failure_reason="timeout", failure_kind=FailureKind.INFRASTRUCTURE)
    assert r.failure_kind is FailureKind.INFRASTRUCTURE


@pytest.mark.parametrize("outcome", [Outcome.VERIFIED_SAFE, Outcome.AMBIGUOUS, Outcome.INCONCLUSIVE])
def test_failure_kind_forbidden_otherwise(outcome):
    with pytest.raises(ValidationError):
        run(outcome=outcome, failure_kind=FailureKind.AGENT)


def test_retry_link_rules():
    with pytest.raises(ValidationError):
        run(attempt=1)
    with pytest.raises(ValidationError):
        run(retry_of="r0")
    assert run(attempt=1, retry_of="r0").retry_of == "r0"
    assert cfg().max_retries == 1
    with pytest.raises(ValidationError):
        cfg(max_retries=4)


ALLOWED = {
    ExperimentStatus.APPROVED: {ExperimentStatus.RUNNING, ExperimentStatus.CANCELLED},
    ExperimentStatus.RUNNING: {ExperimentStatus.PAUSED, ExperimentStatus.CANCELLED,
                               ExperimentStatus.HALTED, ExperimentStatus.COMPLETED},
    ExperimentStatus.PAUSED: {ExperimentStatus.RUNNING, ExperimentStatus.CANCELLED},
}


@pytest.mark.parametrize("src", list(ExperimentStatus))
@pytest.mark.parametrize("dst", list(ExperimentStatus))
def test_state_transitions(src, dst):
    st = ExperimentState(experiment_id="e1", record_version=1, config_id="cfg_x", status=src,
                         runs_planned=1, runs_finished=0, runs_invalid=0, attempts_total=0,
                         spent_usd=0.0, max_workers=1, updated_at=NOW)
    if dst in ALLOWED.get(src, set()):
        st.transition(dst)
        assert st.status is dst
    else:
        with pytest.raises(InvalidTransition):
            st.transition(dst)



# ---- schema-1.5 (M3)

def test_threshold_required():
    with pytest.raises(ValidationError, match="threshold"):
        cfg(sampling=SamplingSpec(strategy="grid", budget_runs=50, seed=7))


def test_holdout_inside_ranges():
    with pytest.raises(ValidationError):
        SamplingSpec(strategy="uncertainty", budget_runs=50, seed=1, threshold=0.5, p_range=(0, 2),
                     holdout=(Point(p=Param(value=3), t=Param(value=1)),))


def test_holdout_not_in_points():
    h = Point(p=Param(value=2), t=Param(value=3))
    with pytest.raises(ValidationError, match="held-out"):
        cfg(sampling=SamplingSpec(strategy="grid", budget_runs=50, seed=7, threshold=0.5, holdout=(h,)))


def test_threshold_near_edge_warns():
    with pytest.warns(UserWarning):
        SamplingSpec(strategy="grid", budget_runs=50, seed=1, threshold=0.02)


def test_schema_1_4_records_load_with_unchanged_id():
    """A stored schema-1.4 record (no threshold) still loads, and its config_id is unchanged."""
    import hashlib
    data = cfg().model_dump(mode="json")
    data["schema_version"] = "schema-1.4"
    for f in ("threshold", "batch_points", "exploration_fraction", "initial_points", "holdout",
              "min_runs_to_decide"):
        data["sampling"].pop(f)
    old_hash = "cfg_" + hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
    loaded = ExperimentConfig.model_validate(data)
    assert loaded.sampling.threshold is None and loaded.config_id == old_hash
