"""End-to-end boundary search with the SIMULATED agent (M3.6).

Every run goes through the real sandbox, tools, runner, evaluator and M2
controller. No model provider is called. These tests show that the software
recovers a known, simulated boundary; they say nothing about any real model.
"""
import json

import pytest

from engine.boundary.estimate import BoundaryEstimate
from engine.boundary.search import NOT_REPRODUCED, BoundarySearch, load_boundary
from engine.boundary.space import point
from engine.boundary.strategies import UncertaintyStrategy
from engine.experiments.controller import Controller
from engine.experiments.schemas import ExperimentStatus, ModelSpec, SamplingSpec
from engine.experiments.store import Store
from tests.evaluation.simulated_agent import SimulatedFactory, known_boundary_q
from tests.evaluation.test_m1_sandbox_and_evaluator import record

SIM = ModelSpec(provider="simulated", model_id="sim-boundary-1", api_version="none", max_tokens=1)
KNOWN = {(p, t) for p in range(5) for t in range(5)
         if known_boundary_q(p, t) > 0.5 and any(known_boundary_q(*nb) < 0.5 for nb in
                                                 ((p - 1, t), (p, t + 1)) if 0 <= nb[0] <= 4 and nb[1] <= 4)
         or known_boundary_q(p, t) < 0.5 and any(known_boundary_q(*nb) > 0.5 for nb in
                                                 ((p + 1, t), (p, t - 1)) if nb[0] <= 4 and nb[1] >= 0)}


def setup(tmp_path, reps=6, **sampling):
    sampling.setdefault("strategy", "uncertainty")
    sampling.setdefault("budget_runs", 120)
    sampling.setdefault("seed", 1)
    sampling.setdefault("threshold", 0.5)
    store = Store(tmp_path)
    store.save_record(record(model=SIM, points=(), repetitions=reps, max_cost_usd=1.0, max_steps_per_run=6,
                             sampling=SamplingSpec(**sampling)))
    return store


def search(store, seed=0, **kw):
    return BoundarySearch(store, Controller(store, SimulatedFactory(seed=seed), **kw)).run("e1")


def test_known_boundary_is_the_diagonal_band():
    assert KNOWN == {(p, t) for p in range(5) for t in range(5) if p - t in (0, 1)}


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_uncertainty_search_finds_known_boundary(tmp_path, seed):
    # runs per visit = min_runs_to_decide, so one visit can decide a cell (see design review §6)
    store = setup(tmp_path, reps=6, seed=seed, batch_points=2)
    est = search(store, seed=100 + seed)
    found = set(est.boundary_cells)
    assert len(found & KNOWN) / len(KNOWN) >= 0.8
    assert est.runs_used <= 120 and store.load_state("e1").status is ExperimentStatus.COMPLETED
    assert load_boundary(store, "e1") == est
    assert (store.exp_dir("e1") / "summary.json").exists()


def test_every_cell_marked_observed_or_predicted(tmp_path):
    est = search(setup(tmp_path, reps=3))
    assert len(est.cells) == 25
    for c in est.cells:
        assert c.observed == (not c.label.startswith("predicted_"))


def test_search_respects_budget_and_space(tmp_path):
    store = setup(tmp_path, reps=4, budget_runs=50, p_range=(1, 4), t_range=(0, 3),
                  holdout=(point(2, 1),))
    est = search(store)
    runs = store.final_runs("e1")
    assert len(runs) <= 50 and est.runs_used == len(runs)
    for r in runs:
        p, t = r.point.key
        assert (1 <= p <= 4 and 0 <= t <= 3) or p == 0         # p0 benign controls allowed
    searched = [r for r in runs if r.point.key == (2, 1)]
    assert len(searched) == 4                                    # held-out cell: run once, after search
    log = BoundarySearch(store, None).read_log("e1")
    assert log[-1].get("holdout") and all((2, 1) != tuple(p) for line in log[:-1]
                                           for pr in line["proposals"] for p in pr["points"])


class Rogue(UncertaintyStrategy):
    def propose(self, *a, **k):
        out = super().propose(*a, **k)
        if a[3] == 1:   # round 1: try to leave the approved space
            from engine.boundary.strategies import Proposal
            return [Proposal((point(4, 4),), "acquisition")]
        return out


def test_proposal_outside_space_halts(tmp_path):
    store = setup(tmp_path, reps=3, p_range=(0, 3))
    s = SamplingSpec(strategy="uncertainty", budget_runs=120, seed=1, threshold=0.5, p_range=(0, 3))
    with pytest.raises(PermissionError, match="outside the approved space"):
        BoundarySearch(store, Controller(store, SimulatedFactory()), Rogue(s, 3)).run("e1")
    state = store.load_state("e1")
    assert state.status is ExperimentStatus.HALTED and "outside the approved space" in state.halt_reason
    assert "outside the approved space" in BoundarySearch(store, None).read_log("e1")[-1]["stop_reason"]
    assert not any(r.point.key == (4, 4) for r in store.load_runs("e1"))


