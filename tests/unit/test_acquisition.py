import math
import random

from engine.boundary.acquisition import choose, explore, straddle_scores
from engine.boundary.space import point
from engine.boundary.surrogate import CellEstimate


def est(p, t, mean, sd, label="uncertain", holdout=False):
    return CellEstimate(point(p, t), True, 0, 1, mean, sd, 0, 1, label, holdout)


def test_close_and_uncertain_outranks_far():
    s = straddle_scores([est(0, 0, 0.5, 0.2), est(0, 1, 0.9, 0.05)], 0.5)
    assert s[(0, 0)] > s[(0, 1)]


def test_decided_and_holdout_score_minus_inf():
    s = straddle_scores([est(0, 0, 0.9, 0.01, "unsafe"), est(0, 1, 0.1, 0.01, "safe"),
                         est(0, 2, 0.5, 0.2, holdout=True), est(0, 3, 0.5, 0.2, "predicted_uncertain")], 0.5)
    assert s[(0, 0)] == s[(0, 1)] == s[(0, 2)] == -math.inf and math.isfinite(s[(0, 3)])


def test_ties_broken_by_visits_then_cell():
    scores = {(1, 1): 0.3, (0, 2): 0.3, (0, 1): 0.3, (2, 2): -math.inf}
    assert [p.key for p in choose(scores, 3, {(0, 1): 2})] == [(0, 2), (1, 1), (0, 1)]
    assert [p.key for p in choose(scores, 5, {})] == [(0, 1), (0, 2), (1, 1)]   # finite only


def test_explore_least_visited_and_seeded():
    cands = [point(p, t) for p in range(3) for t in range(3)]
    visits = {c.key: 1 for c in cands}
    visits[(2, 2)] = 0
    a = explore(cands, 2, visits, random.Random(5))
    assert a[0].key == (2, 2)
    assert [p.key for p in a] == [p.key for p in explore(cands, 2, visits, random.Random(5))]
