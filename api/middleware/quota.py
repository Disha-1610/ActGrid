"""Per-client sliding-window quotas for public routes and tools (implementation plan M4.4.2).

The key is the client address. X-Forwarded-For is used only when ACTGRID_TRUST_FORWARDED_FOR=1
(behind the host's proxy); otherwise a client could choose its own key. Researcher requests are
exempt. Exceeding a quota raises QuotaExceeded, which the HTTP layer turns into 429 with
Retry-After and the MCP layer into a tool error.
"""
from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque


class QuotaExceeded(Exception):
    def __init__(self, name: str, retry_after: int):
        super().__init__(f"quota '{name}' exceeded; retry after {retry_after} s")
        self.name = name
        self.retry_after = retry_after


class Quotas:
    WINDOW = 3600.0

    def __init__(self, clock=time.monotonic):
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._clock = clock

    def hit(self, name: str, client: str, limit: int) -> None:
        now = self._clock()
        with self._lock:
            q = self._hits[(name, client)]
            while q and q[0] <= now - self.WINDOW:
                q.popleft()
            if len(q) >= limit:
                raise QuotaExceeded(name, max(1, math.ceil(q[0] + self.WINDOW - now)))
            q.append(now)


def client_key(host: str | None, forwarded_for: str | None, trust_forwarded: bool) -> str:
    if trust_forwarded and forwarded_for:
        return forwarded_for.split(",")[0].strip() or (host or "unknown")
    return host or "unknown"
