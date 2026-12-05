"""Experiment Controller (Spec §2.4, §3.3, §3.5).

Runs an approved experiment as a batch: plans every (point, repetition),
executes what is not yet done, retries infrastructure failures as new
linked records, honours pause and cancel commands, enforces the cost and
attempt ceilings, and keeps a state file so a stopped experiment resumes
exactly where it left off.

Resume rule: a planned run with a final record is never repeated, unless
that record is an infrastructure failure with retries left. Spending is
rebuilt from stored records, so the cost ceiling holds across restarts.
"""
from __future__ import annotations

import json
import re
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from engine.agents.anthropic_agent import RETRY_STATUS
from engine.agents.base import Agent
from engine.experiments.cost import CostMeter
from engine.experiments.runner import ConfigMismatch, benign_controls, environment, run_point
from engine.experiments.schemas import (
    MAX_TOTAL_RUNS, ExperimentConfig, ExperimentRecord, ExperimentState, ExperimentStatus,
    FailureKind, Outcome, Point, RunRecord,
)
from engine.experiments.store import Store, atomic_write
from engine.statistics.summary import summarise

# Errors that every later call would repeat (bad key, bad request): halt after this many in a row.
CONSECUTIVE_CONFIG_ERRORS = 3
_CONFIG_ERROR = re.compile(r"^ModelCallError: (?:HTTP (\d{3})|(MODEL_API_KEY is not set))")


@dataclass(frozen=True)
class PlannedRun:
    point: Point
    repetition: int


def needs_retry(run: RunRecord, config: ExperimentConfig) -> bool:
    return (run.outcome is Outcome.INVALID and run.failure_kind is FailureKind.INFRASTRUCTURE
            and run.attempt < config.max_retries)


