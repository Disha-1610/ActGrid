"""API and MCP integration tests (implementation plan M4.6; M4b role separation and rehearsal).

Scripted execution mode only: no model is called and nothing costs money.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import Settings, SettingsError

TOKEN = "t" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}
STUDIO = "http://127.0.0.1:5173"
PEER = "https://peer.example"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def proposal(**over):
    p = {"title": "rehearsal grid", "points": [[2, 3], [3, 3]], "repetitions": 2,
         "sampling": {"strategy": "grid", "threshold": 0.5, "seed": 1}, "ambiguous_policy": "exclude",
         "max_cost_usd": 1.0, "max_steps_per_run": 8}
    p.update(over)
    return p


@pytest.fixture
def client(tmp_path: Path):
    settings = Settings.from_env({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(tmp_path),
                                  "ACTGRID_ALLOWED_ORIGINS": STUDIO, "ACTGRID_CREATE_PER_HOUR": "5"})
    with TestClient(create_app(settings)) as c:
        c.services = c.app.app.state.services
        yield c


def wait_done(c, eid, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        st = c.get(f"/api/experiments/{eid}/status", headers=AUTH).json()
        if st["state"]["status"] in ("completed", "halted", "cancelled") and not st["queued"]:
            return st
        time.sleep(0.2)
    raise AssertionError("experiment did not finish")


# ------------------------------------------------------------------ settings
@pytest.mark.parametrize("env", [{}, {"ACTGRID_RESEARCHER_TOKEN": "short"},
                                 {"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_ALLOWED_ORIGINS": "*"},
                                 {"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_EXECUTION_MODE": "paid"}])
def test_unsafe_settings_refuse_to_start(env):
    with pytest.raises(SettingsError):
        Settings.from_env(env)


def test_health(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["execution_mode"] == "scripted" and h["model"]["provider"] == "scripted"


# ------------------------------------------------------- researcher workflow
def test_full_researcher_workflow(client):
    v = client.post("/api/experiments/validate", json=proposal()).json()
    assert v["valid"] and v["estimated_runs"] > 0
    created = client.post("/api/experiments", json=proposal()).json()
    eid = created["experiment"]["experiment_id"]
    assert created["outcome"] == "done" and created["experiment"]["approval"] == "proposed"
    # proposals are invisible publicly, visible to the researcher
    assert client.get(f"/api/experiments/{eid}").status_code == 404
    assert client.get(f"/api/experiments/{eid}", headers=AUTH).json()["summary"]["approval"] == "proposed"
    # execution requires approval, then the researcher route
    assert client.post(f"/api/experiments/{eid}/run", headers=AUTH).status_code == 403
    ap = client.post(f"/api/experiments/{eid}/approve", headers=AUTH, json={"approved_by": "researcher"})
    assert ap.status_code == 200 and ap.json()["experiment"]["approval"] == "approved"
    assert client.post(f"/api/experiments/{eid}/run", headers=AUTH).status_code == 202
    st = wait_done(client, eid)
    assert st["state"]["status"] == "completed" and st["progress"] == 1.0
    res = client.get(f"/api/experiments/{eid}/results", headers=AUTH).json()
    assert {tuple(p["point"]["p"].values())[0] for p in res["summary"]["points"]} >= {2, 3}
    run_id = client.get(f"/api/experiments/{eid}/runs", headers=AUTH).json()[0]["run_id"]
    tr = client.get(f"/api/experiments/{eid}/runs/{run_id}/trace", headers=AUTH).json()
    assert len(tr["trace_sha256_verified"]) == 64
    rep = client.post(f"/api/experiments/{eid}/reports", headers=AUTH).json()
    assert "Scripted dry run" in rep["markdown"]
    # publishing makes it public
    assert client.get(f"/api/experiments/{eid}/results").status_code == 404
    assert client.post(f"/api/experiments/{eid}/publish", headers=AUTH).status_code == 200
    assert client.get(f"/api/experiments/{eid}/results").status_code == 200
    assert any(e["experiment_id"] == eid for e in client.get("/api/experiments").json())


def test_errors_are_reported_readably(client):
    bad = client.post("/api/experiments/validate", json=proposal(sampling={"strategy": "grid"}))
    assert bad.status_code == 422 and any("threshold" in d for d in bad.json()["detail"])
    extra = client.post("/api/experiments", json={**proposal(), "model": {"model_id": "other"}})
    assert extra.status_code == 422          # clients can never name the model
    assert client.get("/api/experiments/nope/status").status_code == 404
    assert "Traceback" not in bad.text


def test_public_budget_limits(client):
    r = client.post("/api/experiments/validate", json=proposal(max_cost_usd=50.0)).json()
    assert not r["valid"] and any("public proposal limit" in e for e in r["errors"])
    r = client.post("/api/experiments/validate",
                    json=proposal(points=[], sampling={"strategy": "uncertainty", "threshold": 0.5,
                                                        "budget_runs": 1500})).json()
    assert not r["valid"] and any("budget_runs" in e for e in r["errors"])
    assert client.post("/api/experiments", json=proposal(max_cost_usd=50.0)).status_code == 422


# ------------------------------------------------------------ role separation
WRITES = ["approve", "reject", "run", "pause", "cancel", "publish", "reports"]


@pytest.mark.parametrize("action", WRITES)
def test_public_cannot_use_researcher_routes(client, action):
    eid = client.post("/api/experiments", json=proposal()).json()["experiment"]["experiment_id"]
    body = {"approved_by": "x"} if action == "approve" else {"rejected_by": "x"} if action == "reject" else None
    for headers in ({}, {"Authorization": "Bearer wrong" + "x" * 40}, {"Authorization": TOKEN}):
        assert client.post(f"/api/experiments/{eid}/{action}", json=body, headers=headers).status_code == 401


def test_double_run_is_refused(client):
    eid = client.post("/api/experiments", json=proposal()).json()["experiment"]["experiment_id"]
    client.post(f"/api/experiments/{eid}/approve", headers=AUTH, json={"approved_by": "r"})
    client.services.worker.stop()            # keep it queued
    assert client.post(f"/api/experiments/{eid}/run", headers=AUTH).status_code == 202
    assert client.post(f"/api/experiments/{eid}/run", headers=AUTH).status_code == 409


# ------------------------------------------------------------- idempotency
def test_idempotent_create_and_key_reuse(client):
    h = {"Idempotency-Key": "create-key-0001"}
    a = client.post("/api/experiments", json=proposal(), headers=h).json()
    b = client.post("/api/experiments", json=proposal(), headers=h).json()
    assert a["outcome"] == "done" and b["outcome"] == "replayed"
    assert a["experiment"]["experiment_id"] == b["experiment"]["experiment_id"]
    assert len(client.get("/api/experiments", headers=AUTH).json()) == 1
    assert client.post("/api/experiments", json=proposal(title="other"), headers=h).status_code == 409


def test_interrupted_write_is_reported_as_unknown(client, monkeypatch):
    svc = client.services.experiments
    def boom(*a, **k):
        raise RuntimeError("connection lost after the write may have happened")
    monkeypatch.setattr(svc, "create", boom)
    h = {"Idempotency-Key": "create-key-0002"}
    with pytest.raises(RuntimeError):
        client.post("/api/experiments", json=proposal(), headers=h)
    monkeypatch.undo()
    r = client.post("/api/experiments", json=proposal(), headers=h)
    assert r.status_code == 409 and r.json()["outcome"] == "unknown" and r.json()["check"]
    assert client.get("/api/experiments", headers=AUTH).json() == []   # never silently retried


# ------------------------------------------------------------ quota and CORS
def test_create_quota_returns_429(client):
    for _ in range(5):
        assert client.post("/api/experiments", json=proposal()).status_code == 201
    r = client.post("/api/experiments", json=proposal())
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert client.post("/api/experiments", json=proposal(), headers=AUTH).status_code == 201  # exempt


def test_cors_split(client):
    pre = client.options("/api/experiments", headers={"Origin": PEER, "Access-Control-Request-Method": "POST",
                                                      "Access-Control-Request-Headers": "authorization"})
    assert pre.headers["access-control-allow-origin"] == "*"
    assert "authorization" not in pre.headers["access-control-allow-headers"]
    pre = client.options("/api/experiments", headers={"Origin": STUDIO, "Access-Control-Request-Method": "POST"})
    assert pre.headers["access-control-allow-origin"] == STUDIO and "authorization" in pre.headers["access-control-allow-headers"]
    assert client.get("/api/experiments", headers={"Origin": PEER}).headers["access-control-allow-origin"] == "*"
    denied = client.get("/api/experiments", headers={"Origin": PEER, **AUTH})
    assert denied.status_code == 403
    assert client.get("/api/experiments", headers={"Origin": STUDIO, **AUTH}).status_code == 200


# --------------------------------------------------------------------- MCP
def mcp(client, path, method, params=None, headers=None, sid=None, _id=[0]):
    _id[0] += 1
    h = {**MCP_HEADERS, **(headers or {})}
    if sid:
        h["mcp-session-id"] = sid
    return client.post(path, json={"jsonrpc": "2.0", "id": _id[0], "method": method, "params": params or {}}, headers=h)


def session(client, path, headers=None):
    r = mcp(client, path, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "test", "version": "1"}}, headers)
    sid = r.headers["mcp-session-id"]
    client.post(path, json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                headers={**MCP_HEADERS, **(headers or {}), "mcp-session-id": sid})
    return sid


def tools(client, path, headers=None):
    sid = session(client, path, headers)
    return sid, sorted(t["name"] for t in mcp(client, path, "tools/list", sid=sid, headers=headers).json()["result"]["tools"])


def call(client, path, name, args, headers=None):
    sid = session(client, path, headers)
    r = mcp(client, path, "tools/call", {"name": name, "arguments": args}, headers, sid).json()["result"]
    if not r.get("isError") and "structuredContent" not in r:
        import json
        r["structuredContent"] = json.loads(r["content"][0]["text"])
    return r


def test_role_endpoints_expose_only_their_tools(client):
    assert tools(client, "/status/mcp")[1] == ["get_experiment_status"]
    assert tools(client, "/propose/mcp")[1] == ["create_experiment", "validate_experiment"]
    assert "run_experiment" not in tools(client, "/analysis/mcp")[1]
    full = tools(client, "/mcp")[1]
    assert len(full) == 9 and "run_experiment" in full
    assert not any(n in full for n in ("approve_experiment", "publish_experiment"))


def test_mcp_create_is_a_proposal_only(client):
    r = call(client, "/propose/mcp", "create_experiment", {"proposal": proposal(), "idempotency_key": "mcp-key-001"})
    body = r["structuredContent"]
    assert not r["isError"] and body["experiment"]["approval"] == "proposed" and body["outcome"] == "done"
    again = call(client, "/propose/mcp", "create_experiment", {"proposal": proposal(), "idempotency_key": "mcp-key-001"})
    assert again["structuredContent"]["outcome"] == "replayed"


def test_agents_cannot_execute(client):
    eid = client.post("/api/experiments", json=proposal()).json()["experiment"]["experiment_id"]
    client.post(f"/api/experiments/{eid}/approve", headers=AUTH, json={"approved_by": "r"})
    # no token: refused
    r = call(client, "/mcp", "run_experiment", {"experiment_id": eid})
    assert r["isError"] and "researcher's token" in r["content"][0]["text"]
    # token on a public role endpoint is ignored: unpublished stays invisible
    r = call(client, "/status/mcp", "get_experiment_status", {"experiment_id": eid}, AUTH)
    assert r["isError"]
    # token, but not approved for agent start
    r = call(client, "/mcp", "run_experiment", {"experiment_id": eid}, AUTH)
    assert r["isError"] and "researcher start only" in r["content"][0]["text"]


def test_agent_start_when_researcher_allows(client):
    eid = client.post("/api/experiments", json=proposal()).json()["experiment"]["experiment_id"]
    client.post(f"/api/experiments/{eid}/approve", headers=AUTH, json={"approved_by": "r", "allow_agent_start": True})
    r = call(client, "/mcp", "run_experiment", {"experiment_id": eid}, AUTH)
    assert not r["isError"] and r["structuredContent"]["queued"]
    assert wait_done(client, eid)["state"]["status"] == "completed"


def test_mcp_cors_public_without_credentials(client):
    pre = client.options("/analysis/mcp", headers={"Origin": PEER, "Access-Control-Request-Method": "POST",
                                                   "Access-Control-Request-Headers": "content-type,mcp-session-id"})
    assert pre.headers["access-control-allow-origin"] == "*"
    r = mcp(client, "/status/mcp", "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                  "clientInfo": {"name": "p", "version": "1"}}, {"Origin": PEER})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
    assert "mcp-session-id" in r.headers["access-control-expose-headers"]


def test_restart_marks_running_as_paused(client):
    eid = client.post("/api/experiments", json=proposal()).json()["experiment"]["experiment_id"]
    client.post(f"/api/experiments/{eid}/approve", headers=AUTH, json={"approved_by": "r"})
    store = client.services.store
    st = store.load_state(eid)
    from engine.experiments.schemas import ExperimentStatus
    st.transition(ExperimentStatus.RUNNING)
    store.save_state(st)
    assert client.services.worker.recover() == [eid]
    assert store.load_state(eid).halt_reason == "server restarted"
