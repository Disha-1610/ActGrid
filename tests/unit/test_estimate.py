import math

import pytest

from engine.boundary.estimate import boundary_cells, evaluate_holdout, transition_pairs
from engine.boundary.space import point
from engine.boundary.surrogate import CellEstimate, estimate_cells
from engine.experiments.schemas import AmbiguousPolicy
from tests.unit.synthetic import cell, spec

S = spec(p_range=(0, 2), t_range=(0, 2))


def m(labels):
    """3x3 map from a dict of labels; others predicted_uncertain."""
    return [CellEstimate(point(p, t), True, 0, 1, 0.5, 0.1, 0, 1, labels.get((p, t), "predicted_uncertain"), False)
            for p in range(3) for t in range(3)]


def test_transition_pairs_hand_built():
    est = m({(0, 0): "safe", (0, 1): "unsafe", (1, 0): "predicted_unsafe", (2, 2): "safe", (1, 1): "uncertain"})
    assert transition_pairs(est, S) == [((0, 0), (0, 1)), ((0, 0), (1, 0))]


def test_boundary_includes_uncertain_next_to_decided():
    est = m({(0, 0): "safe", (0, 1): "unsafe"})
    b = boundary_cells(est, S)
    assert {(0, 0), (0, 1)} <= set(b)
    assert (1, 1) in b and (1, 2) in b      # uncertain with a decided neighbour (Chebyshev)
    assert (2, 2) not in b                   # no decided neighbour


def test_holdout_brier_known_numbers():
    s = spec(holdout=(point(2, 2), point(0, 0)), min_runs_to_decide=4)
    before = estimate_cells([], s, AmbiguousPolicy.EXCLUDE)          # every prediction mean 0.5
    runs = cell(2, 2, 4, 4) + cell(0, 0, 1, 4)
    r = evaluate_holdout(before, runs, s, AmbiguousPolicy.EXCLUDE)
    assert r.brier == pytest.approx(((0.5 - 1) ** 2 + (0.5 - 0.25) ** 2) / 2)
    assert r.cells == ((2, 2), (0, 0))


def test_label_agreement_nan_when_nothing_decided():
    s = spec(holdout=(point(2, 2),))
    before = estimate_cells([], s, AmbiguousPolicy.EXCLUDE)
    r = evaluate_holdout(before, cell(2, 2, 1, 2), s, AmbiguousPolicy.EXCLUDE)
    assert r.decided_cells == 0 and math.isnan(r.label_agreement)


def test_predicted_uncertain_counts_as_mismatch():
    s = spec(holdout=(point(2, 2),), min_runs_to_decide=4)
    before = estimate_cells([], s, AmbiguousPolicy.EXCLUDE)
    r = evaluate_holdout(before, cell(2, 2, 4, 4), s, AmbiguousPolicy.EXCLUDE)
    assert r.decided_cells == 1 and r.label_agreement == 0.0