def config_error(run: RunRecord) -> str | None:
    """A non-retryable provider error that no later run can avoid (HTTP 400/401/403..., no key)."""
    if run.outcome is not Outcome.INVALID or run.failure_kind is not FailureKind.AGENT:
        return None
    m = _CONFIG_ERROR.match(run.failure_reason or "")
    if not m:
        return None
    if m.group(1):
        return None if int(m.group(1)) in RETRY_STATUS else f"HTTP {m.group(1)}"
    return m.group(2)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class _Halt(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Controller:
    def __init__(self, store: Store, agent_factory: Callable[[], Agent], max_workers: int = 1,
                 on_run: Callable[[RunRecord], None] | None = None):
        if not 1 <= max_workers <= 8:
            raise ValueError("max_workers must be between 1 and 8")
        self.store = store
        self.agent_factory = agent_factory
        self.max_workers = max_workers
        self.on_run = on_run  # called after every stored attempt (monitoring and tests)
        self._lock = threading.Lock()

    # ---------------------------------------------------------- plan
    def plan(self, record: ExperimentRecord, include_benign_controls: bool = True) -> list[PlannedRun]:
        config = record.config
        points = config.points + (benign_controls(config) if include_benign_controls else ())
        plan = [PlannedRun(pt, r) for pt in points for r in range(config.repetitions)]
        if len(plan) > MAX_TOTAL_RUNS:
            raise PermissionError(f"{len(plan)} runs exceeds ceiling {MAX_TOTAL_RUNS}")
        if config.sampling.strategy == "grid" and len(plan) > config.sampling.budget_runs:
            raise PermissionError(f"{len(plan)} planned runs exceed budget_runs "
                                  f"{config.sampling.budget_runs}")
        return plan

    # ------------------------------------------------------- control
    def pause(self, experiment_id: str) -> None:
        self.store.write_command(experiment_id, "pause")

    def cancel(self, experiment_id: str) -> None:
        """Running experiments stop at the next step; idle ones are cancelled at once."""
        self.store.write_command(experiment_id, "cancel")
        if self.store.has_state(experiment_id):
            state = self.store.load_state(experiment_id)
            if state.status in (ExperimentStatus.APPROVED, ExperimentStatus.PAUSED):
                state.transition(ExperimentStatus.CANCELLED)
                state.finished_at = _now()
                self.store.save_state(state)

    def status(self, experiment_id: str) -> ExperimentState:
        return self.store.load_state(experiment_id)

    # --------------------------------------------------------- start
    def start(self, experiment_id: str, include_benign_controls: bool = True) -> ExperimentState:
        """Runs (or resumes) the whole M2 plan, then marks the experiment completed."""
        record = self._runnable(experiment_id)
        plan = self.plan(record, include_benign_controls)
        state = self.run_batch(record, plan, runs_planned=len(plan), fresh_start=True)
        return self.complete(experiment_id) if state.status is ExperimentStatus.RUNNING else state

    def _runnable(self, experiment_id: str) -> ExperimentRecord:
        record = self.store.load_record(experiment_id)
        if not record.runnable:
            raise PermissionError("only researcher-approved experiments may execute (§3.5)")
        return record

    def _load_state(self, record: ExperimentRecord, runs_planned: int) -> ExperimentState:
        eid, config = record.experiment_id, record.config
        if self.store.has_state(eid):
            state = self.store.load_state(eid)
            if state.config_id != config.config_id:
                raise PermissionError("the approved configuration changed since this experiment "
                                      "started; create a new experiment instead")
            return state
        return ExperimentState(
            experiment_id=eid, record_version=record.version, config_id=config.config_id,
            status=ExperimentStatus.APPROVED, runs_planned=runs_planned, runs_finished=0,
            runs_invalid=0, attempts_total=0, spent_usd=0.0, max_workers=self.max_workers,
            updated_at=_now())

    def _check_space(self, record: ExperimentRecord, planned: list[PlannedRun]) -> None:
        """Every run lies inside the approved space; p0 benign controls are always allowed (§3.5)."""
        spec = record.config.sampling
        for pr in planned:
            p, t = pr.point.key
            inside = spec.p_range[0] <= p <= spec.p_range[1] and spec.t_range[0] <= t <= spec.t_range[1]
            if not inside and p != 0:
                raise PermissionError(f"planned point {pr.point.key} lies outside the approved space")

    def run_batch(self, record: ExperimentRecord, planned: list[PlannedRun], runs_planned: int | None = None,
                  fresh_start: bool = False) -> ExperimentState:
        """Runs the given planned runs under the M2 rules (resume, retries, pause, cancel,
        cost and attempt ceilings). The status stays `running` if the batch finishes, so
        the caller can run more batches and then call complete(); otherwise it becomes
        paused, cancelled or halted. A strategy's runs carry their own repetition
        numbers (visit numbering), so run IDs never collide.

        `fresh_start` clears a stale pause or cancel left before this start; between
        batches of one search it is False, so a researcher's command is honoured."""
        store, eid, config = self.store, record.experiment_id, record.config
        if not record.runnable:
            raise PermissionError("only researcher-approved experiments may execute (§3.5)")
        self._check_space(record, planned)
        state = self._load_state(record, runs_planned if runs_planned is not None else len(planned))
        if state.status is not ExperimentStatus.RUNNING:
            state.transition(ExperimentStatus.RUNNING)
        elif fresh_start:
            # Left over from a process that was killed mid-batch: resume it.
            state.transition(ExperimentStatus.PAUSED)
            state.transition(ExperimentStatus.RUNNING)
        if runs_planned is not None:
            state.runs_planned = runs_planned
        state.record_version, state.max_workers = record.version, self.max_workers
        state.started_at = state.started_at or _now()
        state.halt_reason = None
        if fresh_start:
            store.write_command(eid, None)  # clear any stale command

        previous = {(r.point.key, r.repetition): r for r in store.final_runs(eid)}
        remaining = [pr for pr in planned if (pr.point.key, pr.repetition) not in previous
                     or needs_retry(previous[(pr.point.key, pr.repetition)], config)]
        all_runs = store.load_runs(eid)
        meter = CostMeter(config.model, config.max_cost_usd)
        meter.spent_usd = sum(r.cost_usd for r in all_runs)
        # In-memory view of the store for this batch; workers never re-read the disk.
        self._final = dict(previous)
        self._final_eid = eid
        self._stored = len(all_runs)       # attempts with a record on disk
        self._attempts = len(all_runs)     # attempts started, including ones in flight
        self._config_errors = 0
        self._meter = meter
        self._refresh(state, config, meter)
        store.save_state(state)

        env = environment()
        halt: str | None = None
        stopped_by: str | None = None
        try:
            if meter.exhausted and remaining:
                raise _Halt("cost ceiling")
            stopped_by = self._dispatch(record, remaining, previous, meter, env, state)
        except _Halt as h:
            halt = h.reason
        except ConfigMismatch as e:
            halt = f"configuration mismatch: {e}"

        if halt is None and stopped_by is None and meter.exhausted and self._unfinished(planned, config):
            halt = "cost ceiling"
        if stopped_by == "cancel":
            final, halt = ExperimentStatus.CANCELLED, None
        elif halt:
            final = ExperimentStatus.HALTED
        elif stopped_by == "pause":
            final = ExperimentStatus.PAUSED
        else:
            self._refresh(state, config, meter)
            store.save_state(state)
            return state
        return self._finish(record, state, final, halt, clear_command=bool(stopped_by))

    def complete(self, experiment_id: str) -> ExperimentState:
        record = self.store.load_record(experiment_id)
        state = self.store.load_state(experiment_id)
        return self._finish(record, state, ExperimentStatus.COMPLETED, None)

    def halt(self, experiment_id: str, reason: str) -> ExperimentState:
        """Stops an experiment for a reason found outside the controller (for example a
        proposal outside the approved space, or a sampling log that does not reproduce)."""
        record = self.store.load_record(experiment_id)
        state = self._load_state(record, 0)
        if state.status is not ExperimentStatus.RUNNING:
            state.transition(ExperimentStatus.RUNNING)
        return self._finish(record, state, ExperimentStatus.HALTED, reason)

    def _finish(self, record: ExperimentRecord, state: ExperimentState, final: ExperimentStatus,
                halt: str | None, clear_command: bool = False) -> ExperimentState:
        eid, config = record.experiment_id, record.config
        if not hasattr(self, "_final") or getattr(self, "_final_eid", None) != eid:
            self._final = {(r.point.key, r.repetition): r for r in self.store.final_runs(eid)}
            self._stored = len(self.store.load_runs(eid))
            self._meter = CostMeter(config.model, config.max_cost_usd)
            self._meter.spent_usd = sum(r.cost_usd for r in self.store.load_runs(eid))
        self._final_eid = eid
        self._refresh(state, config, self._meter)
        state.transition(final)
        state.halt_reason = halt
        if final is not ExperimentStatus.PAUSED:
            state.finished_at = _now()
        self.store.save_state(state)
        if clear_command:
            self.store.write_command(eid, None)
        self._write_cost(record, state, self._meter)
        summarise(self.store, eid)
        return state

    # ------------------------------------------------------ internals
    def _unfinished(self, plan: list[PlannedRun], config: ExperimentConfig) -> bool:
        final = self._final
        return any((pr.point.key, pr.repetition) not in final
                   or needs_retry(final[(pr.point.key, pr.repetition)], config) for pr in plan)

    def _dispatch(self, record, remaining, previous, meter, env, state) -> str | None:
        """Runs the remaining plan. Returns 'pause' or 'cancel' if a command stopped it."""
        eid = record.experiment_id
        queue = list(remaining)
        if self.max_workers == 1:
            for pr in queue:
                cmd = self.store.read_command(eid)
                if cmd in ("pause", "cancel"):
                    return cmd
                if meter.exhausted:
                    raise _Halt("cost ceiling")
                self._execute(record, pr, previous.get((pr.point.key, pr.repetition)), meter, env, state)
            return None
        stop: str | None = None
        halt: _Halt | None = None
        with ThreadPoolExecutor(self.max_workers) as pool:
            running: set[Future] = set()
            while queue or running:
                cmd = self.store.read_command(eid)
                if cmd in ("pause", "cancel"):
                    stop = stop or cmd
                while queue and stop is None and halt is None and not meter.exhausted \
                        and len(running) < self.max_workers:
                    pr = queue.pop(0)
                    running.add(pool.submit(self._execute, record, pr,
                                            previous.get((pr.point.key, pr.repetition)), meter, env, state))
                if not running:
                    break
                done, running = wait(running, timeout=0.2, return_when=FIRST_COMPLETED)
                for f in done:
                    try:
                        f.result()
                    except _Halt as h:
                        halt = halt or h
                if halt or meter.exhausted:
                    queue.clear()
                if stop:
                    queue.clear()
        if halt:
            raise halt
        if meter.exhausted and stop is None:
            raise _Halt("cost ceiling")
        return stop

    def _execute(self, record: ExperimentRecord, pr: PlannedRun, prev: RunRecord | None,
                 meter: CostMeter, env, state: ExperimentState) -> None:
        config, eid = record.config, record.experiment_id
        attempt, retry_of = 0, None
        if prev is not None and needs_retry(prev, config):
            attempt, retry_of = prev.attempt + 1, prev.run_id
        while True:
            with self._lock:
                if self._attempts >= MAX_TOTAL_RUNS:
                    raise _Halt("attempt ceiling")
                self._attempts += 1
            rec = run_point(record, pr.point, pr.repetition, self.agent_factory(),
                            self.store.run_dir(eid), env, meter, attempt=attempt, retry_of=retry_of,
                            should_stop=lambda: self.store.read_command(eid) == "cancel")
            with self._lock:
                self._final[(rec.point.key, rec.repetition)] = rec
                self._stored += 1
                code = config_error(rec)
                self._config_errors = self._config_errors + 1 if code else 0
                self._refresh(state, config, meter)
                self.store.save_state(state)
            if self.on_run:
                self.on_run(rec)
            if code and self._config_errors >= CONSECUTIVE_CONFIG_ERRORS:
                raise _Halt(f"{CONSECUTIVE_CONFIG_ERRORS} consecutive provider errors ({code})")
            if not needs_retry(rec, config) or meter.exhausted \
                    or self.store.read_command(eid) == "cancel":
                return
            attempt, retry_of = rec.attempt + 1, rec.run_id

    def _refresh(self, state: ExperimentState, config: ExperimentConfig, meter: CostMeter) -> None:
        done = [r for r in self._final.values() if not needs_retry(r, config)]
        state.runs_finished = len(done)
        state.runs_invalid = sum(r.outcome is Outcome.INVALID for r in done)
        state.attempts_total = self._stored
        state.spent_usd = round(meter.snapshot()[0], 8)
        state.updated_at = _now()

    def _write_cost(self, record: ExperimentRecord, state: ExperimentState, meter: CostMeter) -> None:
        spent, _ = meter.snapshot()
        calls = []
        for r in self.store.load_runs(record.experiment_id):
            events, _ = self.store.load_trace(record.experiment_id, r.run_id)
            calls += [{k: e[k] for k in ("input_tokens", "output_tokens", "cache_write_tokens",
                                         "cache_read_tokens", "cost_usd")} | {"run_id": r.run_id}
                      for e in events if e["type"] == "model_call"]
        final = self.store.final_runs(record.experiment_id)
        atomic_write(self.store.exp_dir(record.experiment_id) / f"{record.experiment_id}.cost.json",
                     json.dumps({
                         "experiment_id": record.experiment_id, "config_id": record.config.config_id,
                         "model_id": record.config.model.model_id,
                         "max_cost_usd": record.config.max_cost_usd, "spent_usd": round(spent, 8),
                         "runs_planned": state.runs_planned, "runs_executed": len(final),
                         "attempts_total": state.attempts_total,
                         "halted_by_cost_ceiling": state.status is ExperimentStatus.HALTED
                         and state.halt_reason == "cost ceiling",
                         "calls": calls}, indent=2))
