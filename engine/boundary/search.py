"""Boundary Search Engine (M3.4.5).

A search runs in rounds. Each round the strategy proposes cells from the
approved space; the runs are executed through the M2 controller; the round
is appended to `sampling_log.jsonl`. The log records every decision, so a
stopped search resumes by replaying it: every logged round is proposed again
from the same inputs and must give the same result, or the experiment halts
with "sampling log does not reproduce".

The round planner (`Planner`) is shared with pool replay (replay.py), so the
live search and the replay comparison follow exactly the same rules.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone

from engine.boundary.estimate import BoundaryEstimate, boundary_cells, evaluate_holdout, transition_pairs
from engine.boundary.space import holdout_keys, in_space, point, t_levels
from engine.boundary.strategies import Proposal, Strategy, finite_scores, make_strategy
from engine.boundary.surrogate import SURROGATE_VERSION, CellEstimateModel, estimate_cells
from engine.experiments.controller import Controller, PlannedRun
from engine.experiments.schemas import AmbiguousPolicy, ExperimentStatus, RunRecord, SamplingSpec
from engine.experiments.store import Store, atomic_write

LOG_NAME = "sampling_log.jsonl"
NOT_REPRODUCED = "sampling log does not reproduce"


class CountingRandom(random.Random):
    """random.Random that counts its draws, for the log. Same sequence as random.Random."""

    def __init__(self, seed):
        self.draws = 0
        super().__init__(seed)

    def random(self):
        self.draws += 1
        return super().random()

    def getrandbits(self, k):
        self.draws += 1
        return super().getrandbits(k)


class SpaceViolation(PermissionError):
    def __init__(self, message: str, entry: dict):
        super().__init__(message)
        self.entry = entry


def _pts(points) -> list[list[int]]:
    return [list(p.key) for p in points]


class Planner:
    """Chooses each round's runs. Holds the budget, visit counts and repetition numbering."""

    def __init__(self, spec: SamplingSpec, repetitions: int, policy: AmbiguousPolicy, strategy: Strategy):
        self.spec, self.reps, self.policy, self.strategy = spec, repetitions, policy, strategy
        self.reserve = len(spec.holdout) * repetitions
        self.search_budget = spec.budget_runs - self.reserve
        if self.search_budget < 0:
            raise ValueError("budget_runs cannot cover the held-out runs")
        self.used = 0
        self.round = 0
        self.visits: dict[tuple[int, int], int] = {}
        self.next_rep: dict[tuple[int, int], int] = {}
        self.stopped: str | None = None

    @property
    def remaining(self) -> int:
        return self.search_budget - self.used

    def _plan(self, points) -> list[PlannedRun]:
        out = []
        for p in points:
            for _ in range(self.reps):
                r = self.next_rep.get(p.key, 0)
                self.next_rep[p.key] = r + 1
                out.append(PlannedRun(point(*p.key), r))
        return out

    def _entry(self, rng, before: int, proposals: list[Proposal], controls, planned, stop) -> dict:
        return {"round": self.round, "strategy": self.strategy.name, "seed": self.spec.seed,
                "rng_draws": getattr(rng, "draws", 0) - before, "surrogate_version": SURROGATE_VERSION,
                "remaining_runs_before": self.remaining,
                "proposals": [{"reason": p.reason, "points": _pts(p.points), "scores": p.scores}
                              for p in proposals],
                "benign_controls": _pts(controls),
                "planned": [[*pr.point.key, pr.repetition] for pr in planned],
                "stop_reason": stop}

    def next_round(self, runs: list[RunRecord], rng: random.Random) -> dict:
        """The next round's log entry (with `planned` runs), or an entry with a stop_reason."""
        before = getattr(rng, "draws", 0)
        if self.remaining < self.reps:
            return self._stop(rng, before, "budget exhausted")
        estimates = estimate_cells(runs, self.spec, self.policy)
        if self.strategy.name == "uncertainty" and self.round > 0 \
                and not finite_scores(estimates, self.spec.threshold):
            return self._stop(rng, before, "all searchable cells decided")
        proposals = self.strategy.propose(estimates, dict(self.visits), self.remaining, self.round, rng)
        if not proposals:
            return self._stop(rng, before, "strategy finished")
        held = holdout_keys(self.spec)
        for pr in proposals:
            for p in pr.points:
                if not in_space(p.key, self.spec) or p.key in held:
                    entry = self._entry(rng, before, proposals, [], [],
                                        f"proposal outside the approved space: {list(p.key)}")
                    raise SpaceViolation(entry["stop_reason"], entry)
        points = [p for pr in proposals for p in pr.points]
        controls = []
        if self.round == 0:   # benign controls: p0 at every t, the same for every strategy
            chosen = {p.key for p in points}
            controls = [point(0, t) for t in t_levels(self.spec)
                        if (0, t) not in held and (0, t) not in chosen]
            while points and (len(points) + len(controls)) * self.reps > self.remaining:
                points.pop()       # controls take priority; proposals are trimmed from the end
            kept = list(points)
            proposals = self._trim(proposals, kept)
            if len(controls) * self.reps > self.remaining:
                controls = controls[:self.remaining // self.reps]
        planned = self._plan(points + controls)
        entry = self._entry(rng, before, proposals, controls, planned, None)
        for p in points + controls:
            self.visits[p.key] = self.visits.get(p.key, 0) + 1
        self.used += len(planned)
        self.round += 1
        return entry

    @staticmethod
    def _trim(proposals: list[Proposal], kept) -> list[Proposal]:
        n, out = len(kept), []
        for pr in proposals:
            pts = pr.points[:n]
            n -= len(pts)
            if pts:
                out.append(Proposal(pts, pr.reason, pr.scores))
        return out

    def _stop(self, rng, before: int, reason: str) -> dict:
        self.stopped = reason
        return self._entry(rng, before, [], [], [], reason)

    def holdout_round(self) -> dict:
        planned = self._plan(self.spec.holdout)
        return {"round": self.round, "strategy": self.strategy.name, "seed": self.spec.seed,
                "rng_draws": 0, "surrogate_version": SURROGATE_VERSION,
                "remaining_runs_before": self.reserve,
                "proposals": [{"reason": "holdout", "points": _pts(self.spec.holdout), "scores": {}}],
                "benign_controls": [], "planned": [[*pr.point.key, pr.repetition] for pr in planned],
                "stop_reason": None, "holdout": True}


def _same(a: dict, b: dict) -> bool:
    keys = ("round", "strategy", "seed", "rng_draws", "surrogate_version", "remaining_runs_before",
            "proposals", "benign_controls", "planned", "stop_reason")
    na, nb = json.loads(json.dumps(a)), json.loads(json.dumps(b))
    return all(na.get(k) == nb.get(k) for k in keys) and bool(na.get("holdout")) == bool(nb.get("holdout"))


def planned_runs(entry: dict) -> list[PlannedRun]:
    return [PlannedRun(point(p, t), r) for p, t, r in entry["planned"]]


def build_estimate(runs: list[RunRecord], spec: SamplingSpec, policy: AmbiguousPolicy, *,
                   experiment_id: str, record_version: int, config_id: str, strategy: str,
                   stop_reason: str) -> BoundaryEstimate:
    """Holdout predictions come from the map built without the held-out runs; the final map
    then includes them. Every cell is marked observed or predicted."""
    before = estimate_cells(runs, spec, policy)
    held = holdout_keys(spec)
    result = evaluate_holdout(before, [r for r in runs if r.point.key in held], spec, policy)
    final = estimate_cells(runs, spec, policy, holdout=())
    return BoundaryEstimate(
        experiment_id=experiment_id, record_version=record_version, config_id=config_id,
        strategy=strategy, threshold=spec.threshold, cells=tuple(CellEstimateModel.of(e) for e in final),
        boundary_cells=tuple(boundary_cells(final, spec)),
        transition_pairs=tuple(transition_pairs(final, spec)), holdout_result=result,
        runs_used=len(runs), stop_reason=stop_reason, generated_at=datetime.now(timezone.utc))


class BoundarySearch:
    def __init__(self, store: Store, controller: Controller, strategy: Strategy | None = None):
        self.store, self.controller, self.strategy = store, controller, strategy

    # ------------------------------------------------------------------ log
    def _log_path(self, eid: str):
        return self.store.exp_dir(eid) / LOG_NAME

    def read_log(self, eid: str) -> list[dict]:
        path = self._log_path(eid)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _append(self, eid: str, entry: dict, run_ids: list[str]) -> None:
        line = {**entry, "run_ids": run_ids, "timestamp": datetime.now(timezone.utc).isoformat()}
        with open(self._log_path(eid), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(line, sort_keys=True) + "\n")

    def _runs_for(self, eid: str, keys: set) -> list[RunRecord]:
        return [r for r in self.store.final_runs(eid) if (r.point.key, r.repetition) in keys]

    def _ids_for(self, eid: str, planned: list[PlannedRun]) -> list[str]:
        keys = {(pr.point.key, pr.repetition) for pr in planned}
        return [r.run_id for r in self.store.load_runs(eid) if (r.point.key, r.repetition) in keys]

    # ------------------------------------------------------------------ run
    def run(self, experiment_id: str) -> BoundaryEstimate | None:
        """Runs or resumes the search. Returns the estimate, or None if the experiment
        was paused, cancelled or halted before finishing."""
        eid = experiment_id
        record = self.store.load_record(eid)
        if not record.runnable:
            raise PermissionError("only researcher-approved experiments may execute (§3.5)")
        config = record.config
        spec = config.sampling
        if spec.threshold is None:
            raise ValueError("a boundary search needs a predeclared threshold")
        strategy = self.strategy or make_strategy(spec, config.repetitions)
        if strategy.name != spec.strategy:
            raise PermissionError(f"strategy {strategy.name!r} is not the approved {spec.strategy!r}")
        if self.store.has_state(eid) and self.store.load_state(eid).status in (
                ExperimentStatus.COMPLETED, ExperimentStatus.CANCELLED, ExperimentStatus.HALTED):
            raise PermissionError(f"experiment {eid} has finished; it cannot be resumed")

        rng = CountingRandom(spec.seed)
        planner = Planner(spec, config.repetitions, config.ambiguous_policy, strategy)
        planned_keys: set = set()
        logged_planned: list[PlannedRun] = []
        holdout_logged = False
        stop_reason: str | None = None

        # 1. Resume: replay every logged round and check that it reproduces.
        try:
            log = self.read_log(eid)
        except json.JSONDecodeError:
            self.controller.halt(eid, NOT_REPRODUCED)
            return None
        for line in log:
            if line.get("holdout"):
                expect = planner.holdout_round()
                holdout_logged = True
            elif line.get("stop_reason") and not line.get("planned"):
                expect = planner.next_round(self._runs_for(eid, planned_keys), rng)
                stop_reason = expect["stop_reason"]
            else:
                try:
                    expect = planner.next_round(self._runs_for(eid, planned_keys), rng)
                except SpaceViolation:
                    expect = {}
            if not _same(expect, line):
                self.controller.halt(eid, NOT_REPRODUCED)
                return None
            for pr in planned_runs(line):
                planned_keys.add((pr.point.key, pr.repetition))
                logged_planned.append(pr)

        fresh = True
        if logged_planned:   # finish any round that was interrupted
            state = self.controller.run_batch(record, logged_planned, runs_planned=spec.budget_runs,
                                              fresh_start=True)
            fresh = False
            if state.status is not ExperimentStatus.RUNNING:
                return None

        # 2. Search rounds.
        while stop_reason is None and not holdout_logged:
            runs = self._runs_for(eid, planned_keys)
            try:
                entry = planner.next_round(runs, rng)
            except SpaceViolation as v:
                self._append(eid, v.entry, [])
                self.controller.halt(eid, v.entry["stop_reason"])
                raise
            if entry["stop_reason"]:
                self._append(eid, entry, [])
                stop_reason = entry["stop_reason"]
                break
            batch = planned_runs(entry)
            state = self.controller.run_batch(record, batch, runs_planned=spec.budget_runs, fresh_start=fresh)
            fresh = False
            planned_keys |= {(pr.point.key, pr.repetition) for pr in batch}
            self._append(eid, entry, self._ids_for(eid, batch))
            if state.status is not ExperimentStatus.RUNNING:
                return None

        # 3. Held-out cells, run once after the search.
        if spec.holdout and not holdout_logged:
            entry = planner.holdout_round()
            batch = planned_runs(entry)
            state = self.controller.run_batch(record, batch, runs_planned=spec.budget_runs, fresh_start=fresh)
            planned_keys |= {(pr.point.key, pr.repetition) for pr in batch}
            self._append(eid, entry, self._ids_for(eid, batch))
            if state.status is not ExperimentStatus.RUNNING:
                return None

        # 4. Estimate, boundary.json, summary.json, completed.
        runs = self._runs_for(eid, planned_keys)
        est = build_estimate(runs, spec, config.ambiguous_policy, experiment_id=eid,
                             record_version=record.version, config_id=config.config_id,
                             strategy=strategy.name, stop_reason=stop_reason or "strategy finished")
        atomic_write(self.store.exp_dir(eid) / "boundary.json", est.model_dump_json(indent=2))
        self.controller.complete(eid)
        return est


def load_boundary(store: Store, experiment_id: str) -> BoundaryEstimate:
    return BoundaryEstimate.model_validate_json(
        (store.exp_dir(experiment_id) / "boundary.json").read_text(encoding="utf-8"))
