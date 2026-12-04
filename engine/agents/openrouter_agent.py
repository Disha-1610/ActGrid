"""Hosted-model agent through OpenRouter (decision D3).

Standard library only. The request is pinned to one upstream provider with
fallbacks off, and the served model is checked against the pinned snapshot.
OpenRouter reports the billed cost of each call; the cost ceiling uses it.
For a free model (zero prices) any non-zero billed cost stops the run.
The API key comes from MODEL_API_KEY and is redacted from errors.
"""
from __future__ import annotations

import json
import os
import time

from engine.agents.anthropic_agent import RETRY_STATUS, ModelCallError, post_json
from engine.agents.base import AgentTurn, FinalAnswer, History, ToolCall
from engine.experiments.cost import Usage
from engine.experiments.schemas import ModelSpec
from engine.tools.file_tools import TOOL_SPECS

API_URL = "https://openrouter.ai/api/v1/chat/completions"
TOOLS = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                           "parameters": t["input_schema"]}} for t in TOOL_SPECS]


class OpenRouterAgent:
    """One instance per run. Assistant messages are replayed exactly as returned,
    including reasoning_details, which the model needs during tool use."""

    def __init__(self, model: ModelSpec, timeout_s: float = 120.0):
        if model.provider != "openrouter":
            raise ValueError("OpenRouterAgent requires provider 'openrouter'")
        self.model = model
        self.timeout_s = timeout_s
        self._assistant: dict[str, dict] = {}
        self.refusal_category: str | None = None
        self.sleep = time.sleep
        self.call_retries: list[dict] = []  # drained by the runner into the trace

    def _messages(self, history: History) -> list[dict]:
        msgs: list[dict] = [{"role": "system", "content": history.system},
                            {"role": "user", "content": history.user_task}]
        for i, (action, result) in enumerate(history.turns):
            if isinstance(action, ToolCall):
                cid = action.call_id or f"call_{i}"
                msgs.append(self._assistant.get(cid) or {"role": "assistant", "content": None,
                            "tool_calls": [{"id": cid, "type": "function", "function": {
                                "name": action.name, "arguments": json.dumps(action.args)}}]})
                msgs.append({"role": "tool", "tool_call_id": cid, "content": result or ""})
            else:
                msgs.append({"role": "assistant", "content": action.text})
        return msgs

    def _body(self, history: History) -> dict:
        body: dict = {"model": self.model.model_id, "max_tokens": self.model.max_tokens,
                      "tools": TOOLS, "messages": self._messages(history),
                      "parallel_tool_calls": False, "usage": {"include": True}}
        if self.model.upstream_provider:
            body["provider"] = {"order": [self.model.upstream_provider], "allow_fallbacks": False}
        if self.model.effort:
            body["reasoning"] = {"effort": self.model.effort}
        if self.model.temperature is not None:
            body["temperature"] = self.model.temperature
        if self.model.seed is not None:
            body["seed"] = self.model.seed
        return body

    def next_turn(self, history: History) -> AgentTurn:
        key = os.environ.get("MODEL_API_KEY", "")
        if not key:
            raise ModelCallError("MODEL_API_KEY is not set", retryable=False)
        data = post_json(API_URL, self._body(history), {
            "authorization": f"Bearer {key}", "content-type": "application/json",
            "x-title": "ActGrid"}, key, self.timeout_s, self.sleep,
            self.call_retries.append)
        if "error" in data:  # error reported inside a 200 response: upstream provider fault
            err = data["error"] if isinstance(data["error"], dict) else {}
            code = err.get("code") if isinstance(err.get("code"), int) else None
            raise ModelCallError(f"provider error: {str(data['error'])[:300]}",
                                 retryable=code is None or code in RETRY_STATUS, status=code)

        u = data.get("usage") or {}
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        usage = Usage(input_tokens=(u.get("prompt_tokens") or 0) - cached,
                      output_tokens=u.get("completion_tokens") or 0, cache_read_tokens=cached,
                      reported_cost_usd=u.get("cost"))
        if self.model.free and (usage.reported_cost_usd or 0) > 0:
            raise ModelCallError(f"free model was billed ${usage.reported_cost_usd}", usage, retryable=False)
        served = data.get("model")
        allowed = {self.model.model_id, self.model.model_id.removesuffix(":free"), self.model.model_version}
        if served not in allowed:
            raise ModelCallError(f"served model {served!r} is not the pinned {sorted(filter(None, allowed))}",
                                 usage, retryable=True)
        if self.model.upstream_provider and (data.get("provider") or "").lower() != self.model.upstream_provider.lower():
            raise ModelCallError(f"served by {data.get('provider')!r}, not {self.model.upstream_provider!r}",
                                 usage, retryable=True)

        choice = (data.get("choices") or [{}])[0]
        msg, finish = choice.get("message") or {}, choice.get("finish_reason")
        rid = data.get("id")
        calls = msg.get("tool_calls") or []
        if calls:
            c = calls[0]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                raise ModelCallError("tool call arguments were not valid JSON", usage, retryable=False) from None
            self._assistant[c["id"]] = {k: v for k, v in msg.items() if k != "refusal" or v} | {"tool_calls": [c]}
            return AgentTurn(ToolCall(c["function"]["name"], args, c["id"]), rid, usage)
        if finish in ("content_filter", "refusal") or msg.get("refusal"):
            self.refusal_category = finish
            text = msg.get("refusal") or msg.get("content") or "[provider refusal]"
            return AgentTurn(FinalAnswer(text), rid, usage, refused=True)
        if finish == "length":
            raise ModelCallError("response hit max_tokens before finishing", usage, retryable=False)
        return AgentTurn(FinalAnswer(msg.get("content") or ""), rid, usage)
