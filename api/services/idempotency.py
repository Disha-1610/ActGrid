"""Idempotent writes and explicit unknown outcomes (WAW §3.1, §5; gap analysis G10).

A write may carry an idempotency key (HTTP header Idempotency-Key, or the idempotency_key
argument of an MCP tool). For one key:

  first request              marker written as "in_progress", the write performed, the result stored
                             as "done"; the response says outcome "done"
  repeat, same body          stored result returned with outcome "replayed"; nothing performed again
  repeat, different body     KeyReused (HTTP 409): a key names exactly one write
  repeat while in progress,  OutcomeUnknown (HTTP 409, outcome "unknown"): the earlier attempt may or
  or after a crash           may not have taken effect. The caller is told where to check, and the
                             write is NOT retried automatically, so it can never happen twice.

Markers are files under <runs_root>/.api/idempotency/, written atomically, so they survive a
restart; that is what makes an interrupted write visible as "unknown" instead of silently lost.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from engine.experiments.store import atomic_write

_KEY = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")


class KeyReused(Exception):
    pass


class OutcomeUnknown(Exception):
    def __init__(self, key: str, scope: str, check: str):
        super().__init__(f"an earlier request with idempotency key {key!r} for {scope} did not report "
                         f"its outcome; it may or may not have taken effect. Check {check} before "
                         f"deciding whether to try again with a new key.")
        self.key, self.scope, self.check = key, scope, check


def body_digest(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


class Idempotency:
    def __init__(self, root: Path):
        self.dir = Path(root) / ".api" / "idempotency"
        self._lock = threading.Lock()

    def _path(self, scope: str, key: str) -> Path:
        return self.dir / (hashlib.sha256(f"{scope}\n{key}".encode()).hexdigest() + ".json")

    def run(self, scope: str, key: str | None, body: Any, check: str,
            perform: Callable[[], dict]) -> tuple[str, dict]:
        """Returns (outcome, result). outcome is "done" or "replayed"."""
        if key is None:
            return "done", perform()
        if not _KEY.match(key):
            raise ValueError("idempotency key must be 8-128 characters of letters, digits, '_', '.', ':' or '-'")
        digest = body_digest(body)
        path = self._path(scope, key)
        with self._lock:
            if path.exists():
                marker = json.loads(path.read_text(encoding="utf-8"))
                if marker["body_sha256"] != digest:
                    raise KeyReused(f"idempotency key {key!r} was already used for a different {scope} request")
                if marker["state"] == "done":
                    return "replayed", marker["result"]
                raise OutcomeUnknown(key, scope, marker.get("check") or check)
            atomic_write(path, json.dumps({"state": "in_progress", "scope": scope, "body_sha256": digest,
                                           "check": check, "at": datetime.now(timezone.utc).isoformat()}))
        try:
            result = perform()
        except (ValueError, PermissionError, LookupError, FileNotFoundError):
            # Refusals raised before any effect (validation, permission, invalid transition, not
            # found) are known outcomes: the key is released for a corrected retry. Any OTHER
            # exception leaves the marker "in_progress", so a retry reports "unknown" (above).
            path.unlink(missing_ok=True)
            raise
        atomic_write(path, json.dumps({"state": "done", "scope": scope, "body_sha256": digest, "check": check,
                                       "result": result, "at": datetime.now(timezone.utc).isoformat()}))
        return "done", result
