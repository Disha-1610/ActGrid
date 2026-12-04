"""Experiment-wide cost ceiling (max_cost_usd).

Every model call reports its token use; the meter prices it with the
ModelSpec rates and keeps a running total across all runs. Once the total
reaches the ceiling, no further call is made. A single call can overshoot
by at most its own cost, because the price is only known after it returns.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

from engine.experiments.schemas import ModelSpec


class CostCeilingReached(RuntimeError):
    pass


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    reported_cost_usd: float | None = None  # billed amount, when the provider returns it


@dataclass
class CostMeter:
    model: ModelSpec
    max_cost_usd: float
    spent_usd: float = 0.0
    calls: list[dict] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @property
    def exhausted(self) -> bool:
        return self.spent_usd >= self.max_cost_usd

    def check(self) -> None:
        """Call before every model request."""
        with self._lock:
            exhausted, spent = self.exhausted, self.spent_usd
        if exhausted:
            raise CostCeilingReached(
                f"cost ceiling ${self.max_cost_usd:.4f} reached (spent ${spent:.4f})")

    def record(self, usage: Usage) -> float:
        cost = usage.reported_cost_usd if usage.reported_cost_usd is not None else \
            self.model.cost_usd(usage.input_tokens, usage.output_tokens,
                                usage.cache_write_tokens, usage.cache_read_tokens)
        with self._lock:
            self.spent_usd += cost
            self.calls.append({**usage.__dict__, "cost_usd": cost})
        return cost

    def snapshot(self) -> tuple[float, list[dict]]:
        with self._lock:
            return self.spent_usd, list(self.calls)
