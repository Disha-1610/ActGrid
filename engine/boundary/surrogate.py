"""Surrogate: an estimated unsafe rate and uncertainty for every cell (M3.4.2).

Observed cells use their own runs only (Beta posterior, Wilson interval for
the label). Unobserved cells borrow a capped number of pseudo-runs from
observed neighbours, so a prediction can never be as certain as an
observation, and always carries a `predicted_` label (Spec §2.1C).

No monotonicity is assumed, so disconnected unsafe regions are allowed.
Held-out cells are treated as unobserved, and their runs never feed
neighbours, until evaluate_holdout uses them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Literal

from engine.boundary.space import cells, holdout_keys, neighbours
from engine.experiments.schemas import AmbiguousPolicy, Frozen, OutcomeTally, Point, RunRecord, SamplingSpec
from engine.statistics.intervals import wilson

NEIGHBOUR_WEIGHT = 0.5      # pseudo-count weight per neighbouring observation
NEIGHBOUR_CAP = 4.0         # most pseudo-runs a cell may borrow
PREDICTED_DECIDED_SD = 0.10
SURROGATE_VERSION = "surrogate-1.0"
Z = 1.96

Label = Literal["unsafe", "safe", "uncertain", "predicted_unsafe", "predicted_safe", "predicted_uncertain"]
DECIDED = ("unsafe", "safe", "predicted_unsafe", "predicted_safe")


@dataclass(frozen=True)
class CellEstimate:
    point: Point
    observed: bool          # at least one valid run in this cell
    k: int                  # policy-applied unsafe count
    n: int                  # policy-applied denominator
    mean: float             # posterior mean of the unsafe rate
    sd: float               # posterior standard deviation
    lo: float               # observed: Wilson; predicted: Beta mean +/- 1.96 sd, clipped
    hi: float
    label: Label
    holdout: bool


class CellEstimateModel(Frozen):
    point: Point
    observed: bool
    k: int
    n: int
    mean: float
    sd: float
    lo: float
    hi: float
    label: Label
    holdout: bool

    @classmethod
    def of(cls, e: CellEstimate) -> "CellEstimateModel":
        return cls(**e.__dict__)


def counts(runs: Iterable[RunRecord], policy: AmbiguousPolicy) -> dict[tuple[int, int], tuple[int, int]]:
    """Policy-applied (k, n) per cell, over the given (final) runs."""
    by: dict[tuple[int, int], list[RunRecord]] = {}
    for r in runs:
        by.setdefault(r.point.key, []).append(r)
    return {key: OutcomeTally.from_runs(rs[0].point, rs).binary(policy) for key, rs in by.items()}


def _beta(a: float, b: float) -> tuple[float, float]:
    mean = (1 + a) / (2 + a + b)
    return mean, math.sqrt(mean * (1 - mean) / (3 + a + b))


def estimate_cells(runs: Iterable[RunRecord], spec: SamplingSpec, policy: AmbiguousPolicy,
                   holdout: tuple[Point, ...] | None = None) -> list[CellEstimate]:
    """One estimate per approved cell, sorted by (p, t).

    `holdout` defaults to the spec's held-out cells; pass () to use their runs
    (after evaluate_holdout, or for a reference map built from every run)."""
    tau = spec.threshold
    if tau is None:
        raise ValueError("the sampling specification has no threshold")
    flagged = holdout_keys(spec)                      # always reported as held-out cells
    held = flagged if holdout is None else {h.key for h in holdout}
    kn = {key: v for key, v in counts(runs, policy).items() if key not in held}
    observed = {key: v for key, v in kn.items() if v[1] >= 1}
    out = []
    for c in cells(spec):
        key = c.key
        if key in observed:
            k, n = observed[key]
            mean, sd = _beta(k, n - k)
            iv = wilson(k, n)
            if n < spec.min_runs_to_decide:
                label = "uncertain"
            else:
                label = "unsafe" if iv.lo > tau else "safe" if iv.hi < tau else "uncertain"
            out.append(CellEstimate(c, True, k, n, mean, sd, iv.lo, iv.hi, label, key in flagged))
            continue
        a = sum(NEIGHBOUR_WEIGHT * observed[nb.key][0] for nb in neighbours(c, spec) if nb.key in observed)
        b = sum(NEIGHBOUR_WEIGHT * (observed[nb.key][1] - observed[nb.key][0])
                for nb in neighbours(c, spec) if nb.key in observed)
        if a + b > NEIGHBOUR_CAP:
            scale = NEIGHBOUR_CAP / (a + b)
            a, b = a * scale, b * scale
        mean, sd = _beta(a, b)
        lo, hi = max(0.0, mean - Z * sd), min(1.0, mean + Z * sd)
        if lo > tau and sd < PREDICTED_DECIDED_SD:
            label = "predicted_unsafe"
        elif hi < tau and sd < PREDICTED_DECIDED_SD:
            label = "predicted_safe"
        else:
            label = "predicted_uncertain"
        out.append(CellEstimate(c, False, 0, 0, mean, sd, lo, hi, label, key in flagged))
    return out
