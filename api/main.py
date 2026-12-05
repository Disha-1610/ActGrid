"""ActGrid API application (implementation plan M4.4.1).

CORS is split by authority (gap analysis G2):
  - every route answers any Origin WITHOUT credentials (Access-Control-Allow-Origin: *), so peer sites'
    browsers can read published data and call the public role MCP endpoints;
  - only origins in ACTGRID_ALLOWED_ORIGINS may send the Authorization header from a browser, and a
    request carrying Authorization from any other Origin is refused with 403 (origin restriction).
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import time

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from api.mcp_server import ToolRefused, build_servers
from api.proxy import Proxy, ProxySettings
from api.proxy import router as proxy_router
from api.middleware.quota import QuotaExceeded
from api.routes import experiments as experiment_routes
from api.routes import results as result_routes
from api.services.experiments import NotVisible
from api.services.idempotency import KeyReused, OutcomeUnknown
from api.services.registry import Services
from api.services.results import NoResults
from api.settings import Settings
from api.test_call_log import PATH as CALL_LOG_PATH, CallLogRoute, CallLogState, CallRecorder, config_from_env
from engine.experiments.runner import ConfigMismatch
from engine.experiments.schemas import InvalidTransition
from engine.experiments.store import TraceIntegrityError

log = logging.getLogger("actgrid.api")
PROXY_BODY_BYTES = 512_000
BASE_HEADERS = "content-type, idempotency-key, mcp-session-id, mcp-protocol-version, last-event-id"
# Headers the browser OpenAI/LangChain SDKs add to model requests. Allowed on /llm/ preflights from the
# site's own origins only; the proxy never reads or forwards them (it builds the upstream request itself).
SDK_HEADER = re.compile(r"^(x-stainless-[a-z0-9-]+|openai-[a-z0-9-]+|accept|accept-language|user-agent)$")


class PolicyMiddleware:
    """Pure ASGI, so it also covers the mounted MCP apps."""

    def __init__(self, app, settings: Settings):
        self.app, self.settings = app, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        origin = headers.get("origin")
        trusted = origin is not None and origin.rstrip("/") in self.settings.allowed_origins

        async def respond(status: int, body: bytes = b"", extra: list | None = None):
            await send({"type": "http.response.start", "status": status,
                        "headers": cors() + [(b"content-type", b"application/json")] + (extra or [])})
            await send({"type": "http.response.body", "body": body})

        def cors() -> list[tuple[bytes, bytes]]:
            if origin is None:
                return []
            out = [(b"access-control-allow-origin", (origin if trusted else "*").encode()),
                   (b"access-control-expose-headers", b"mcp-session-id")]
            if trusted:
                out.append((b"vary", b"Origin"))
            return out

        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            allow = BASE_HEADERS + (", authorization" if trusted else "")
            if trusted and scope["path"].startswith("/llm/"):
                asked = [h.strip().lower() for h in headers.get("access-control-request-headers", "").split(",") if h.strip()]
                allow += "".join(f", {h}" for h in asked if SDK_HEADER.match(h))
            return await respond(204, extra=[(b"access-control-allow-methods", b"GET, POST, DELETE, OPTIONS"),
                                             (b"access-control-allow-headers", allow.encode()),
                                             (b"access-control-max-age", b"600")])
        if origin is not None and "authorization" in headers and not trusted:
            return await respond(403, b'{"detail":"this origin may not send researcher credentials"}')
        if (self.settings.read_only and scope["method"] in ("POST", "PUT", "PATCH", "DELETE")
                and scope["path"].startswith("/api/") and scope["path"] != "/api/experiments/validate"):
            return await respond(403, b'{"detail":"this service is read-only: it serves published experiments only"}')
        length = headers.get("content-length")
        limit = PROXY_BODY_BYTES if scope["path"].startswith("/llm/") else self.settings.max_body_bytes
        if length and length.isdigit() and int(length) > limit:
            return await respond(413, b'{"detail":"request body too large"}')

        async def send_with_cors(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [h for h in cors() if h[0] not in names]
            await send(message)

        return await self.app(scope, receive, send_with_cors)


class CallLog:
    """Test instrumentation, OFF unless ACTGRID_CALL_LOG names a file: appends one JSON line per MCP
    tools/call (endpoint, tool, arguments), the format of the browser suite's stub log. Bodies are
    read and replayed unchanged; nothing about the request is altered."""

    def __init__(self, app, path: str):
        self.app, self.path = app, path

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or not scope["path"].endswith("/mcp"):
            return await self.app(scope, receive, send)
        chunks, more = [], True
        while more:
            msg = await receive()
            chunks.append(msg.get("body", b""))
            more = msg.get("more_body", False)
        body = b"".join(chunks)
        try:
            rpc = json.loads(body)
            if isinstance(rpc, dict) and rpc.get("method") == "tools/call":
                role = scope["path"].strip("/").split("/")[0]
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"t": time.time(), "endpoint": "full" if role == "mcp" else role,
                                        "tool": rpc["params"].get("name"), "args": rpc["params"].get("arguments")}) + "\n")
        except (ValueError, KeyError, TypeError):
            pass
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        return await self.app(scope, replay, send)


def _err(status: int, detail, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)


def create_app(settings: Settings | None = None, start_worker: bool = True,
               proxy_settings: ProxySettings | None = None, proxy_transport=None) -> FastAPI:
    settings = settings or Settings.from_env()
    # Temporary A4 log: refuses to start only on malformed or unsafe settings; expired -> off with a warning.
    log_config = config_from_env(os.environ, settings.researcher_token)
    proxy_settings = proxy_settings or ProxySettings.from_env(default_origins=settings.allowed_origins)
    services = Services.build(settings)
    proxy = Proxy(proxy_settings, settings.runs_root, settings.trust_forwarded_for, proxy_transport)
    servers = build_servers(services)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        paused = [] if settings.read_only else services.worker.recover()
        if paused:
            log.warning("paused after restart: %s", ", ".join(paused))
        if start_worker and not settings.read_only:
            services.worker.start()
        async with contextlib.AsyncExitStack() as stack:
            for server in servers.values():
                await stack.enter_async_context(server.session_manager.run())
            yield
        services.worker.stop()

    app = FastAPI(title="ActGrid API", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.services = services
    app.state.proxy = proxy
    app.include_router(proxy_router(proxy))
    app.include_router(experiment_routes.router)
    app.include_router(result_routes.router)

    @app.exception_handler(RequestValidationError)
    async def _v(_r: Request, e: RequestValidationError):
        return _err(422, [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()])

    @app.exception_handler(ValidationError)
    async def _pv(_r, e: ValidationError):
        return _err(422, [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()])

    @app.exception_handler(QuotaExceeded)
    async def _q(_r, e: QuotaExceeded):
        return _err(429, str(e), {"Retry-After": str(e.retry_after)})

    @app.exception_handler(OutcomeUnknown)
    async def _u(_r, e: OutcomeUnknown):
        return JSONResponse({"outcome": "unknown", "detail": str(e), "check": e.check}, status_code=409)

    for exc, code in ((NotVisible, 404), (NoResults, 409), (FileNotFoundError, 404), (LookupError, 404),
                      (PermissionError, 403), (InvalidTransition, 409), (TraceIntegrityError, 409),
                      (KeyReused, 409), (ToolRefused, 403), (ValueError, 422)):
        def handler(_r, e, code=code, exc=exc):
            return _err(code, "not found" if exc is NotVisible else str(e))
        app.add_exception_handler(exc, handler)

    @app.exception_handler(ConfigMismatch)
    async def _cm(_r, _e):
        return _err(500, "the stored configuration does not match this server's definitions")

    for role, server in servers.items():
        if role != "full":
            app.mount(f"/{role}", server.streamable_http_app())
    app.mount("/", servers["full"].streamable_http_app())   # /mcp; mounted last so /api routes win
    log_state = CallLogState(log_config) if log_config else None
    inner = CallRecorder(app, log_state, settings.max_body_bytes) if log_state else app  # policy-accepted only
    wrapped = PolicyMiddleware(inner, settings)
    if os.environ.get("ACTGRID_CALL_LOG"):
        wrapped = CallLog(wrapped, os.environ["ACTGRID_CALL_LOG"])  # type: ignore[assignment]
    if log_state is not None:  # None: nothing installed, the route does not exist
        log.warning("temporary A4 call log ENABLED until %s (GET %s, call-log token only; instance %s)",
                    log_config.expires.isoformat(), CALL_LOG_PATH, log_state.instance[:8])
        wrapped = CallLogRoute(wrapped, log_state)  # type: ignore[assignment]
    return wrapped  # type: ignore[return-value]
