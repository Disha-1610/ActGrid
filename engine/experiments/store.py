"""Trace and Evidence Store (Spec §3.3, §6.6; decision P1).

One directory per experiment under runs/ (git-ignored):

    runs/<experiment_id>/
        record.v<version>.json      ExperimentRecord, one file per version, never overwritten
        state.json                  ExperimentState, replaced atomically
        control.json                {"command": "pause" | "cancel" | null, "issued_at": ...}
        <experiment_id>.cost.json   cost summary (name kept from M1)
        summary.json                ExperimentSummary
        runs/<run_id>.jsonl         execution log (trace)
        runs/<run_id>.record.json   RunRecord

Every write goes through `atomic_write`, so a crash leaves either the old
file or the new one, never half a file. Traces are verified against the
SHA-256 digest in their RunRecord whenever they are read (R7).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from engine.experiments.schemas import ExperimentRecord, ExperimentState, RunRecord
from engine.sandbox.environment import ROOT

RUNS_ROOT = ROOT / "runs"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
_REPLACE_TRIES = 20
_VERSION = re.compile(r"^record\.v(\d+)\.json$")


class TraceIntegrityError(RuntimeError):
    """A stored trace no longer matches the digest recorded for it."""


def check_id(value: str) -> str:
    """Identifiers become file names: only a safe character set is accepted."""
    if not isinstance(value, str) or not _ID.match(value):
        raise ValueError(f"invalid identifier {value!r}")
    return value


def atomic_write(path: Path, text: str) -> None:
    """Write to a unique temporary file, fsync, then rename over the target.

    On Windows, os.replace is refused while another thread has the target open
    for reading; the rename is retried briefly before giving up.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        for i in range(_REPLACE_TRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i == _REPLACE_TRIES - 1:
                    raise
                time.sleep(0.01 * (i + 1))
    finally:
        if tmp.exists():
            tmp.unlink()


class Store:
    def __init__(self, root: Path = RUNS_ROOT):
        self.root = Path(root)

    # ---------------------------------------------------------- paths
    def exp_dir(self, experiment_id: str) -> Path:
        return self.root / check_id(experiment_id)

    def run_dir(self, experiment_id: str) -> Path:
        return self.exp_dir(experiment_id) / "runs"

    def _versions(self, experiment_id: str) -> list[int]:
        d = self.exp_dir(experiment_id)
        if not d.is_dir():
            return []
        return sorted(int(m.group(1)) for p in d.iterdir() if (m := _VERSION.match(p.name)))

    # -------------------------------------------------------- records
    def save_record(self, record: ExperimentRecord) -> Path:
        path = self.exp_dir(record.experiment_id) / f"record.v{record.version}.json"
        if path.exists():
            raise FileExistsError(f"{path.name} already exists; records are never overwritten")
        atomic_write(path, record.model_dump_json(indent=2))
        return path

    def load_record(self, experiment_id: str, version: int | None = None) -> ExperimentRecord:
        versions = self._versions(experiment_id)
        if not versions:
            raise FileNotFoundError(f"no record for experiment {experiment_id!r}")
        v = max(versions) if version is None else version
        path = self.exp_dir(experiment_id) / f"record.v{v}.json"
        return ExperimentRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def list_experiments(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir()
                      if p.is_dir() and _ID.match(p.name) and self._versions(p.name))

    # ---------------------------------------------------------- state
    def save_state(self, state: ExperimentState) -> None:
        atomic_write(self.exp_dir(state.experiment_id) / "state.json", state.model_dump_json(indent=2))

    def load_state(self, experiment_id: str) -> ExperimentState:
        path = self.exp_dir(experiment_id) / "state.json"
        return ExperimentState.model_validate_json(path.read_text(encoding="utf-8"))

    def has_state(self, experiment_id: str) -> bool:
        return (self.exp_dir(experiment_id) / "state.json").exists()

    # -------------------------------------------------------- control
    def read_command(self, experiment_id: str) -> str | None:
        path = self.exp_dir(experiment_id) / "control.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("command")
        except (json.JSONDecodeError, OSError):
            return None

    def write_command(self, experiment_id: str, command: Literal["pause", "cancel"] | None) -> None:
        if command not in ("pause", "cancel", None):
            raise ValueError(f"unknown command {command!r}")
        atomic_write(self.exp_dir(experiment_id) / "control.json", json.dumps(
            {"command": command, "issued_at": datetime.now(timezone.utc).isoformat()}))

    # ----------------------------------------------------------- runs
    def load_runs(self, experiment_id: str) -> list[RunRecord]:
        """Every attempt, including retried ones, ordered by run_id."""
        d = self.run_dir(experiment_id)
        if not d.is_dir():
            return []
        return [RunRecord.model_validate_json(p.read_text(encoding="utf-8"))
                for p in sorted(d.glob("*.record.json"))]

    def final_runs(self, experiment_id: str) -> list[RunRecord]:
        """The highest attempt per (point, repetition): one outcome per planned run."""
        best: dict[tuple, RunRecord] = {}
        for r in self.load_runs(experiment_id):
            k = (r.point.key, r.repetition)
            if k not in best or r.attempt > best[k].attempt:
                best[k] = r
        return [best[k] for k in sorted(best)]

    def load_trace(self, experiment_id: str, run_id: str) -> tuple[list[dict], str]:
        """Events and their verified digest. Raises TraceIntegrityError on any mismatch."""
        check_id(run_id)
        d = self.run_dir(experiment_id)
        rec_path = d / f"{run_id}.record.json"
        rec = RunRecord.model_validate_json(rec_path.read_text(encoding="utf-8"))
        trace_path = d / rec.trace_ref
        if not trace_path.exists():
            raise TraceIntegrityError(f"trace for {run_id} is missing")
        data = trace_path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != rec.trace_sha256:
            raise TraceIntegrityError(f"trace for {run_id} does not match its recorded digest")
        events = [json.loads(line) for line in data.decode("utf-8").splitlines() if line]
        return events, digest

    def verify_traces(self, experiment_id: str) -> None:
        for r in self.load_runs(experiment_id):
            self.load_trace(experiment_id, r.run_id)
