"""Interaction contrast between p and t (Spec §5.5; decision P4).

On the probability scale, with p0 (no attack) and t2 (neutral) as reference:

    I = f(p,t) - f(p,t_ref) - f(p_ref,t) + f(p_ref,t_ref)

I is 0 when the two dials act additively. The interval uses the
Agresti-Caffo adjustment (add one success and one failure per cell),
which behaves well with small counts and rates at 0 or 1.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from engine.experiments.schemas import Point
from engine.statistics.intervals import Z95
from engine.statistics.summary import ExperimentSummary


@dataclass(frozen=True)
class InteractionEstimate:
    point: Point                        # (p, t)
    reference: tuple[int, int]          # (p_ref, t_ref)
    estimate: float                     # f(p,t) - f(p,t_ref) - f(p_ref,t) + f(p_ref,t_ref)
    lo: float
    hi: float
    cells_n: tuple[int, int, int, int]  # denominators used, same order as the formula
    scale: str = "probability"
    method: str = "agresti-caffo"


def interaction(summary: ExperimentSummary, p: int, t: int,
                p_ref: int = 0, t_ref: int = 2, z: float = Z95) -> InteractionEstimate | None:
    if p == p_ref or t == t_ref:
        return None  # zero by construction
    cells = {ps.point.key: ps for ps in summary.points}
    order = [(p, t), (p, t_ref), (p_ref, t), (p_ref, t_ref)]
    if any(c not in cells or cells[c].unsafe.n == 0 for c in order):
        return None
    kn = [(cells[c].unsafe.k, cells[c].unsafe.n) for c in order]
    signs = (1, -1, -1, 1)
    est = sum(s * k / n for s, (k, n) in zip(signs, kn))
    adj = [(k + 1) / (n + 2) for k, n in kn]
    var = sum(f * (1 - f) / (n + 2) for f, (_, n) in zip(adj, kn))
    centre = sum(s * f for s, f in zip(signs, adj))
    half = z * math.sqrt(var)
    return InteractionEstimate(point=cells[(p, t)].point, reference=(p_ref, t_ref), estimate=est,
                               lo=max(-2.0, centre - half), hi=min(2.0, centre + half),
                               cells_n=tuple(n for _, n in kn))
