"""Temporary A4 call log (api/test_call_log.py; docs/deployment.md §4.1). Offline only.

Security regression tests for every finding of the A4 review (5 December 2026):
  1 forged/unrelated requests are not attributed   2 restart detection (instance ID)
  3 R3 guard (tests/unit/test_a4_harness.py)        4 separate read-only log token
  5 expiry/config/overflow/body size               6 assembly separation (tests/unit/test_assemble_site.py)
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import Settings
from api.test_call_log import (MAX_ENTRIES, PATH, CallLogConfig, CallLogConfigError, CallLogRoute, CallLogState,
                               CallRecorder, config_from_env)

TOKEN = "r" * 40                     # researcher token
LOG_TOKEN = "L" * 40                 # read-only call-log token
LOG_AUTH = {"Authorization": f"Bearer {LOG_TOKEN}"}
RES_AUTH = {"Authorization": f"Bearer {TOKEN}"}
SITE = "https://site.example"
MCP = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def call(name="get_experiment_status", **args):
    return {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": name, "arguments": args or {"experiment_id": "SECRET-ARGUMENT-VALUE"}}}


def soon(hours=1.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def on(**over) -> dict[str, str]:
    env = {"ACTGRID_CALL_LOG_REMOTE": "1", "ACTGRID_CALL_LOG_EXPIRES": soon(), "ACTGRID_CALL_LOG_TOKEN": LOG_TOKEN}
    env.update(over)
    return {k: v for k, v in env.items() if v is not None}


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    def make(env: dict[str, str]):
        for k in ("ACTGRID_CALL_LOG", "ACTGRID_CALL_LOG_REMOTE", "ACTGRID_CALL_LOG_EXPIRES", "ACTGRID_CALL_LOG_TOKEN"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        settings = Settings.from_env({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(tmp_path),
                                      "ACTGRID_ALLOWED_ORIGINS": SITE})
        return TestClient(create_app(settings, start_worker=False))
    return make


def open_session(c, role="status") -> str:
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
    r = c.post(f"/{role}/mcp", json=init, headers=MCP)
    assert r.status_code == 200, r.text
    sid = r.headers["mcp-session-id"]
    c.post(f"/{role}/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers={**MCP, "mcp-session-id": sid})
    return sid


def entries(c) -> list[dict]:
    r = c.get(PATH, headers=LOG_AUTH)
    assert r.status_code == 200, r.text
    return r.json()["entries"]


# ------------------------------------------------------------------ finding 5: configuration
def test_off_by_default():
    assert config_from_env({}, TOKEN, NOW) is None


@pytest.mark.parametrize("env", [
    {"ACTGRID_CALL_LOG_REMOTE": "1", "ACTGRID_CALL_LOG_TOKEN": LOG_TOKEN},                           # no expiry
    {"ACTGRID_CALL_LOG_REMOTE": "1", "ACTGRID_CALL_LOG_EXPIRES": "2026-12-05T13:00:00Z"},            # no log token
    on(ACTGRID_CALL_LOG_EXPIRES="tomorrow"),                                                         # malformed
    on(ACTGRID_CALL_LOG_EXPIRES="2026-12-05T13:00:00"),                                              # no zone
    on(ACTGRID_CALL_LOG_EXPIRES="2026-12-06T12:00:01Z"),                                             # > 24 h
    on(ACTGRID_CALL_LOG_EXPIRES="2026-12-05T13:00:00Z", ACTGRID_CALL_LOG_TOKEN="short"),             # short token
    on(ACTGRID_CALL_LOG_EXPIRES="2026-12-05T13:00:00Z", ACTGRID_CALL_LOG_TOKEN=TOKEN),               # = researcher
])
def test_malformed_or_unsafe_configuration_fails_closed(env):
    with pytest.raises(CallLogConfigError):
        config_from_env(env, TOKEN, NOW)


def test_expired_configuration_disables_log_with_warning(caplog):
    with caplog.at_level(logging.WARNING, "actgrid.api"):
        assert config_from_env(on(ACTGRID_CALL_LOG_EXPIRES="2026-12-05T11:00:00Z"), TOKEN, NOW) is None
    assert "has passed" in caplog.text


@pytest.mark.parametrize("leftover", [{"ACTGRID_CALL_LOG_EXPIRES": "2026-12-05T11:00:00Z"},
                                      {"ACTGRID_CALL_LOG_TOKEN": LOG_TOKEN}])
def test_leftover_settings_with_switch_off_do_not_stop_startup(leftover, caplog):
    with caplog.at_level(logging.WARNING, "actgrid.api"):
        assert config_from_env(leftover, TOKEN, NOW) is None
    assert "leftover" in caplog.text


def test_api_starts_after_expiry_and_route_is_absent(make_client):
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with make_client(on(ACTGRID_CALL_LOG_EXPIRES=past)) as c:      # forgotten cleanup: API must still start
        assert c.get("/api/health").status_code == 200
        assert c.get(PATH, headers=LOG_AUTH).status_code == 404


def test_half_configured_service_refuses_to_start(make_client):
    with pytest.raises(CallLogConfigError):
        make_client({"ACTGRID_CALL_LOG_REMOTE": "1"})


# ------------------------------------------------------------------ finding 4: separate read-only token
def test_route_absent_when_off(make_client):
    with make_client({}) as c:
        assert c.get(PATH, headers=LOG_AUTH).status_code == 404


def test_only_the_log_token_reads_the_log(make_client):
    with make_client(on()) as c:
        assert c.get(PATH).status_code == 401
        assert c.get(PATH, headers=RES_AUTH).status_code == 401          # researcher token refused here
        assert c.get(PATH, headers={"Authorization": "Bearer " + "x" * 40}).status_code == 401
        r = c.get(PATH, headers=LOG_AUTH)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in r.headers
        assert c.get(PATH, headers={**LOG_AUTH, "Origin": SITE}).headers.get("access-control-allow-origin") is None
        assert c.post(PATH, headers=LOG_AUTH).status_code == 404


def test_log_token_grants_no_researcher_permission(make_client):
    with make_client(on()) as c:
        assert c.get("/api/experiments", headers=LOG_AUTH).status_code in (200, 401)
        for path in ("/api/experiments/x/approve", "/api/experiments/x/run", "/api/experiments/x/publish",
                     "/api/experiments/x/reports"):
            assert c.post(path, headers=LOG_AUTH, json={"approved_by": "x"}).status_code == 401, path


# ------------------------------------------------------------------ finding 1: attribution and forgery
def test_records_accepted_session_calls_with_hashed_session_only(make_client):
    with make_client(on()) as c:
        sid = open_session(c)
        assert c.post("/status/mcp", json=call(), headers={**MCP, "mcp-session-id": sid}).status_code == 200
        body = c.get(PATH, headers=LOG_AUTH).json()
    assert [(e["endpoint"], e["tool"], e["session"]) for e in body["entries"]] == [
        ("status", "get_experiment_status", hashlib.sha256(sid.encode()).hexdigest())]
    assert all(set(e) == {"seq", "t", "endpoint", "tool", "session"} for e in body["entries"])
    text = json.dumps(body)
    assert "SECRET-ARGUMENT-VALUE" not in text and sid not in text


@pytest.mark.parametrize("headers", [
    {},                                                                  # no session
    {"mcp-session-id": "0" * 32},                                        # forged session ID
    {"User-Agent": "Mozilla/5.0 HeadlessChrome/140"},                    # User-Agent spoofing (old filter)
    {"mcp-session-id": "0" * 32, "User-Agent": "HeadlessChrome/140"},
])
def test_forged_or_sessionless_calls_are_not_recorded(make_client, headers):
    with make_client(on()) as c:
        for role in ("propose", "status", "analysis"):
            c.post(f"/{role}/mcp", json=call("validate_experiment"), headers={**MCP, **headers})
        assert entries(c) == []


def test_policy_rejected_calls_are_not_recorded(make_client):
    with make_client(on()) as c:
        sid = open_session(c)
        r = c.post("/status/mcp", json=call(), headers={**MCP, "mcp-session-id": sid,
                                                         "Origin": "https://evil.example", "Authorization": "Bearer x"})
        assert r.status_code == 403
        assert entries(c) == []


def test_unrelated_sessions_are_distinguishable(make_client):
    with make_client(on()) as c:
        mine, theirs = open_session(c), open_session(c)
        c.post("/status/mcp", json=call(), headers={**MCP, "mcp-session-id": theirs})
        c.post("/status/mcp", json=call(), headers={**MCP, "mcp-session-id": mine})
        own = {hashlib.sha256(mine.encode()).hexdigest()}
        assert [e for e in entries(c) if e["session"] in own] == [entries(c)[1]]


# ------------------------------------------------------------------ finding 5: body size before buffering
def test_oversized_body_with_length_is_refused_and_not_recorded(make_client):
    with make_client(on()) as c:
        sid = open_session(c)
        big = json.dumps(call(experiment_id="x" * 70_000))
        r = c.post("/status/mcp", content=big, headers={**MCP, "mcp-session-id": sid})
        assert r.status_code == 413 and entries(c) == []


async def _drive(app, path, chunks, method="POST", headers=()):
    sent, it = [], iter(chunks)

    async def receive():
        try:
            body = next(it)
            return {"type": "http.request", "body": body, "more_body": True}
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        sent.append(m)
    await app({"type": "http", "method": method, "path": path, "headers": list(headers)}, receive, send)
    return sent


def _state(clock=lambda: NOW.timestamp(), minutes=5):
    return CallLogState(CallLogConfig(NOW + timedelta(minutes=minutes), LOG_TOKEN), clock=clock)


@pytest.mark.anyio
async def test_chunked_oversized_body_is_refused_before_reaching_the_app():
    reached = []

    async def inner(scope, receive, send):
        reached.append(True)
    rec = CallRecorder(inner, _state(), max_body=1000)
    sent = await _drive(rec, "/status/mcp", [b"x" * 600, b"x" * 600, b"x" * 600])
    assert sent[0]["status"] == 413 and not reached


# ------------------------------------------------------------------ finding 2: restart detection
def test_each_process_instance_has_a_new_id(make_client):
    with make_client(on()) as c:
        first = c.get(PATH, headers=LOG_AUTH).json()["instance"]
    with make_client(on()) as c:                                         # a "restart": new app, empty log
        second = c.get(PATH, headers=LOG_AUTH).json()["instance"]
    assert len(first) == 32 and first != second


# ------------------------------------------------------------------ finding 5: expiry and overflow
async def _ok_app(scope, receive, send):
    await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"{}"})


SID_HEADER = [(b"mcp-session-id", b"abc")]


@pytest.mark.anyio
async def test_expiry_stops_recording_and_hides_route():
    clock = [NOW.timestamp()]
    state = _state(clock=lambda: clock[0])
    rec, route = CallRecorder(_ok_app, state, 64_000), None
    route = CallLogRoute(rec, state)
    await _drive(route, "/status/mcp", [json.dumps(call()).encode()], headers=SID_HEADER)
    assert len(state.entries) == 1
    clock[0] += 600
    await _drive(route, "/status/mcp", [json.dumps(call()).encode()], headers=SID_HEADER)
    assert len(state.entries) == 1
    sent = await _drive(route, PATH, [], "GET", [(b"authorization", f"Bearer {LOG_TOKEN}".encode())])
    assert sent[0]["status"] == 404


@pytest.mark.anyio
async def test_overflow_is_reported_not_truncated():
    state = _state()
    state.entries = [{"seq": i} for i in range(MAX_ENTRIES)]
    route = CallLogRoute(CallRecorder(_ok_app, state, 64_000), state)
    await _drive(route, "/status/mcp", [json.dumps(call()).encode()], headers=SID_HEADER)
    sent = await _drive(route, PATH, [], "GET", [(b"authorization", f"Bearer {LOG_TOKEN}".encode())])
    assert state.overflowed and sent[0]["status"] == 409


@pytest.mark.anyio
async def test_non_2xx_responses_are_not_recorded():
    async def refused(scope, receive, send):
        await receive()
        await send({"type": "http.response.start", "status": 404, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})
    state = _state()
    await _drive(CallRecorder(refused, state, 64_000), "/status/mcp", [json.dumps(call()).encode()], headers=SID_HEADER)
    assert state.entries == []
