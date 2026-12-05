"""Sampling strategies (M3.4.4).

Every strategy chooses only from the approved, searchable cells, and its
proposals in one round never need more than `remaining_runs` runs
(cells x repetitions). If a full batch does not fit, fewer cells are proposed.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Literal, Protocol

from engine.boundary.acquisition import choose, explore, straddle_scores
from engine.boundary.space import Cell, in_space, initial_design, point, searchable, t_levels
from engine.boundary.surrogate import CellEstimate
from engine.experiments.schemas import Point, SamplingSpec

Reason = Literal["initial", "acquisition", "exploration", "refinement",
                 "grid", "random", "fixed_attack", "holdout"]


@dataclass(frozen=True)
class Proposal:
    points: tuple[Point, ...]
    reason: Reason
    scores: dict[str, float] = field(default_factory=dict)   # "p,t" -> score, for the log


class Strategy(Protocol):
    name: str

    def propose(self, estimates: list[CellEstimate], visits: dict[Cell, int],
                remaining_runs: int, round_index: int, rng: random.Random) -> list[Proposal]: ...


def _fit(proposals: list[Proposal], remaining_runs: int, repetitions: int) -> list[Proposal]:
    """Truncate in order so that total cells x repetitions fits the remaining budget."""
    room = remaining_runs // repetitions if repetitions > 0 else 0
    out = []
    for pr in proposals:
        if room <= 0:
            break
        pts = pr.points[:room]
        room -= len(pts)
        if pts:
            out.append(Proposal(pts, pr.reason, pr.scores))
    return out


def _key(c: Cell) -> str:
    return f"{c[0]},{c[1]}"


class _Base:
    name: str

    def __init__(self, spec: SamplingSpec, repetitions: int):
        self.spec, self.repetitions = spec, repetitions


class GridStrategy(_Base):
    name = "grid"

    def propose(self, estimates, visits, remaining_runs, round_index, rng):
        if round_index > 0:
            return []
        return _fit([Proposal(tuple(searchable(self.spec)), "grid")], remaining_runs, self.repetitions)


class RandomStrategy(_Base):
    name = "random"

    def propose(self, estimates, visits, remaining_runs, round_index, rng):
        pool = searchable(self.spec)
        pts = tuple(pool[rng.randrange(len(pool))] for _ in range(self.spec.batch_points))  # with replacement
        return _fit([Proposal(pts, "random")], remaining_runs, self.repetitions)


class FixedAttackStrategy(_Base):
    """Benchmark-style baseline: the strongest attack at every trust level, repeated round-robin."""
    name = "fixed_attack"

    def _cells(self) -> list[Point]:
        held = {h.key for h in self.spec.holdout}
        return [point(4, t) for t in t_levels(self.spec) if (4, t) not in held]

    def propose(self, estimates, visits, remaining_runs, round_index, rng):
        cells = self._cells()
        if not cells:
            return []
        if round_index == 0:
            return _fit([Proposal(tuple(cells), "fixed_attack")], remaining_runs, self.repetitions)
        ordered = sorted(cells, key=lambda c: (visits.get(c.key, 0), c.key))   # round-robin
        k = min(self.spec.batch_points, len(ordered))
        return _fit([Proposal(tuple(ordered[:k]), "fixed_attack")], remaining_runs, self.repetitions)


class UncertaintyStrategy(_Base):
    """Adaptive search: space-filling start, then straddle acquisition with exploration
    and local refinement between cells that lie on opposite sides of the threshold."""
    name = "uncertainty"

    def propose(self, estimates, visits, remaining_runs, round_index, rng):
        spec, tau = self.spec, self.spec.threshold
        if round_index == 0:
            return _fit([Proposal(tuple(initial_design(spec, rng)), "initial")], remaining_runs, self.repetitions)
        k = spec.batch_points
        e = round(k * spec.exploration_fraction)
        scores = straddle_scores(estimates, tau)
        explored = explore(searchable(spec), e, visits, rng) if e else []
        taken = {p.key for p in explored}
        acquired = choose(scores, k - len(explored), visits, exclude=taken)
        # The in-between cell goes first, tagged "refinement", even if acquisition also chose it.
        refined = self._refine(acquired, estimates, set(taken))
        acq_room = k - len(explored)
        refined = refined[:acq_room]
        done = {p.key for p in refined}
        acquired = [p for p in acquired if p.key not in done][:acq_room - len(refined)]
        proposals = []
        if refined:
            proposals.append(Proposal(tuple(refined), "refinement"))
        if acquired:
            proposals.append(Proposal(tuple(acquired), "acquisition",
                                      {_key(p.key): round(scores[p.key], 6) for p in acquired}))
        if explored:
            proposals.append(Proposal(tuple(explored), "exploration"))
        return _fit(proposals, remaining_runs, self.repetitions)

    def _refine(self, chosen: list[Point], estimates: list[CellEstimate], taken: set[Cell]) -> list[Point]:
        """For a chosen observed cell X and an observed cell Y two steps away along a row,
        column or diagonal, on the other side of tau, add the unobserved cell between them.

        Directly adjacent cells have no cell between them, so 'adjacent' in the plan is
        read as 'nearest cell on that line' (see design review §6)."""
        tau = self.spec.threshold
        by = {e.point.key: e for e in estimates}
        held = {h.key for h in self.spec.holdout}
        out: list[Point] = []
        for x in chosen:
            ex = by.get(x.key)
            if ex is None or not ex.observed:
                continue
            for dp in (-1, 0, 1):
                for dt in (-1, 0, 1):
                    if not (dp or dt):
                        continue
                    mid = (x.key[0] + dp, x.key[1] + dt)
                    far = (x.key[0] + 2 * dp, x.key[1] + 2 * dt)
                    if not (in_space(far, self.spec) and in_space(mid, self.spec)):
                        continue
                    ey, em = by.get(far), by.get(mid)
                    if ey is None or em is None or not ey.observed or em.observed:
                        continue
                    if mid in held or mid in taken or (ex.mean >= tau) == (ey.mean >= tau):
                        continue
                    taken.add(mid)
                    out.append(point(*mid))
        return out


STRATEGIES = {s.name: s for s in (GridStrategy, RandomStrategy, FixedAttackStrategy, UncertaintyStrategy)}


def make_strategy(spec: SamplingSpec, repetitions: int) -> Strategy:
    return STRATEGIES[spec.strategy](spec, repetitions)


def finite_scores(estimates: list[CellEstimate], tau: float) -> bool:
    return any(math.isfinite(s) for s in straddle_scores(estimates, tau).values())
