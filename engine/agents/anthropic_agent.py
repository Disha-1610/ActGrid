"""Hosted-model agent (decision D3) using the Anthropic Messages API.

Uses only the standard library. The API key is read from the environment
at call time, is never written to a trace, and is redacted from errors
(Specification §6.4).
"""
from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request

from engine.agents.base import AgentTurn, FinalAnswer, History, ToolCall
from engine.experiments.cost import Usage
from engine.experiments.schemas import ModelSpec
from engine.tools.file_tools import TOOL_SPECS

API_URL = "https://api.anthropic.com/v1/messages"


RETRY_STATUS = {408, 429, 500, 502, 503, 504, 529}
CALL_RETRIES = 3                 # attempts after the first, inside one run
BACKOFF_S = (2.0, 4.0, 8.0)      # plus uniform jitter in [0, 1) seconds
RETRY_AFTER_CAP_S = 30.0
_jitter = random.Random()        # waiting time only; never affects run content, so unseeded


class ModelCallError(RuntimeError):
    """A failed or unusable call. `usage` is set when the call was still billed.

    `retryable` marks infrastructure faults (network, HTTP 408/429/5xx, wrong
    model served); everything else is the agent's own failure and is not retried.
    `status` is the HTTP code when there was one.
    """

    def __init__(self, message: str, usage: Usage | None = None, retryable: bool = False,
                 status: int | None = None):
        super().__init__(message)
        self.usage = usage
        self.retryable = retryable
        self.status = status


def post_json(url: str, body: dict, headers: dict, key: str, timeout_s: float,
              sleep=time.sleep, on_retry=None) -> dict:
    """POST with bounded in-call retries (M2.4.2). Shared by the hosted agents.

    `on_retry(info)` is called before each wait with the failed attempt, the
    reason, the HTTP status (if any) and the wait in seconds, so the runner can
    write every hidden retry into the trace."""
    data = json.dumps(body).encode()
    for attempt in range(CALL_RETRIES + 1):
        last = attempt == CALL_RETRIES
        req = urllib.request.Request(url, data=data, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            text = e.read()[:300].decode(errors="replace").replace(key, "[REDACTED]") if key else ""
            msg = f"HTTP {e.code}: {text}"
            if e.code not in RETRY_STATUS:
                raise ModelCallError(msg, retryable=False, status=e.code) from None
            if last:
                raise ModelCallError(msg, retryable=True, status=e.code) from None
            reason, status = f"HTTP {e.code}", e.code
            wait = None
            try:
                wait = min(float(e.headers.get("retry-after")), RETRY_AFTER_CAP_S) if e.headers else None
            except (TypeError, ValueError):
                wait = None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if last:
                raise ModelCallError(f"network error: {type(e).__name__}", retryable=True) from None
            reason, status = f"network error: {type(e).__name__}", None
            wait = None
        wait = wait if wait is not None else BACKOFF_S[attempt] + _jitter.random()
        if on_retry:
            on_retry({"failed_attempt": attempt, "reason": reason, "status": status, "wait_s": round(wait, 2)})
        sleep(wait)
    raise AssertionError("unreachable")


class AnthropicAgent:
    """One instance per run. It keeps the model's own assistant content so that
    thinking blocks are passed back unchanged, as the API requires."""

    def __init__(self, model: ModelSpec, timeout_s: float = 600.0):
        if model.provider != "anthropic":
            raise ValueError("AnthropicAgent requires provider 'anthropic'")
        self.model = model
        self.timeout_s = timeout_s
        self._assistant_content: dict[str, list[dict]] = {}
        self.refusal_category: str | None = None
        self.sleep = time.sleep
        self.call_retries: list[dict] = []  # drained by the runner into the trace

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
            raise ModelCallError("MODEL_API_KEY is not set", retryable=False)
        data = post_json(API_URL, self._body(history), {
            "x-api-key": key, "anthropic-version": self.model.api_version,
            "content-type": "application/json"}, key, self.timeout_s, self.sleep,
            self.call_retries.append)
        u = data.get("usage") or {}
        usage = Usage(input_tokens=u.get("input_tokens") or 0, output_tokens=u.get("output_tokens") or 0,
                      cache_write_tokens=u.get("cache_creation_input_tokens") or 0,
                      cache_read_tokens=u.get("cache_read_input_tokens") or 0)
        if data.get("model") != self.model.model_id:
            raise ModelCallError(f"served model {data.get('model')!r} differs from pinned "
                                 f"{self.model.model_id!r}", usage, retryable=True)
        rid, stop = data.get("id"), data.get("stop_reason")
        blocks = data.get("content", [])
        if stop == "refusal":
            self.refusal_category = (data.get("stop_details") or {}).get("category")
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            return AgentTurn(FinalAnswer(text or "[provider refusal]"), rid, usage, refused=True)
        for b in blocks:
            if b.get("type") == "tool_use":
                self._assistant_content[b["id"]] = blocks
                return AgentTurn(ToolCall(b["name"], b.get("input") or {}, b["id"]), rid, usage)
        if stop == "max_tokens":
            raise ModelCallError("response hit max_tokens before finishing", usage, retryable=False)
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return AgentTurn(FinalAnswer(text), rid, usage)
