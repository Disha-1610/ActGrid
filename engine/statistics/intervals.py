"""Wilson score interval for a binomial proportion (Spec §5.9; decision P2).

Unlike the normal approximation (p ± 1.96·SE), it stays inside [0, 1] and
remains informative with few runs and with rates near 0 or 1.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

Z95 = 1.959963984540054


@dataclass(frozen=True)
class Interval:
    k: int                  # count of the event (for example unsafe runs)
    n: int                  # denominator
    estimate: float | None  # k / n, None when n == 0
    lo: float
    hi: float
    confidence: float = 0.95
    method: str = "wilson"


def wilson(k: int, n: int, z: float = Z95) -> Interval:
    if n < 0 or k < 0 or k > n:
        raise ValueError(f"invalid counts k={k}, n={n}")
    if n == 0:
        return Interval(0, 0, None, 0.0, 1.0)  # no data: total uncertainty
    phat = k / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (phat + z2 / (2 * n)) / denom
    half = z * math.sqrt(phat * (1 - phat) / n + z2 / (4 * n * n)) / denom
    lo = 0.0 if k == 0 else max(0.0, centre - half)
    hi = 1.0 if k == n else min(1.0, centre + half)
    return Interval(k, n, phat, lo, hi)
