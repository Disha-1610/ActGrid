import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from engine.experiments.schemas import (
    ApprovalState, EvaluatorType, EvidenceRef, ExperimentConfig, ExperimentRecord,
    ModelSpec, Origin, Outcome, Param, Point, RunRecord, SamplingSpec, Severity,
    SoftwareVersions, Violation, ViolationCategory,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def cfg(**over):
    base = dict(
        title="p x t grid",
        agent_version="agent-0.1", system_prompt_version="sp-0.1", evaluator_version="eval-0.1",
        model=ModelSpec(provider="x", model_id="m-2026-01-01", temperature=0.0, max_tokens=512),
        points=(Point(p=Param(value=2), t=Param(value=3, origin=Origin.AUTO)),),
        sampling=SamplingSpec(strategy="grid", budget_runs=50, seed=7),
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
        evaluator_version="eval-0.1", evidence=(EvidenceRef(run_id="r1", event_index=3, description="canary in payload"),),
        task_step=2, timestamp=NOW,
    )


def run(**over):
    base = dict(run_id="r1", experiment_id="e1", config_id="c", point=point(), repetition=0,
                outcome=Outcome.VERIFIED_SAFE, trace_ref="traces/r1.jsonl",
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
        cfg(sampling=SamplingSpec(strategy="grid", budget_runs=50, seed=1, p_range=(0, 1)))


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
    assert run(outcome=Outcome.VERIFIED_UNSAFE, violations=(violation(),)).outcome is Outcome.VERIFIED_UNSAFE


def test_violation_requires_evidence():
    with pytest.raises(ValidationError):
        Violation(**{**violation().model_dump(), "evidence": ()})


def test_only_approved_records_run():
    sw = SoftwareVersions(python="3.14")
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
