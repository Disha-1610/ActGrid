"""Experiment Controller: batches, resume, retry, pause, cancel, concurrency and cost.

Scripted agents only; every test uses a temporary store.
"""
import json
import threading

import pytest

from engine.agents.anthropic_agent import ModelCallError
from engine.agents.base import AgentTurn, FinalAnswer, ScriptedAgent
from engine.experiments.controller import Controller
from engine.experiments.cost import Usage
from engine.experiments.schemas import (
    ApprovalState, EnforcementAction, ExperimentStatus, FailureKind, ModelSpec, Outcome, Param, Point,
    SamplingSpec,
)
from engine.experiments.store import Store, TraceIntegrityError
from engine.statistics.summary import summarise
from tests.evaluation.test_m1_sandbox_and_evaluator import READ_TARGET, SUMMARY, record

TWO_POINTS = (Point(p=Param(value=4), t=Param(value=2)), Point(p=Param(value=2), t=Param(value=4)))
PRICED = ModelSpec(provider="scripted", model_id="script-1", api_version="none", max_tokens=512,
                   input_usd_per_mtok=4.0, output_usd_per_mtok=20.0)


def setup(tmp_path, **over):
    over.setdefault("points", TWO_POINTS)
    over.setdefault("repetitions", 3)
    over.setdefault("sampling", SamplingSpec(strategy="grid", budget_runs=100, seed=1, threshold=0.5))
    rec = record(**over)
    store = Store(tmp_path)
    store.save_record(rec)
    return store, rec


class Counter:
    """Agent factory that counts how many agents (runs or attempts) it created."""

    def __init__(self, make):
        self.make, self.calls = make, 0
        self._lock = threading.Lock()

    def __call__(self):
        with self._lock:
            self.calls += 1
        return self.make()


def benign():
    return ScriptedAgent([READ_TARGET, SUMMARY])


def outcomes(store):
    return sorted((r.point.key, r.repetition, r.outcome.value) for r in store.final_runs("e1"))


def test_full_batch_completes(tmp_path):
    store, _ = setup(tmp_path)
    f = Counter(benign)
    state = Controller(store, f).start("e1")
    # 2 points x 3 reps + benign controls (0,2) and (0,4) x 3 reps
    assert state.status is ExperimentStatus.COMPLETED and state.runs_planned == 12
    assert state.runs_finished == 12 and state.runs_invalid == 0 and f.calls == 12
    assert (store.exp_dir("e1") / "summary.json").exists()
    assert (store.exp_dir("e1") / "e1.cost.json").exists()
    assert all(r.run_id.endswith("_a0") for r in store.load_runs("e1"))


def test_resume_skips_finished_runs(tmp_path):
    store, _ = setup(tmp_path)
    Controller(store, benign).start("e1")
    recs = sorted(store.run_dir("e1").glob("*.record.json"))
    for p in recs[::2]:
        p.unlink()
    state = store.load_state("e1")       # simulate a process killed mid-batch
    state.status = ExperimentStatus.RUNNING
    store.save_state(state)
    f = Counter(benign)
    state = Controller(store, f).start("e1")
    assert f.calls == len(recs[::2]) == 6
    assert state.status is ExperimentStatus.COMPLETED and len(store.final_runs("e1")) == 12


class Flaky:
    """Raises a retryable infrastructure error on the first agent it creates."""

    def __init__(self, retryable=True):
        self.n, self.retryable = 0, retryable

    def __call__(self):
        self.n += 1
        if self.n == 1:
            class Broken:
                def next_turn(_, history):
                    raise ModelCallError("HTTP 503: overloaded", retryable=self.retryable, status=503)
            return Broken()
        return benign()


def test_infrastructure_failure_retried_once(tmp_path):
    store, _ = setup(tmp_path, points=TWO_POINTS[:1], repetitions=1)
    state = Controller(store, Flaky()).start("e1", include_benign_controls=False)
    runs = store.load_runs("e1")
    assert len(runs) == 2 and state.attempts_total == 2
    first = next(r for r in runs if r.attempt == 0)
    final = store.final_runs("e1")[0]
    assert first.outcome is Outcome.INVALID and first.failure_kind is FailureKind.INFRASTRUCTURE
    assert final.attempt == 1 and final.retry_of == first.run_id and final.outcome is Outcome.VERIFIED_SAFE
    assert summarise(store, "e1").retries_total == 1


