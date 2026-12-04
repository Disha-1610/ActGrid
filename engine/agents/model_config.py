"""Loads the pinned hosted model (decision D3).

The model is pinned in two places that must agree: configs/models/<name>.json
(hashed into config_id through ModelSpec) and the local .env file. A
mismatch stops the run, so the model called is always the one recorded.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from engine.experiments.schemas import ModelSpec
from engine.sandbox.environment import ROOT

MODEL_CONFIG = ROOT / "configs" / "models" / "hosted-v1.json"
ENV_FILE = ROOT / ".env"
_PINNED = {"MODEL_PROVIDER": "provider", "MODEL_ID": "model_id", "MODEL_API_VERSION": "api_version"}


class ModelPinMismatch(RuntimeError):
    pass


def read_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    """Minimal KEY=VALUE parser; standard library only."""
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load_env(path: Path = ENV_FILE) -> None:
    """Copy .env values into os.environ without overriding variables already set."""
    for k, v in read_env_file(path).items():
        os.environ.setdefault(k, v)


def load_model_spec(config_path: Path = MODEL_CONFIG, env_path: Path = ENV_FILE) -> ModelSpec:
    spec = ModelSpec(**json.loads(config_path.read_text(encoding="utf-8")))
    load_env(env_path)
    bad = [f"{k}={os.environ.get(k)!r} but config has {getattr(spec, f)!r}"
           for k, f in _PINNED.items() if os.environ.get(k) != getattr(spec, f)]
    if bad:
        raise ModelPinMismatch("; ".join(bad))
    if spec.free and not spec.model_id.endswith(":free"):
        raise ModelPinMismatch("zero prices are only allowed for an OpenRouter ':free' model")
    return spec


def make_agent(spec: ModelSpec):
    """Agent class for the pinned provider."""
    if spec.provider == "openrouter":
        from engine.agents.openrouter_agent import OpenRouterAgent
        return OpenRouterAgent(spec)
    if spec.provider == "anthropic":
        from engine.agents.anthropic_agent import AnthropicAgent
        return AnthropicAgent(spec)
    raise ValueError(f"no hosted agent for provider {spec.provider!r}")
