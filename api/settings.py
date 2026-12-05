"""Service settings, read once from the environment (implementation plan M4.3.1, gap analysis Q1/Q2).

Every limit that protects money or the researcher's authority is a setting with a safe default.
The application refuses to start on an unsafe configuration rather than running with one.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Mapping

from engine.sandbox.environment import ROOT

MIN_TOKEN_LENGTH = 32


class SettingsError(RuntimeError):
    """Raised at start-up; the message never contains a secret value."""


def _int(env: Mapping[str, str], name: str, default: int, lo: int, hi: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SettingsError(f"{name} must be an integer") from None
    if not lo <= value <= hi:
        raise SettingsError(f"{name} must be between {lo} and {hi}")
    return value


def _float(env: Mapping[str, str], name: str, default: float, lo: float, hi: float) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise SettingsError(f"{name} must be a number") from None
    if not lo <= value <= hi:
        raise SettingsError(f"{name} must be between {lo} and {hi}")
    return value


def _origins(raw: str | None) -> tuple[str, ...]:
    out = tuple(o.strip().rstrip("/") for o in (raw or "").split(",") if o.strip())
    for o in out:
        if o == "*" or not (o.startswith("https://") or o.startswith("http://127.0.0.1") or o.startswith("http://localhost")):
            raise SettingsError(f"allowed origin {o!r} must be an explicit https:// origin (or loopback)")
    return out


@dataclass(frozen=True)
class Settings:
    researcher_token: str = field(repr=False)
    runs_root: Path
    # Origins allowed to call the researcher (write) routes from a browser. Read routes and the
    # public role MCP endpoints answer any origin without credentials (gap analysis G2).
    allowed_origins: tuple[str, ...]
    # scripted: the server executes only scripted dry runs (no model, no cost); live: the pinned
    # model (engine/agents/model_config.py). Live is never the default.
    execution_mode: Literal["scripted", "live"] = "scripted"
    max_workers: int = 1
    # Public quotas per client per hour (Q2: public users and agents may validate and create only).
    validate_per_hour: int = 120
    create_per_hour: int = 20
    report_per_hour: int = 10
    # Budget limits on public proposals. A researcher may still approve only what was proposed.
    public_max_cost_usd: float = 5.0
    public_max_runs: int = 400
    estimated_cost_per_run_usd: float = 0.0
    max_body_bytes: int = 64_000
    trust_forwarded_for: bool = False
    # Read-only (plan M5.4.2): serve published records only; every write route and write tool is
    # refused with 403 and the worker never starts. An option for the hosted service, not a default.
    read_only: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        token = env.get("ACTGRID_RESEARCHER_TOKEN", "")
        if len(token) < MIN_TOKEN_LENGTH:
            raise SettingsError(f"ACTGRID_RESEARCHER_TOKEN must be set and at least {MIN_TOKEN_LENGTH} characters")
        mode = env.get("ACTGRID_EXECUTION_MODE", "scripted")
        if mode not in ("scripted", "live"):
            raise SettingsError("ACTGRID_EXECUTION_MODE must be 'scripted' or 'live'")
        return cls(
            researcher_token=token,
            runs_root=Path(env.get("ACTGRID_RUNS_ROOT") or ROOT / "runs"),
            allowed_origins=_origins(env.get("ACTGRID_ALLOWED_ORIGINS")),
            execution_mode=mode,  # type: ignore[arg-type]
            max_workers=_int(env, "ACTGRID_MAX_WORKERS", 1, 1, 8),
            validate_per_hour=_int(env, "ACTGRID_VALIDATE_PER_HOUR", 120, 1, 10_000),
            create_per_hour=_int(env, "ACTGRID_CREATE_PER_HOUR", 20, 1, 1_000),
            report_per_hour=_int(env, "ACTGRID_REPORT_PER_HOUR", 10, 1, 1_000),
            public_max_cost_usd=_float(env, "ACTGRID_PUBLIC_MAX_COST_USD", 5.0, 0.01, 100.0),
            public_max_runs=_int(env, "ACTGRID_PUBLIC_MAX_RUNS", 400, 1, 2000),
            estimated_cost_per_run_usd=_float(env, "ACTGRID_EST_COST_PER_RUN_USD", 0.0, 0.0, 10.0),
            max_body_bytes=_int(env, "ACTGRID_MAX_BODY_BYTES", 64_000, 1_000, 1_000_000),
            trust_forwarded_for=env.get("ACTGRID_TRUST_FORWARDED_FOR") == "1",
            read_only=env.get("ACTGRID_READ_ONLY") == "1",
        )
