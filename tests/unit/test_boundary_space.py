import random

from engine.boundary.space import cells, initial_design, neighbours, point, searchable
from tests.unit.synthetic import spec


def test_initial_design_uses_each_level_once():
    d = initial_design(spec(), random.Random(3))
    assert len(d) == 5
    assert sorted(p.p.value for p in d) == [0, 1, 2, 3, 4]
    assert sorted(p.t.value for p in d) == [0, 1, 2, 3, 4]


def test_initial_design_seeded():
    a = [p.key for p in initial_design(spec(), random.Random(3))]
    b = [p.key for p in initial_design(spec(), random.Random(3))]
    c = [p.key for p in initial_design(spec(), random.Random(4))]
    assert a == b and a != c


def test_initial_design_never_returns_holdout():
    for seed in range(30):
        d = initial_design(spec(holdout=(point(2, 2), point(0, 0), point(4, 4))), random.Random(seed))
        assert len(d) == 5 and not {p.key for p in d} & {(2, 2), (0, 0), (4, 4)}


def test_initial_design_fills_when_ranges_differ():
    s = spec(p_range=(1, 3), t_range=(0, 4), initial_points=5)
    d = initial_design(s, random.Random(1))
    assert len(d) == 5 and len({p.key for p in d}) == 5
    assert all(1 <= p.p.value <= 3 for p in d)


def test_neighbours():
    assert len(neighbours(point(0, 0), spec())) == 3
    assert len(neighbours(point(2, 2), spec())) == 8
    assert len(neighbours(point(0, 2), spec())) == 5


def test_cells_and_searchable():
    s = spec(holdout=(point(1, 1),))
    assert len(cells(s)) == 25 and len(searchable(s)) == 24
    assert all(c.p.origin.value == "auto" for c in cells(s))
