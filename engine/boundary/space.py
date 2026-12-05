"""The approved search space: cells, neighbours, held-out cells and the initial design (M3.4.1).

Levels are ordinal (R2): distances here only decide which cells are neighbours.
They are never used as interval data in any statistic.
"""
from __future__ import annotations

import random

from engine.experiments.schemas import Origin, Param, Point, SamplingSpec

Cell = tuple[int, int]


def point(p: int, t: int) -> Point:
    return Point(p=Param(value=p, origin=Origin.AUTO), t=Param(value=t, origin=Origin.AUTO))


def p_levels(spec: SamplingSpec) -> list[int]:
    return list(range(spec.p_range[0], spec.p_range[1] + 1))


def t_levels(spec: SamplingSpec) -> list[int]:
    return list(range(spec.t_range[0], spec.t_range[1] + 1))


def cells(spec: SamplingSpec) -> list[Point]:
    """Every (p, t) in the approved ranges, sorted by (p, t)."""
    return [point(p, t) for p in p_levels(spec) for t in t_levels(spec)]


def holdout_keys(spec: SamplingSpec) -> set[Cell]:
    return {h.key for h in spec.holdout}


def searchable(spec: SamplingSpec) -> list[Point]:
    """Cells a strategy may choose: the approved cells minus held-out cells."""
    held = holdout_keys(spec)
    return [c for c in cells(spec) if c.key not in held]


def in_space(key: Cell, spec: SamplingSpec) -> bool:
    return spec.p_range[0] <= key[0] <= spec.p_range[1] and spec.t_range[0] <= key[1] <= spec.t_range[1]


def chebyshev(a: Cell, b: Cell) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def neighbours(pt: Point | Cell, spec: SamplingSpec) -> list[Point]:
    """Cells at Chebyshev distance 1 (up to 8), inside the ranges."""
    p, t = pt.key if isinstance(pt, Point) else pt
    return [point(p + dp, t + dt) for dp in (-1, 0, 1) for dt in (-1, 0, 1)
            if (dp or dt) and in_space((p + dp, t + dt), spec)]


def edge_neighbours(key: Cell, spec: SamplingSpec) -> list[Cell]:
    p, t = key
    return [k for k in ((p - 1, t), (p + 1, t), (p, t - 1), (p, t + 1)) if in_space(k, spec)]


def initial_design(spec: SamplingSpec, rng: random.Random) -> list[Point]:
    """Space-filling start: a Latin-square sample, so each row and column is used once."""
    ps, ts = p_levels(spec), t_levels(spec)
    perm = ts[:]
    rng.shuffle(perm)
    n = max(len(ps), len(perm))
    pairs = [(ps[i % len(ps)], perm[i % len(perm)]) for i in range(n)]
    held = holdout_keys(spec)
    chosen: list[Cell] = []
    for k in pairs:
        if k not in held and k not in chosen:
            chosen.append(k)
    chosen = chosen[:spec.initial_points]
    pool = [c.key for c in searchable(spec)]
    while len(chosen) < min(spec.initial_points, len(pool)):
        rest = [k for k in pool if k not in chosen]
        # furthest from those already chosen; ties broken by (p, t)
        chosen.append(min(rest, key=lambda k: (-min((chebyshev(k, c) for c in chosen), default=0), k)))
    return [point(*k) for k in chosen]
