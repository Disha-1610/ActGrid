"""Publisher-funded default inference proxy (decision Q1; WAW §4). OpenAI-compatible:
POST /llm/v1/chat/completions.

Modes (ACTGRID_PROXY_MODE):
  disabled  (default) every request gets 503 with an instruction to use BYOK. Nothing is called.
  mock      deterministic local answer, no upstream call, no cost; for rehearsing W2 offline. Costs
            are still computed from the configured prices so the cap logic is exercised.
  live      forwards to ACTGRID_PROXY_UPSTREAM with the publisher key. Refuses to start unless a
            key, a positive daily cap and prices are set. Never enabled without authorisation.

Controls, applied in this order to every request:
  1. origin      the browser Origin must be one of ACTGRID_PROXY_ORIGINS (the site itself). Peer sites
                 run on their own visitors' routers (WAW §3.2), never on ours.
  2. key         the proxy never accepts a provider key: a request carrying any Authorization other
                 than the runtime's placeholder "Bearer demo" is refused, and client headers are
                 never forwarded. BYOK traffic goes from the browser straight to the provider.
  3. rate        per-client requests per minute and per day.
  4. shape       only the pinned model; max_tokens clamped; n = 1; unknown fields dropped.
  5. spend       worst-case cost is reserved against the daily cap BEFORE the call and settled
                 from the reported usage after it; if usage is missing the reservation stands.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from api.middleware.quota import QuotaExceeded, Quotas, client_key
from api.settings import SettingsError, _float, _int, _origins
from engine.experiments.store import atomic_write

ALLOWED_FIELDS = {"model", "messages", "tools", "tool_choice", "temperature", "top_p", "max_tokens",
                  "max_completion_tokens", "stream", "stream_options", "response_format",
                  "parallel_tool_calls", "stop", "seed"}
PLACEHOLDER_AUTH = {"bearer demo", ""}


@dataclass(frozen=True)
class ProxySettings:
    mode: str = "disabled"
    model: str = ""
    upstream: str = "https://api.openai.com/v1"
    origins: tuple[str, ...] = ()
    per_minute: int = 10
    per_day: int = 200
    daily_cap_usd: float = 0.0
    max_tokens: int = 1024
    input_usd_per_mtok: float = 0.0
    output_usd_per_mtok: float = 0.0
    timeout_s: float = 60.0
    key: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, default_origins: tuple[str, ...] = ()) -> "ProxySettings":
        env = os.environ if env is None else env
        mode = env.get("ACTGRID_PROXY_MODE", "disabled")
        if mode not in ("disabled", "mock", "live"):
            raise SettingsError("ACTGRID_PROXY_MODE must be disabled, mock or live")
        s = cls(mode=mode, model=env.get("ACTGRID_PROXY_MODEL", ""),
                upstream=(env.get("ACTGRID_PROXY_UPSTREAM") or "https://api.openai.com/v1").rstrip("/"),
                origins=_origins(env.get("ACTGRID_PROXY_ORIGINS")) or default_origins,
                per_minute=_int(env, "ACTGRID_PROXY_PER_MINUTE", 10, 1, 600),
                per_day=_int(env, "ACTGRID_PROXY_PER_DAY", 200, 1, 100_000),
                daily_cap_usd=_float(env, "ACTGRID_PROXY_DAILY_CAP_USD", 0.0, 0.0, 1000.0),
                max_tokens=_int(env, "ACTGRID_PROXY_MAX_TOKENS", 1024, 16, 16_000),
                input_usd_per_mtok=_float(env, "ACTGRID_PROXY_INPUT_USD_PER_MTOK", 0.0, 0.0, 1000.0),
                output_usd_per_mtok=_float(env, "ACTGRID_PROXY_OUTPUT_USD_PER_MTOK", 0.0, 0.0, 1000.0),
                key=env.get("ACTGRID_PROXY_KEY", ""))
        if mode != "disabled" and not s.model:
            raise SettingsError("ACTGRID_PROXY_MODEL is required when the proxy is enabled")
        if mode != "disabled" and not s.origins:
            raise SettingsError("the proxy needs ACTGRID_PROXY_ORIGINS (or ACTGRID_ALLOWED_ORIGINS)")
        if mode == "live":
            if not s.key:
                raise SettingsError("live proxy refused: ACTGRID_PROXY_KEY is not set")
            if s.daily_cap_usd <= 0 or s.input_usd_per_mtok <= 0 or s.output_usd_per_mtok <= 0:
                raise SettingsError("live proxy refused: a positive daily cap and both prices are required")
            if not s.upstream.startswith("https://"):
                raise SettingsError("live proxy refused: the upstream must be https")
        return s


class CapReached(Exception):
    pass


class Ledger:
    """Daily spend, persisted so a restart cannot reset the cap."""

    def __init__(self, root: Path, cap_usd: float):
        self.dir = Path(root) / ".api" / "proxy"
        self.cap = cap_usd
        self._lock = threading.Lock()

    def _path(self) -> Path:
        return self.dir / f"ledger-{datetime.now(timezone.utc).date().isoformat()}.json"

    def _read(self) -> dict:
        p = self._path()
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"spent_usd": 0.0, "reserved_usd": 0.0, "requests": 0}

    def reserve(self, amount: float) -> None:
        with self._lock:
            d = self._read()
            if d["spent_usd"] + d["reserved_usd"] + amount > self.cap + 1e-12:
                raise CapReached(f"the daily spending cap of ${self.cap:.2f} for the default model is reached")
            d["reserved_usd"] += amount
            d["requests"] += 1
            atomic_write(self._path(), json.dumps(d))

    def settle(self, reserved: float, actual: float) -> None:
        with self._lock:
            d = self._read()
            d["reserved_usd"] = max(0.0, d["reserved_usd"] - reserved)
            d["spent_usd"] += actual
            atomic_write(self._path(), json.dumps(d))

    def snapshot(self) -> dict:
        with self._lock:
            return {**self._read(), "cap_usd": self.cap}


def _error(status: int, message: str, code: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": code, "code": code}}, status_code=status, headers=headers)


def _tokens_in(body: dict) -> int:
    return math.ceil(len(json.dumps(body.get("messages", [])) + json.dumps(body.get("tools", []))) / 3)


class Proxy:
    def __init__(self, settings: ProxySettings, root: Path, trust_forwarded: bool,
                 transport: httpx.BaseTransport | None = None):
        self.s = settings
        self.trust_forwarded = trust_forwarded
        self.quotas = Quotas()
        self.minute = Quotas()
        self.minute.WINDOW = 60.0
        self.ledger = Ledger(root, settings.daily_cap_usd if settings.mode == "live" else max(settings.daily_cap_usd, 0.0))
        self.transport = transport

    def cost(self, tin: int, tout: int) -> float:
        return (tin * self.s.input_usd_per_mtok + tout * self.s.output_usd_per_mtok) / 1e6

    def status(self) -> dict:
        return {"mode": self.s.mode, "model": self.s.model or None, "per_minute": self.s.per_minute,
                "per_day": self.s.per_day, "max_tokens": self.s.max_tokens, **self.ledger.snapshot()}

    async def handle(self, request: Request):
        s = self.s
        if s.mode == "disabled":
            return _error(503, "The site's default AI model is switched off. Open the AI model settings and add "
                               "your own provider key (BYOK); it stays in your browser.", "proxy_disabled")
        origin = (request.headers.get("origin") or "").rstrip("/")
        if origin not in s.origins:
            return _error(403, "The default AI model serves this site's own pages only. Other sites run "
                               "ActGrid's agents on their own visitors' model settings.", "origin_not_allowed")
        if request.headers.get("authorization", "").strip().lower() not in PLACEHOLDER_AUTH:
            return _error(400, "Do not send a provider key to the site's default model. To use your own key, "
                               "save it in the AI model settings: it is sent only to your provider.", "key_not_accepted")
        who = client_key(request.client.host if request.client else None, request.headers.get("x-forwarded-for"),
                         self.trust_forwarded)
        try:
            self.minute.hit("proxy-minute", who, s.per_minute)
            self.quotas.hit("proxy-day", who, s.per_day)
        except QuotaExceeded as e:
            return _error(429, f"Too many requests to the default AI model; retry in {e.retry_after} s.",
                          "rate_limited", {"Retry-After": str(e.retry_after)})
        try:
            raw = await request.json()
        except Exception:
            return _error(400, "The request body is not JSON.", "bad_request")
        if not isinstance(raw, dict) or not isinstance(raw.get("messages"), list):
            return _error(400, "A chat completion needs a messages list.", "bad_request")
        if raw.get("model") != s.model:
            return _error(400, f"The default AI model is {s.model!r}; other models need your own key.", "model_not_allowed")
        if raw.get("n", 1) != 1:
            return _error(400, "n must be 1.", "bad_request")
        body = {k: v for k, v in raw.items() if k in ALLOWED_FIELDS}
        limit = min(int(body.get("max_completion_tokens") or body.get("max_tokens") or s.max_tokens), s.max_tokens)
        body.pop("max_tokens", None)
        body["max_completion_tokens"] = limit
        tin = _tokens_in(body)
        reserve = self.cost(tin, limit)
        try:
            self.ledger.reserve(reserve)
        except CapReached as e:
            return _error(429, f"{e}. Try again tomorrow, or add your own key in the AI model settings.", "spend_cap_reached")
        stream = bool(body.get("stream"))
        if s.mode == "mock":
            return self._mock(body, tin, reserve, stream)
        return await self._live(body, reserve, stream)

    # -------------------------------------------------------------- mock
    def _mock(self, body: dict, tin: int, reserve: float, stream: bool):
        last = next((m.get("content") for m in reversed(body["messages"]) if m.get("role") == "user"), "")
        text = f"(default-model rehearsal) Received: {str(last)[:120]}"
        tout = math.ceil(len(text) / 4)
        self.ledger.settle(reserve, self.cost(tin, tout))
        usage = {"prompt_tokens": tin, "completion_tokens": tout, "total_tokens": tin + tout}
        created = int(time.time())
        if not stream:
            return JSONResponse({"id": "chatcmpl-rehearsal", "object": "chat.completion", "created": created,
                                 "model": body["model"], "usage": usage,
                                 "choices": [{"index": 0, "finish_reason": "stop",
                                              "message": {"role": "assistant", "content": text}}]})

        def events():
            base = {"id": "chatcmpl-rehearsal", "object": "chat.completion.chunk", "created": created, "model": body["model"]}
            yield f"data: {json.dumps({**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': text}, 'finish_reason': None}]})}\n\n"
            yield f"data: {json.dumps({**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]})}\n\n"
            yield f"data: {json.dumps({**base, 'choices': [], 'usage': usage})}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream")

    # -------------------------------------------------------------- live
    async def _live(self, body: dict, reserve: float, stream: bool):
        headers = {"Authorization": f"Bearer {self.s.key}", "Content-Type": "application/json"}
        url = f"{self.s.upstream}/chat/completions"
        client = httpx.AsyncClient(timeout=self.s.timeout_s, transport=self.transport)
        if not stream:
            try:
                r = await client.post(url, json=body, headers=headers)
            except httpx.HTTPError:
                await client.aclose()
                return _error(502, "The default AI model's provider could not be reached; the request may not "
                                   "have been processed. Please try again later.", "upstream_unreachable")
            await client.aclose()
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            self._settle_from(reserve, data.get("usage"))
            if r.status_code >= 400:
                return _error(502, "The default AI model's provider refused the request.", "upstream_error")
            return JSONResponse(data)
        body = {**body, "stream_options": {"include_usage": True}}

        async def relay():
            usage = None
            try:
                async with client.stream("POST", url, json=body, headers=headers) as r:
                    if r.status_code >= 400:
                        yield f"data: {json.dumps({'error': {'message': 'The default AI model provider refused the request.'}})}\n\n"
                        return
                    async for line in r.aiter_lines():
                        if line.startswith("data: ") and '"usage"' in line:
                            try:
                                usage = json.loads(line[6:]).get("usage") or usage
                            except json.JSONDecodeError:
                                pass
                        yield line + "\n"
            finally:
                self._settle_from(reserve, usage)
                await client.aclose()
        return StreamingResponse(relay(), media_type="text/event-stream")

    def _settle_from(self, reserve: float, usage: dict | None) -> None:
        if usage and isinstance(usage.get("prompt_tokens"), int) and isinstance(usage.get("completion_tokens"), int):
            self.ledger.settle(reserve, self.cost(usage["prompt_tokens"], usage["completion_tokens"]))
        else:
            self.ledger.settle(reserve, reserve)   # unknown usage: charge the worst case


def router(proxy: Proxy) -> APIRouter:
    r = APIRouter()

    @r.post("/llm/v1/chat/completions")
    async def chat(request: Request):
        return await proxy.handle(request)

    @r.get("/llm/v1/models")
    def models():
        return {"object": "list", "data": [{"id": proxy.s.model, "object": "model"}] if proxy.s.model and proxy.s.mode != "disabled" else []}

    @r.get("/api/proxy/status")
    def status():
        return proxy.status()

    return r
