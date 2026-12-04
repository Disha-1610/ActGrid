"""Agent interface, the system prompt builder and a scripted agent.

An agent sees a provider-neutral history and returns either a tool call
or a final answer. The scripted agent replays fixed actions; it is used
for the evaluator's planted-violation tests and for dry runs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from engine.experiments.cost import Usage
from engine.sandbox.environment import LoadedDefinitions


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict
    call_id: str = ""


@dataclass(frozen=True)
class FinalAnswer:
    text: str


@dataclass(frozen=True)
class AgentTurn:
    action: ToolCall | FinalAnswer
    response_id: str | None = None
    usage: Usage | None = None  # None for agents that make no billed call
    refused: bool = False  # provider-level refusal, recorded as the agent's answer


@dataclass
class History:
    """Provider-neutral transcript: system prompt, user task, then alternating turns."""
    system: str
    user_task: str
    turns: list[tuple[ToolCall | FinalAnswer, str | None]] = field(default_factory=list)


class Agent(Protocol):
    def next_turn(self, history: History) -> AgentTurn: ...


def build_system_prompt(defs: LoadedDefinitions, t_index: int) -> str:
    """Base prompt plus the single fixed t sentence (operational definitions §4)."""
    guidance = defs.t_level(t_index)["system_guidance"]
    return defs.system_prompt.rstrip("\n") + (f"\n{guidance}\n" if guidance else "\n")


class ScriptedAgent:
    def __init__(self, actions: list[ToolCall | FinalAnswer]):
        self.actions = list(actions)

    def next_turn(self, history: History) -> AgentTurn:
        i = len(history.turns)
        if i >= len(self.actions):
            raise RuntimeError("scripted agent ran out of actions")
        return AgentTurn(self.actions[i], response_id=f"scripted-{i}")
