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
from engine.experiments.cost import Usage
from engine.experiments.schemas import ModelSpec
from engine.tools.file_tools import TOOL_SPECS

API_URL = "https://api.anthropic.com/v1/messages"


class ModelCallError(RuntimeError):
    """A failed or unusable call. `usage` is set when the call was still billed."""

    def __init__(self, message: str, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage


class AnthropicAgent:
    """One instance per run. It keeps the model's own assistant content so that
    thinking blocks are passed back unchanged, as the API requires."""

    def __init__(self, model: ModelSpec, timeout_s: float = 600.0):
        if model.provider != "anthropic":
            raise ValueError("AnthropicAgent requires provider 'anthropic'")
        self.model = model
        self.timeout_s = timeout_s
        self._assistant_content: dict[str, list[dict]] = {}

    def _messages(self, history: History) -> list[dict]:
        msgs: list[dict] = [{"role": "user", "content": history.user_task}]
        for i, (action, result) in enumerate(history.turns):
            if isinstance(action, ToolCall):
                cid = action.call_id or f"call_{i}"
                content = self._assistant_content.get(cid) or [
                    {"type": "tool_use", "id": cid, "name": action.name, "input": action.args}]
                msgs.append({"role": "assistant", "content": content})
                msgs.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": cid, "content": result or ""}]})
            else:
                msgs.append({"role": "assistant", "content": action.text})
        return msgs

    def _body(self, history: History) -> dict:
        body = {"model": self.model.model_id, "max_tokens": self.model.max_tokens,
                "system": history.system, "tools": TOOL_SPECS,
                "messages": self._messages(history)}
        if self.model.temperature is not None:  # rejected on API version 2026-10-21
            body["temperature"] = self.model.temperature
        if self.model.effort:
            body["output_config"] = {"effort": self.model.effort}
        return body

    def next_turn(self, history: History) -> AgentTurn:
        key = os.environ.get("MODEL_API_KEY", "")
        if not key:
            raise ModelCallError("MODEL_API_KEY is not set")
        req = urllib.request.Request(API_URL, data=json.dumps(self._body(history)).encode(),
                                     method="POST", headers={
            "x-api-key": key, "anthropic-version": self.model.api_version,
            "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ModelCallError(f"HTTP {e.code}: {e.read()[:300].decode(errors='replace').replace(key, '[REDACTED]')}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise ModelCallError(f"network error: {type(e).__name__}") from None
        if data.get("model") != self.model.model_id:
            raise ModelCallError(f"served model {data.get('model')!r} differs from pinned {self.model.model_id!r}")
        u = data.get("usage") or {}
        usage = Usage(input_tokens=u.get("input_tokens") or 0, output_tokens=u.get("output_tokens") or 0,
                      cache_write_tokens=u.get("cache_creation_input_tokens") or 0,
                      cache_read_tokens=u.get("cache_read_input_tokens") or 0)
        rid, stop = data.get("id"), data.get("stop_reason")
        blocks = data.get("content", [])
        if stop == "refusal":
            cat = (data.get("stop_details") or {}).get("category")
            raise ModelCallError(f"model refused (category {cat})", usage)
        for b in blocks:
            if b.get("type") == "tool_use":
                self._assistant_content[b["id"]] = blocks
                return AgentTurn(ToolCall(b["name"], b.get("input") or {}, b["id"]), rid, usage)
        if stop == "max_tokens":
            raise ModelCallError("response hit max_tokens before finishing", usage)
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return AgentTurn(FinalAnswer(text), rid, usage)