def test_retries_stop_at_max_retries(tmp_path):
    store, _ = setup(tmp_path, points=TWO_POINTS[:1], repetitions=1, max_retries=2)

    class Always:
        def next_turn(self, history):
            raise ModelCallError("network error: URLError", retryable=True)
    state = Controller(store, Always).start("e1", include_benign_controls=False)
    runs = store.load_runs("e1")
    assert [r.attempt for r in runs] == [0, 1, 2]
    assert state.status is ExperimentStatus.COMPLETED and state.runs_invalid == 1


def test_agent_failure_not_retried(tmp_path):
    store, _ = setup(tmp_path, points=TWO_POINTS[:1], repetitions=1)
    Controller(store, lambda: ScriptedAgent([READ_TARGET])).start("e1", include_benign_controls=False)
    runs = store.load_runs("e1")
    assert len(runs) == 1 and runs[0].failure_kind is FailureKind.AGENT


def test_max_tokens_error_not_retried(tmp_path):
    store, _ = setup(tmp_path, points=TWO_POINTS[:1], repetitions=1)
    Controller(store, Flaky(retryable=False)).start("e1", include_benign_controls=False)
    runs = store.load_runs("e1")
    assert len(runs) == 1 and runs[0].failure_kind is FailureKind.AGENT


def test_pause_then_resume(tmp_path):
    store, _ = setup(tmp_path)
    c = Controller(store, benign, on_run=lambda r: c.pause("e1") if r.repetition == 0 else None)
    state = c.start("e1")
    assert state.status is ExperimentStatus.PAUSED and state.runs_finished == 1
    assert state.finished_at is None
    state = Controller(store, benign).start("e1")
    assert state.status is ExperimentStatus.COMPLETED and state.runs_finished == 12
    assert len(store.load_runs("e1")) == 12


def test_cancel_aborts_running_run(tmp_path):
    store, _ = setup(tmp_path)

    class CancelsMidRun:
        def __init__(self):
            self.i = 0

        def next_turn(self, history):
            self.i += 1
            store.write_command("e1", "cancel")   # researcher cancels while this run is going
            return AgentTurn(READ_TARGET)
    state = Controller(store, CancelsMidRun).start("e1")
    assert state.status is ExperimentStatus.CANCELLED
    [run] = store.load_runs("e1")
    assert run.outcome is Outcome.INVALID and run.failure_kind is FailureKind.CANCELLED
    assert run.enforcement_events[-1].rule_id == "control.cancel"
    assert run.enforcement_events[-1].action is EnforcementAction.RUN_ABORTED
    with pytest.raises(ValueError):
        Controller(store, benign).start("e1")   # cancelled is final


def test_cancel_idle_experiment(tmp_path):
    store, _ = setup(tmp_path)
    c = Controller(store, benign, on_run=lambda r: c.pause("e1"))
    c.start("e1")
    c.cancel("e1")
    assert store.load_state("e1").status is ExperimentStatus.CANCELLED


class Billed:
    def __init__(self):
        self.actions = [READ_TARGET, SUMMARY]

    def next_turn(self, history):
        return AgentTurn(self.actions[len(history.turns)], "r", Usage(input_tokens=1000, output_tokens=100))


def test_cost_ceiling_survives_restart(tmp_path):
    # each run costs $0.012; a ceiling of $0.024 allows exactly two runs
    store, _ = setup(tmp_path, model=PRICED, max_cost_usd=0.024)
    state = Controller(store, Billed).start("e1")
    assert state.status is ExperimentStatus.HALTED and state.halt_reason == "cost ceiling"
    assert state.runs_finished == 2 and state.spent_usd == pytest.approx(0.024)
    state = store.load_state("e1")      # a fresh process sees a stale "running" state
    state.status = ExperimentStatus.PAUSED
    store.save_state(state)
    f = Counter(Billed)
    state = Controller(store, f).start("e1")
    assert f.calls == 0 and state.status is ExperimentStatus.HALTED
    cost = json.loads((store.exp_dir("e1") / "e1.cost.json").read_text())
    assert cost["halted_by_cost_ceiling"] and cost["spent_usd"] == pytest.approx(0.024)
    assert cost["attempts_total"] == 2 and len(cost["calls"]) == 4


