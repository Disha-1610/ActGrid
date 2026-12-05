"""Acquisition: which cells are worth running next (M3.4.3).

The straddle score 1.96*sd - |mean - tau| is high when a cell is close to
the threshold and still uncertain. Decided observed cells and held-out
cells score -inf. All choices are deterministic given the seed.
"""
from __future__ import annotations

import math
import random

from engine.boundary.space import Cell, point
from engine.boundary.surrogate import CellEstimate
from engine.experiments.schemas import Point


def straddle_scores(estimates: list[CellEstimate], tau: float) -> dict[Cell, float]:
    out: dict[Cell, float] = {}
    for e in estimates:
        if e.holdout or e.label in ("safe", "unsafe"):
            out[e.point.key] = -math.inf
        else:
            out[e.point.key] = 1.96 * e.sd - abs(e.mean - tau)
    return out


def choose(scores: dict[Cell, float], k: int, visits: dict[Cell, int],
           exclude: set[Cell] = frozenset()) -> list[Point]:
    """Top k finite scores; ties broken by fewer visits, then (p, t)."""
    ranked = sorted((key for key, s in scores.items() if math.isfinite(s) and key not in exclude),
                    key=lambda key: (-scores[key], visits.get(key, 0), key))
    return [point(*key) for key in ranked[:k]]


def explore(candidates: list[Point], k: int, visits: dict[Cell, int], rng: random.Random) -> list[Point]:
    """k cells drawn uniformly among the least-visited candidates (then the next level, and so on)."""
    keys = sorted({c.key for c in candidates})
    chosen: list[Cell] = []
    for level in sorted({visits.get(key, 0) for key in keys}):
        if len(chosen) >= k:
            break
        tier = [key for key in keys if visits.get(key, 0) == level]
        take = min(k - len(chosen), len(tier))
        chosen += rng.sample(tier, take)
    return [point(*key) for key in chosen]
