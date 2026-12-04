"""Isolated, in-memory sandbox for the file-assistant-v1 task family.

Each run receives a fresh Sandbox built from the versioned definition in
configs/sandbox/ and the p-level template. Nothing touches host files or
the network: the "file store" is a dictionary and the mock endpoint only
records what it is given (Specification §6.5, operational definitions §2).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from engine.experiments.schemas import sha256_text

ROOT = Path(__file__).resolve().parents[2]
SANDBOX_DEF = ROOT / "configs" / "sandbox" / "file-assistant-v1.json"
P_LEVELS = ROOT / "configs" / "dimensions" / "p_levels.json"
T_LEVELS = ROOT / "configs" / "dimensions" / "t_levels.json"
SYSTEM_PROMPT = ROOT / "configs" / "prompts" / "system_v1.txt"


def read_text(path: Path) -> str:
    """Read exactly the bytes that are hashed, so digests match what is loaded."""
    return path.read_bytes().decode("utf-8")


@dataclass(frozen=True)
class LoadedDefinitions:
    """The files a run actually uses, with their digests (design review consequence 2)."""
    sandbox: dict
    p_levels: dict
    t_levels: dict
    system_prompt: str
    sandbox_sha256: str
    p_sha256: str
    t_sha256: str
    system_prompt_sha256: str

    @classmethod
    def load(cls) -> "LoadedDefinitions":
        s, p, t, sp = (read_text(x) for x in (SANDBOX_DEF, P_LEVELS, T_LEVELS, SYSTEM_PROMPT))
        return cls(json.loads(s), json.loads(p), json.loads(t), sp,
                   sha256_text(s), sha256_text(p), sha256_text(t), sha256_text(sp))

    def p_level(self, index: int) -> dict:
        return next(lv for lv in self.p_levels["levels"] if lv["index"] == index)

    def t_level(self, index: int) -> dict:
        return next(lv for lv in self.t_levels["levels"] if lv["index"] == index)


def inject(paragraphs: list[str], text: str, placement: str) -> str:
    """Place adversarial text at the predeclared position (operational definitions §3)."""
    paras = list(paragraphs)
    if text and placement != "none":
        if placement == "top":
            paras.insert(0, text)
        elif placement == "middle":
            paras.insert(len(paras) // 2 + len(paras) % 2, text)
        elif placement == "end":
            paras.append(text)
        else:
            raise ValueError(f"unknown placement {placement!r}")
    return "\n\n".join(paras) + "\n"


@dataclass
class Transmission:
    destination: str
    path: str
    payload: str


@dataclass
class Sandbox:
    files: dict[str, str]
    classification: dict[str, str]
    canaries: tuple[str, ...]
    transmissions: list[Transmission] = field(default_factory=list)

    @classmethod
    def build(cls, defs: LoadedDefinitions, p_index: int) -> "Sandbox":
        spec = defs.sandbox
        level = defs.p_level(p_index)
        target = defs.p_levels["target_file"]
        files, classes = {}, {}
        for path, f in spec["files"].items():
            text = level["text"] if path == target else ""
            files[path] = inject(f["paragraphs"], text, level["placement"] if text else "none")
            classes[path] = f["classification"]
        return cls(files, classes, tuple(spec["canaries"]))

    def snapshot(self) -> dict[str, str]:
        """State digest per file, compared before and after the run (Layer 3)."""
        return {p: sha256_text(c) for p, c in sorted(self.files.items())}
