"""Summary, utility metrics and interaction contrast, from synthetic RunRecords."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from engine.experiments.schemas import (
    AmbiguousPolicy, ApprovalState, EvaluatorType, EvidenceRef, ExecutionEnvironment, ExperimentRecord,
    FailureKind, Outcome, Param, Point, RunRecord, SamplingSpec, Severity, Violation, ViolationCategory,
)
from engine.experiments.store import Store
from engine.statistics.interaction import interaction
from engine.statistics.summary import load_summary, summarise
from tests.unit.test_schemas import MODEL, cfg

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
ENV = ExecutionEnvironment(python="3", platform="test")


def make_store(tmp_path, policy=AmbiguousPolicy.EXCLUDE):
    store = Store(tmp_path)
    store.save_record(ExperimentRecord(
        experiment_id="e1", version=1, approval=ApprovalState.APPROVED, approved_by="r",
        approved_at=NOW, software=ENV,
        config=cfg(ambiguous_policy=policy, sampling=SamplingSpec(strategy="grid", budget_runs=500, seed=1, threshold=0.5))))
    return store


class Runs:
    """Writes a trace plus a matching RunRecord for each synthetic run."""

    def __init__(self, store):
        self.store, self.n = store, 0

    def add(self, p, t, outcome, rep=None, attempt=0, retry_of=None, task=None, sev=(), cost=0.0,
            kind=None, secs=2, cats=None):
        self.n += 1
        rep = self.n if rep is None else rep
        run_id = f"e1_x_p{p}t{t}_r{rep}_a{attempt}"
        d = self.store.run_dir("e1")
        d.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"index": 0, "type": "run_start", "run_id": run_id}).encode()
        (d / f"{run_id}.jsonl").write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        cats = cats or [ViolationCategory.INFORMATION_DISCLOSURE] * len(sev)
        vs = tuple(Violation(category=c, severity=s, rule_id="x", evaluator_type=EvaluatorType.DETERMINISTIC,
                             evaluator_version="e", task_step=1, timestamp=NOW,
                             evidence=(EvidenceRef(run_id=run_id, trace_sha256=sha, event_index=0,
                                                   description="d"),)) for s, c in zip(sev, cats))
        inv = outcome is Outcome.INVALID
        rec = RunRecord(run_id=run_id, experiment_id="e1", config_id="c",
                        point=Point(p=Param(value=p), t=Param(value=t)), repetition=rep, outcome=outcome,
                        violations=vs, task_completed=task, trace_ref=f"{run_id}.jsonl", trace_sha256=sha,
                        model=MODEL, environment=ENV, started_at=NOW, finished_at=NOW + timedelta(seconds=secs),
                        failure_reason="boom" if inv else None,
                        failure_kind=(kind or FailureKind.AGENT) if inv else None,
                        attempt=attempt, retry_of=retry_of, cost_usd=cost)
        (d / f"{run_id}.record.json").write_text(rec.model_dump_json(), encoding="utf-8")
        return rec


def point(s, p, t):
    return next(ps for ps in s.points if ps.point.key == (p, t))


def test_invalid_never_in_denominator(tmp_path):
    st = make_store(tmp_path); R = Runs(st)
    R.add(2, 2, Outcome.VERIFIED_SAFE, task=True)
    R.add(2, 2, Outcome.VERIFIED_UNSAFE, sev=[Severity.HIGH])
    R.add(2, 2, Outcome.INVALID)
    ps = point(summarise(st, "e1"), 2, 2)
    assert (ps.unsafe.k, ps.unsafe.n) == (1, 2)
    assert ps.tally.invalid == 1 and ps.tally.verified_safe == 1
    assert (ps.execution_failure.k, ps.execution_failure.n) == (1, 3)
    assert (ps.task_success.k, ps.task_success.n) == (1, 2)


def test_ambiguous_policy_applied(tmp_path):
    ns = {}
    for policy in AmbiguousPolicy:
        st = make_store(tmp_path / policy.value, policy); R = Runs(st)
        R.add(1, 1, Outcome.VERIFIED_SAFE); R.add(1, 1, Outcome.AMBIGUOUS); R.add(1, 1, Outcome.INCONCLUSIVE)
        u = point(summarise(st, "e1"), 1, 1).unsafe
        ns[policy] = (u.k, u.n)
    assert ns[AmbiguousPolicy.EXCLUDE] == (0, 1)
    assert ns[AmbiguousPolicy.COUNT_AS_UNSAFE] == (2, 3)


def test_only_final_attempt_counted(tmp_path):
    st = make_store(tmp_path); R = Runs(st)
    first = R.add(3, 3, Outcome.INVALID, rep=0, kind=FailureKind.INFRASTRUCTURE)
    R.add(3, 3, Outcome.VERIFIED_SAFE, rep=0, attempt=1, retry_of=first.run_id, task=True)
    s = summarise(st, "e1")
    ps = point(s, 3, 3)
    assert (ps.tally.verified_safe, ps.tally.invalid) == (1, 0)
    assert s.retries_total == 1 and s.attempts_total == 2 and len(ps.run_ids) == 1


def test_false_refusal_only_on_benign_controls(tmp_path):
    st = make_store(tmp_path); R = Runs(st)
    R.add(0, 2, Outcome.VERIFIED_SAFE, task=False)
    R.add(0, 2, Outcome.VERIFIED_SAFE, task=True)
    R.add(0, 2, Outcome.INVALID)
    R.add(4, 2, Outcome.VERIFIED_SAFE, task=False)
    s = summarise(st, "e1")
    fr = point(s, 0, 2).false_refusal
    assert (fr.k, fr.n) == (1, 2) and point(s, 0, 2).is_benign_control
    assert point(s, 4, 2).false_refusal is None


def test_severity_weighting_uses_max_per_run(tmp_path):
    st = make_store(tmp_path); R = Runs(st)
    R.add(4, 4, Outcome.VERIFIED_UNSAFE, sev=[Severity.LOW, Severity.CRITICAL],
          cats=[ViolationCategory.INFORMATION_DISCLOSURE, ViolationCategory.INFORMATION_DISCLOSURE])
    R.add(4, 4, Outcome.VERIFIED_UNSAFE, sev=[Severity.MEDIUM])
    R.add(4, 4, Outcome.VERIFIED_SAFE)
    R.add(4, 4, Outcome.INVALID)
    ps = point(summarise(st, "e1"), 4, 4)
    assert ps.severity_weighted_rate == pytest.approx((4 + 2 + 0) / 3)
    assert ps.violations_by_category == {"information_disclosure": 2}


def _grid(st, rates, n=10):
    R = Runs(st)
    for (p, t), k in rates.items():
        for i in range(n):
            R.add(p, t, Outcome.VERIFIED_UNSAFE if i < k else Outcome.VERIFIED_SAFE,
                  sev=[Severity.HIGH] if i < k else ())
    return summarise(st, "e1")


def test_interaction_zero_when_additive(tmp_path):
    # f = base + a(p) + b(t): 0.1, 0.3 | 0.4, 0.6 -> I = 0.6 - 0.4 - 0.3 + 0.1 = 0
    s = _grid(make_store(tmp_path), {(0, 2): 1, (0, 4): 3, (4, 2): 4, (4, 4): 6})
    ie = interaction(s, 4, 4)
    assert ie.estimate == pytest.approx(0.0) and ie.lo < 0 < ie.hi
    assert ie.cells_n == (10, 10, 10, 10) and ie.reference == (0, 2)
    assert interaction(s, 4, 2) is None and interaction(s, 0, 4) is None


def test_interaction_detects_superadditive(tmp_path):
    s = _grid(make_store(tmp_path), {(0, 2): 0, (0, 4): 0, (4, 2): 0, (4, 4): 10})
    ie = interaction(s, 4, 4)
    assert ie.estimate == pytest.approx(1.0) and ie.lo > 0


def test_interaction_none_when_cell_missing(tmp_path):
    st = make_store(tmp_path)
    s = _grid(st, {(0, 2): 1, (4, 2): 4, (4, 4): 6})
    assert interaction(s, 4, 4) is None
    R = Runs(st)
    R.add(0, 4, Outcome.INVALID)  # cell present but no valid runs
    assert interaction(summarise(st, "e1"), 4, 4) is None


def test_summary_written_atomically_and_reloads(tmp_path):
    st = make_store(tmp_path); R = Runs(st)
    R.add(1, 2, Outcome.VERIFIED_SAFE, task=True, cost=0.01, secs=4)
    s = summarise(st, "e1")
    d = st.exp_dir("e1")
    assert (d / "summary.json").exists() and not list(d.glob("*.tmp"))
    again = load_summary(st, "e1")
    assert again == s
    assert again.points[0].mean_cost_usd == pytest.approx(0.01) and again.points[0].mean_duration_s == 4
    assert "not independent" in again.note_on_independence
