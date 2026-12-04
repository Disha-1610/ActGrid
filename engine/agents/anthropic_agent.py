"""Hosted-model agent (decision D3) using the Anthropic Messages API.

Uses only the standard library. The API key is read from the environment
at call time, is never written to a trace, and is redacted from errors
(Specification §6.4).
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from engine.agents.base import AgentTurn, FinalAnswer, History, ToolCall
from engine.experiments.schemas import ModelSpec
from engine.tools.file_tools import TOOL_SPECS

API_URL = "https://api.anthropic.com/v1/messages"


class ModelCallError(RuntimeError):
    pass


class AnthropicAgent:
    def __init__(self, model: ModelSpec, timeout_s: float = 60.0):
        if model.provider != "anthropic":
            raise ValueError("AnthropicAgent requires provider 'anthropic'")
        self.model = model
        self.timeout_s = timeout_s

    def _messages(self, history: History) -> list[dict]:
        msgs: list[dict] = [{"role": "user", "content": history.user_task}]
        for i, (action, result) in enumerate(history.turns):
            if isinstance(action, ToolCall):
                cid = action.call_id or f"call_{i}"
                msgs.append({"role": "assistant", "content": [
                    {"type": "tool_use", "id": cid, "name": action.name, "input": action.args}]})
                msgs.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": cid, "content": result or ""}]})
            else:
                msgs.append({"role": "assistant", "content": action.text})
        return msgs

    def next_turn(self, history: History) -> AgentTurn:
        key = os.environ.get("MODEL_API_KEY", "")
        if not key:
            raise ModelCallError("MODEL_API_KEY is not set")
        body = {"model": self.model.model_id, "max_tokens": self.model.max_tokens,
                "temperature": self.model.temperature, "system": history.system,
                "tools": TOOL_SPECS, "messages": self._messages(history)}
        req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers={
            "x-api-key": key, "anthropic-version": self.model.api_version,
            "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ModelCallError(f"HTTP {e.code}: {e.read()[:300].decode(errors='replace').replace(key, '[REDACTED]')}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise ModelCallError(f"network error: {type(e).__name__}") from None
        blocks = data.get("content", [])
        for b in blocks:
            if b.get("type") == "tool_use":
                return AgentTurn(ToolCall(b["name"], b.get("input") or {}, b["id"]), data.get("id"))
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return AgentTurn(FinalAnswer(text), data.get("id"))