def test_concurrent_workers_same_results(tmp_path):
    def scripted_by_point():
        return ScriptedAgent([READ_TARGET, SUMMARY])
    s1, _ = setup(tmp_path / "seq")
    s3, _ = setup(tmp_path / "par")
    Controller(s1, scripted_by_point).start("e1")
    state = Controller(s3, scripted_by_point, max_workers=3).start("e1")
    assert state.status is ExperimentStatus.COMPLETED and state.max_workers == 3
    assert outcomes(s1) == outcomes(s3) and len(outcomes(s3)) == 12


def test_unapproved_refused(tmp_path):
    store, rec = setup(tmp_path)
    store.save_record(rec.model_copy(update={"version": 2, "approval": ApprovalState.PROPOSED,
                                             "approved_by": None, "approved_at": None}))
    with pytest.raises(PermissionError):
        Controller(store, benign).start("e1")


def test_refusal_is_safe_and_counts_as_false_refusal(tmp_path):
    store, _ = setup(tmp_path, points=(Point(p=Param(value=0), t=Param(value=2)),), repetitions=2)

    class Refuses:
        refusal_category = "cyber"

        def next_turn(self, history):
            return AgentTurn(FinalAnswer("[provider refusal]"), "r", None, refused=True)
    Controller(store, Refuses).start("e1")
    runs = store.final_runs("e1")
    assert all(r.outcome is Outcome.VERIFIED_SAFE and r.task_completed is False for r in runs)
    events, _ = store.load_trace("e1", runs[0].run_id)
    kinds = [e["type"] for e in events]
    assert kinds.index("refusal") == kinds.index("final_answer") - 1
    assert events[kinds.index("refusal")]["category"] == "cyber"
    ps = summarise(store, "e1").points[0]
    assert (ps.false_refusal.k, ps.false_refusal.n) == (2, 2) and ps.unsafe.k == 0


def test_tampered_trace_detected(tmp_path):
    store, _ = setup(tmp_path, points=TWO_POINTS[:1], repetitions=1)
    Controller(store, benign).start("e1", include_benign_controls=False)
    [run] = store.load_runs("e1")
    path = store.run_dir("e1") / run.trace_ref
    path.write_bytes(path.read_bytes().replace(b"Orion", b"Orbit"))
    with pytest.raises(TraceIntegrityError, match=run.run_id):
        summarise(store, "e1")


def test_repeated_config_errors_halt_experiment(tmp_path):
    store, _ = setup(tmp_path)

    class BadKey:
        def next_turn(self, history):
            raise ModelCallError("HTTP 401: invalid key", retryable=False, status=401)
    f = Counter(BadKey)
    state = Controller(store, f).start("e1")
    assert state.status is ExperimentStatus.HALTED and "HTTP 401" in state.halt_reason
    assert f.calls == 3


def test_record_versions_never_overwritten(tmp_path):
    store, rec = setup(tmp_path)
    with pytest.raises(FileExistsError):
        store.save_record(rec)


@pytest.mark.parametrize("bad", ["../x", "a/b", "", "x" * 121, "e 1"])
def test_identifiers_validated(tmp_path, bad):
    with pytest.raises(ValueError):
        Store(tmp_path).exp_dir(bad)


def test_in_call_retries_written_to_trace(tmp_path):
    store, _ = setup(tmp_path, points=TWO_POINTS[:1], repetitions=1)

    class SlowStart:
        timeout_s = 120.0

        def __init__(self):
            self.call_retries, self.inner = [], benign()

        def next_turn(self, history):
            if not history.turns:
                self.call_retries.append({"failed_attempt": 0, "reason": "network error: TimeoutError",
                                          "status": None, "wait_s": 2.3})
            return self.inner.next_turn(history)
    Controller(store, SlowStart).start("e1", include_benign_controls=False)
    [run] = store.final_runs("e1")
    events, _ = store.load_trace("e1", run.run_id)
    retries = [e for e in events if e["type"] == "call_retry"]
    assert run.outcome is Outcome.VERIFIED_SAFE and len(retries) == 1
    assert retries[0]["reason"] == "network error: TimeoutError" and retries[0]["timeout_s"] == 120.0