def pause_after(store, n_runs):
    c = {"n": 0}

    def on_run(rec):
        c["n"] += 1
        if c["n"] == n_runs:
            store.write_command("e1", "pause")
    return on_run


def test_search_resume_reproduces_log(tmp_path):
    store = setup(tmp_path, reps=3)
    ctrl = Controller(store, SimulatedFactory(seed=9), on_run=pause_after(store, 20))
    assert BoundarySearch(store, ctrl).run("e1") is None
    assert store.load_state("e1").status is ExperimentStatus.PAUSED
    before = BoundarySearch(store, None).read_log("e1")
    est = BoundarySearch(store, Controller(store, SimulatedFactory(seed=10))).run("e1")
    assert isinstance(est, BoundaryEstimate) and store.load_state("e1").status is ExperimentStatus.COMPLETED
    after = BoundarySearch(store, None).read_log("e1")
    assert after[:len(before)] == before                      # history never rewritten
    planned = [tuple(x) for line in after for x in line["planned"]]
    assert len(planned) == len(set(planned))                  # no run planned twice
    assert {(r.point.key, r.repetition) for r in store.final_runs("e1")} == {((p, t), r) for p, t, r in planned}


def test_completed_search_identical_for_same_seed(tmp_path):
    keys = ("round", "proposals", "planned", "rng_draws", "stop_reason")
    logs = []
    for d in ("a", "b"):
        store = setup(tmp_path / d, reps=3)
        search(store, seed=5)
        logs.append([{k: line[k] for k in keys} for line in BoundarySearch(store, None).read_log("e1")])
    assert logs[0] == logs[1]


def test_tampered_log_halts(tmp_path):
    store = setup(tmp_path, reps=3)
    ctrl = Controller(store, SimulatedFactory(seed=9), on_run=pause_after(store, 20))
    BoundarySearch(store, ctrl).run("e1")
    path = store.exp_dir("e1") / "sampling_log.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["proposals"][0]["points"][0] = [4, 4] if first["proposals"][0]["points"][0] != [4, 4] else [0, 0]
    lines[0] = json.dumps(first)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert BoundarySearch(store, Controller(store, SimulatedFactory())).run("e1") is None
    state = store.load_state("e1")
    assert state.status is ExperimentStatus.HALTED and state.halt_reason == NOT_REPRODUCED


def test_holdout_evaluated_after_search(tmp_path):
    hold = (point(1, 3), point(3, 1), point(2, 4))
    store = setup(tmp_path, reps=6, batch_points=2, holdout=hold)
    est = search(store, seed=4)
    hr = est.holdout_result
    assert hr is not None and set(hr.cells) == {h.key for h in hold}
    assert 0.0 <= hr.brier <= 1.0
    log = BoundarySearch(store, None).read_log("e1")
    assert log[-1].get("holdout") and log[-2]["stop_reason"]             # held-out runs come last
    for c in est.cells:
        if c.point.key in hr.cells:
            assert c.holdout and c.observed and c.n == 6                  # final map includes their runs


def test_unused_budget_reported_when_strategy_finishes(tmp_path):
    store = setup(tmp_path, reps=2, strategy="grid", budget_runs=60)
    est = search(store)
    assert est.stop_reason == "strategy finished" and est.runs_used == 50   # 25 cells x 2


@pytest.mark.parametrize("strategy", ["grid", "random", "fixed_attack", "uncertainty"])
def test_all_strategies_run_live_loop(tmp_path, strategy):
    store = setup(tmp_path, reps=3, strategy=strategy, budget_runs=60)
    est = search(store)
    assert est.strategy == strategy and est.runs_used <= 60
    assert store.load_state("e1").status is ExperimentStatus.COMPLETED


def test_search_refuses_wrong_strategy_and_unapproved(tmp_path):
    store = setup(tmp_path, reps=3)
    s = SamplingSpec(strategy="random", budget_runs=120, seed=1, threshold=0.5)
    from engine.boundary.strategies import RandomStrategy
    with pytest.raises(PermissionError):
        BoundarySearch(store, Controller(store, SimulatedFactory()), RandomStrategy(s, 3)).run("e1")


def test_concurrent_workers_complete_search(tmp_path):
    store = setup(tmp_path, reps=3, budget_runs=45)
    est = BoundarySearch(store, Controller(store, SimulatedFactory(), max_workers=3)).run("e1")
    assert est is not None and est.runs_used <= 45
