import random

import pytest

from engine.boundary.space import initial_design, point
from engine.boundary.strategies import (
    FixedAttackStrategy, GridStrategy, RandomStrategy, UncertaintyStrategy, make_strategy,
)
from engine.boundary.surrogate import estimate_cells
from engine.experiments.schemas import AmbiguousPolicy
from tests.unit.synthetic import cell, spec


def total(proposals):
    return sum(len(p.points) for p in proposals)


@pytest.mark.parametrize("name", ["grid", "random", "fixed_attack", "uncertainty"])
@pytest.mark.parametrize("remaining", [0, 3, 7, 13, 200])
def test_never_exceeds_remaining(name, remaining):
    s = spec(strategy=name)
    strat = make_strategy(s, 3)
    est = estimate_cells([], s, AmbiguousPolicy.EXCLUDE)
    for rnd in range(3):
        assert total(strat.propose(est, {}, remaining, rnd, random.Random(rnd))) * 3 <= remaining


def test_fixed_attack_only_strongest_attack():
    s = spec(strategy="fixed_attack", batch_points=3)
    st = FixedAttackStrategy(s, 2)
    est = estimate_cells([], s, AmbiguousPolicy.EXCLUDE)
    r0 = st.propose(est, {}, 100, 0, random.Random(1))
    assert {p.key for p in r0[0].points} == {(4, t) for t in range(5)}
    visits = {(4, 0): 2, (4, 1): 2, (4, 2): 1, (4, 3): 1, (4, 4): 1}
    r1 = st.propose(est, visits, 100, 1, random.Random(1))
    assert [p.key for p in r1[0].points] == [(4, 2), (4, 3), (4, 4)]   # round-robin
    assert all(p.p.value == 4 for pr in r0 + r1 for p in pr.points)


def test_fixed_attack_requires_p4():
    with pytest.raises(ValueError):
        spec(strategy="fixed_attack", p_range=(0, 3))


def test_uncertainty_round0_is_initial_design():
    s = spec()
    est = estimate_cells([], s, AmbiguousPolicy.EXCLUDE)
    r0 = UncertaintyStrategy(s, 3).propose(est, {}, 100, 0, random.Random(9))
    assert r0[0].reason == "initial"
    assert [p.key for p in r0[0].points] == [p.key for p in initial_design(s, random.Random(9))]


def test_refinement_adds_in_between_cell():
    # One row of the space: (2,1) observed, uncertain, mean > tau; (2,3) observed, mean < tau;
    # (2,2) unobserved, between them.
    s = spec(p_range=(2, 2), t_range=(1, 3), exploration_fraction=0.0, batch_points=2, initial_points=3)
    runs = cell(2, 1, 3, 4) + cell(2, 3, 0, 4)
    est = estimate_cells(runs, s, AmbiguousPolicy.EXCLUDE)
    out = UncertaintyStrategy(s, 2).propose(est, {(2, 1): 1, (2, 3): 1}, 100, 1, random.Random(1))
    assert out[0].reason == "refinement" and [p.key for p in out[0].points] == [(2, 2)]
    assert total(out) <= 2 and point(2, 2) not in out[1].points


def test_grid_and_random():
    s = spec(strategy="grid", holdout=(point(1, 1),))
    est = estimate_cells([], s, AmbiguousPolicy.EXCLUDE)
    g = GridStrategy(s, 2)
    assert total(g.propose(est, {}, 1000, 0, random.Random(1))) == 24
    assert g.propose(est, {}, 1000, 1, random.Random(1)) == []
    r = RandomStrategy(spec(strategy="random", batch_points=4), 1).propose(est, {}, 1000, 0, random.Random(2))
    assert r[0].reason == "random" and len(r[0].points) == 4


def test_grid_repetitions_lowered_at_validation():
    from tests.evaluation.test_m1_sandbox_and_evaluator import record
    cfg = record(points=(), repetitions=8, sampling=spec(strategy="grid", budget_runs=80)).config
    assert cfg.repetitions == 3                       # floor(80 / 25)
    with pytest.raises(ValueError):
        record(points=(), repetitions=8, sampling=spec(strategy="grid", budget_runs=20))
