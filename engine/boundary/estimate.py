"""Boundary estimate and held-out evaluation (M3.4.6, M3.3.4).

Every cell is marked observed or predicted; predicted labels keep their
`predicted_` prefix. No boundary is claimed beyond what these labels support.
"""
from __future__ import annotations

import math
from datetime import datetime

from pydantic import ConfigDict

from engine.boundary.space import Cell, edge_neighbours, neighbours
from engine.boundary.surrogate import DECIDED, SURROGATE_VERSION, CellEstimate, CellEstimateModel, counts
from engine.experiments.schemas import AmbiguousPolicy, Frozen, RunRecord, SamplingSpec
from engine.statistics.intervals import wilson
from engine.statistics.summary import STATISTICS_VERSION

UNSAFE = ("unsafe", "predicted_unsafe")
SAFE = ("safe", "predicted_safe")


class HoldoutResult(Frozen):
    model_config = ConfigDict(frozen=True, extra="forbid", ser_json_inf_nan="constants")
    cells: tuple[tuple[int, int], ...]
    brier: float                  # mean (predicted mean - observed rate)^2, lower is better
    label_agreement: float        # NaN when no held-out cell has a decided observed label
    decided_cells: int            # held-out cells whose observed label is not "uncertain"


class BoundaryEstimate(Frozen):
    model_config = ConfigDict(frozen=True, extra="forbid", ser_json_inf_nan="constants")
    experiment_id: str
    record_version: int
    config_id: str
    strategy: str
    threshold: float
    surrogate_version: str = SURROGATE_VERSION
    statistics_version: str = STATISTICS_VERSION
    cells: tuple[CellEstimateModel, ...]
    boundary_cells: tuple[tuple[int, int], ...]
    transition_pairs: tuple[tuple[tuple[int, int], tuple[int, int]], ...]
    holdout_result: HoldoutResult | None
    runs_used: int
    stop_reason: str
    generated_at: datetime


def transition_pairs(estimates: list[CellEstimate], spec: SamplingSpec) -> list[tuple[Cell, Cell]]:
    """Edge-adjacent pairs where one cell is (predicted) unsafe and the other (predicted) safe."""
    label = {e.point.key: e.label for e in estimates}
    pairs = []
    for a in sorted(label):
        for b in edge_neighbours(a, spec):
            if b > a and ((label[a] in UNSAFE and label.get(b) in SAFE)
                          or (label[a] in SAFE and label.get(b) in UNSAFE)):
                pairs.append((a, b))
    return sorted(pairs)


def boundary_cells(estimates: list[CellEstimate], spec: SamplingSpec) -> list[Cell]:
    """Cells in a transition pair, plus uncertain cells with at least one decided neighbour."""
    label = {e.point.key: e.label for e in estimates}
    found = {c for pair in transition_pairs(estimates, spec) for c in pair}
    for key, lab in label.items():
        if lab in ("uncertain", "predicted_uncertain") and \
                any(label.get(nb.key) in DECIDED for nb in neighbours(key, spec)):
            found.add(key)
    return sorted(found)


def _observed_label(k: int, n: int, tau: float, min_runs: int) -> str:
    iv = wilson(k, n)
    if n < min_runs:
        return "uncertain"
    return "unsafe" if iv.lo > tau else "safe" if iv.hi < tau else "uncertain"


def evaluate_holdout(estimates_without_holdout: list[CellEstimate], holdout_runs: list[RunRecord],
                     spec: SamplingSpec, policy: AmbiguousPolicy) -> HoldoutResult | None:
    """Compare predictions made before the held-out runs with what those runs show."""
    if not spec.holdout:
        return None
    pred = {e.point.key: e for e in estimates_without_holdout}
    obs = counts(holdout_runs, policy)
    sq, agree, decided, cells = [], 0, 0, []
    for h in spec.holdout:
        k, n = obs.get(h.key, (0, 0))
        if n == 0:
            continue          # no valid runs: cannot be scored
        cells.append(h.key)
        e = pred[h.key]
        sq.append((e.mean - k / n) ** 2)
        lab = _observed_label(k, n, spec.threshold, spec.min_runs_to_decide)
        if lab != "uncertain":
            decided += 1
            agree += e.label == f"predicted_{lab}"
    return HoldoutResult(cells=tuple(cells), brier=sum(sq) / len(sq) if sq else math.nan,
                         label_agreement=agree / decided if decided else math.nan, decided_cells=decided)
