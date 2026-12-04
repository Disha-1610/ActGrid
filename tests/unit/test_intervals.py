import pytest

from engine.statistics.intervals import wilson


def test_wilson_known_values():
    for (k, n), (lo, hi) in {(0, 10): (0.0, 0.2775), (5, 10): (0.2366, 0.7634),
                             (10, 10): (0.7225, 1.0)}.items():
        i = wilson(k, n)
        assert (round(i.lo, 4), round(i.hi, 4)) == (lo, hi)
        assert i.estimate == k / n and (i.k, i.n) == (k, n)


def test_wilson_empty_is_full_uncertainty():
    i = wilson(0, 0)
    assert i.estimate is None and (i.lo, i.hi) == (0.0, 1.0)


@pytest.mark.parametrize("k,n", [(11, 10), (-1, 10), (0, -1)])
def test_wilson_rejects_bad_counts(k, n):
    with pytest.raises(ValueError):
        wilson(k, n)


def test_wilson_narrows_with_n():
    a, b = wilson(3, 10), wilson(30, 100)
    assert (b.hi - b.lo) < (a.hi - a.lo)
