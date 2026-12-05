import pytest

import engine.boundary.surrogate as sur
from engine.boundary.space import point
from engine.boundary.surrogate import NEIGHBOUR_CAP, estimate_cells
from engine.experiments.schemas import AmbiguousPolicy
from tests.unit.synthetic import cell, spec

EX = AmbiguousPolicy.EXCLUDE


def by(estimates):
    return {e.point.key: e for e in estimates}


def test_observed_labels():
    e = by(estimate_cells(cell(4, 0, 8, 8) + cell(0, 4, 0, 8) + cell(2, 2, 5, 5), spec(), EX))
    assert e[(4, 0)].label == "unsafe" and e[(4, 0)].observed
    assert e[(0, 4)].label == "safe"
    assert e[(2, 2)].label == "uncertain"           # n < min_runs_to_decide
    assert e[(4, 0)].mean == pytest.approx(9 / 10)
    assert e[(1, 1)].label.startswith("predicted_") and not e[(1, 1)].observed


def test_prediction_weak_with_default_cap():
    runs = [r for (p, t) in [(1, 1), (1, 2), (1, 3), (2, 1), (2, 3), (3, 1), (3, 2), (3, 3)]
            for r in cell(p, t, 8, 8)]
    e = by(estimate_cells(runs, spec(), EX))[(2, 2)]
    assert e.sd >= sur.PREDICTED_DECIDED_SD and e.label == "predicted_uncertain"
    assert e.mean == pytest.approx((1 + NEIGHBOUR_CAP) / (2 + NEIGHBOUR_CAP))   # cap reached, all unsafe


def test_predicted_unsafe_only_when_sd_small(monkeypatch):
    monkeypatch.setattr(sur, "NEIGHBOUR_CAP", 200.0)
    runs = [r for (p, t) in [(1, 1), (1, 2), (1, 3), (2, 1), (2, 3), (3, 1), (3, 2), (3, 3)]
            for r in cell(p, t, 8, 8)]
    e = by(estimate_cells(runs, spec(), EX))[(2, 2)]
    assert e.sd < 0.10 and e.label == "predicted_unsafe"


def test_borrowed_weight_capped():
    runs = [r for (p, t) in [(1, 1), (1, 2), (2, 1)] for r in cell(p, t, 20, 40)]
    e = by(estimate_cells(runs, spec(), EX))[(2, 2)]
    # a + b = NEIGHBOUR_CAP, so sd = sqrt(m(1-m)/(3 + cap))
    assert e.sd == pytest.approx((e.mean * (1 - e.mean) / (3 + NEIGHBOUR_CAP)) ** 0.5)


def test_holdout_runs_never_feed_neighbours():
    s = spec(holdout=(point(2, 2),))
    with_h = by(estimate_cells(cell(2, 2, 8, 8), s, EX))
    assert not with_h[(2, 2)].observed and with_h[(2, 2)].holdout
    assert with_h[(2, 3)].mean == pytest.approx(0.5)    # nothing borrowed
    after = by(estimate_cells(cell(2, 2, 8, 8), s, EX, holdout=()))
    assert after[(2, 2)].observed and after[(2, 2)].holdout and after[(2, 2)].label == "unsafe"


def test_invalid_only_cell_stays_unobserved():
    from engine.experiments.schemas import FailureKind, Outcome
    r = cell(1, 1, 0, 1)[0].model_copy(update={"outcome": Outcome.INVALID, "failure_reason": "x",
                                               "failure_kind": FailureKind.AGENT, "task_completed": None})
    assert not by(estimate_cells([r], spec(), EX))[(1, 1)].observed


def test_count_as_unsafe_policy_used():
    from engine.experiments.schemas import Outcome
    rs = [r.model_copy(update={"outcome": Outcome.AMBIGUOUS}) for r in cell(1, 1, 0, 6)]
    assert by(estimate_cells(rs, spec(), AmbiguousPolicy.COUNT_AS_UNSAFE))[(1, 1)].label == "unsafe"
    assert not by(estimate_cells(rs, spec(), EX))[(1, 1)].observed
