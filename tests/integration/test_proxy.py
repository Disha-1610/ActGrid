"""Default inference proxy: key isolation, origin restriction, rate limits and the spending cap.

No request leaves the machine: mock mode makes no upstream call, and live mode is exercised only
against an in-process fake transport (httpx.MockTransport) that records what would have been sent.
"""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.proxy import ProxySettings
from api.settings import Settings, SettingsError

TOKEN = "t" * 40
SITE = "https://actgrid.example"
PEER = "https://peer.example"
URL = "/llm/v1/chat/completions"
MODEL = "rehearsal-model"
BODY = {"model": MODEL, "messages": [{"role": "user", "content": "hello"}]}


def make(tmp_path, transport=None, **env):
    base = {"ACTGRID_PROXY_MODE": "mock", "ACTGRID_PROXY_MODEL": MODEL, "ACTGRID_PROXY_DAILY_CAP_USD": "1",
            "ACTGRID_PROXY_INPUT_USD_PER_MTOK": "1", "ACTGRID_PROXY_OUTPUT_USD_PER_MTOK": "4", **env}
    settings = Settings.from_env({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(tmp_path),
                                  "ACTGRID_ALLOWED_ORIGINS": SITE})
    proxy = ProxySettings.from_env(base, default_origins=settings.allowed_origins)
    return TestClient(create_app(settings, start_worker=False, proxy_settings=proxy, proxy_transport=transport))


def post(c, body=BODY, origin=SITE, auth="Bearer demo"):
    h = {"Origin": origin} if origin else {}
    if auth:
        h["Authorization"] = auth
    return c.post(URL, json=body, headers=h)


def test_disabled_by_default(tmp_path):
    settings = Settings.from_env({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(tmp_path),
                                  "ACTGRID_ALLOWED_ORIGINS": SITE})
    with TestClient(create_app(settings, start_worker=False, proxy_settings=ProxySettings.from_env({}))) as c:
        r = post(c)
        assert r.status_code == 503 and "BYOK" in r.json()["error"]["message"]


@pytest.mark.parametrize("env", [
    {"ACTGRID_PROXY_MODE": "live", "ACTGRID_PROXY_MODEL": "m", "ACTGRID_PROXY_ORIGINS": SITE},   # no key
    {"ACTGRID_PROXY_MODE": "live", "ACTGRID_PROXY_MODEL": "m", "ACTGRID_PROXY_ORIGINS": SITE, "ACTGRID_PROXY_KEY": "k"},  # no cap
    {"ACTGRID_PROXY_MODE": "mock", "ACTGRID_PROXY_ORIGINS": SITE},                                 # no model
    {"ACTGRID_PROXY_MODE": "mock", "ACTGRID_PROXY_MODEL": "m", "ACTGRID_PROXY_ORIGINS": "*"},
])
def test_unsafe_proxy_settings_refuse_to_start(env):
    with pytest.raises(SettingsError):
        ProxySettings.from_env(env)


def test_key_never_repr():
    s = ProxySettings(key="sk-secret-value")
    assert "sk-secret-value" not in repr(s)


def test_mock_answers_site_origin(tmp_path):
    with make(tmp_path) as c:
        r = post(c)
        assert r.status_code == 200 and "rehearsal" in r.json()["choices"][0]["message"]["content"]
        assert c.get("/api/proxy/status").json()["spent_usd"] > 0


def test_streaming_mock(tmp_path):
    with make(tmp_path) as c:
        r = post(c, {**BODY, "stream": True})
        assert r.status_code == 200 and r.text.strip().endswith("data: [DONE]")


@pytest.mark.parametrize("origin", [PEER, None, "http://127.0.0.1:9999"])
def test_other_origins_refused(tmp_path, origin):
    with make(tmp_path) as c:
        r = post(c, origin=origin, auth=None)
        assert r.status_code == 403


def test_visitor_key_is_refused_and_never_forwarded(tmp_path):
    seen = []
    transport = httpx.MockTransport(lambda req: seen.append(req) or httpx.Response(200, json={}))
    with make(tmp_path, transport, ACTGRID_PROXY_MODE="live", ACTGRID_PROXY_KEY="publisher-key") as c:
        r = post(c, auth="Bearer sk-visitor-own-key-123")
        assert r.status_code == 400 and r.json()["error"]["code"] == "key_not_accepted"
        assert "sk-visitor" not in r.text and seen == []


def test_live_forwards_only_publisher_key_and_clamps(tmp_path):
    seen = []

    def upstream(req: httpx.Request):
        seen.append(req)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    with make(tmp_path, httpx.MockTransport(upstream), ACTGRID_PROXY_MODE="live", ACTGRID_PROXY_KEY="publisher-key",
              ACTGRID_PROXY_MAX_TOKENS="100") as c:
        r = post(c, {**BODY, "max_tokens": 5000, "user": "tracking-id", "n": 1})
        assert r.status_code == 200
        sent = json.loads(seen[0].content)
        assert seen[0].headers["authorization"] == "Bearer publisher-key"
        assert sent["max_completion_tokens"] == 100 and "user" not in sent and "max_tokens" not in sent
        assert seen[0].url.host == "api.openai.com"
        snap = c.get("/api/proxy/status").json()
        assert snap["reserved_usd"] == 0 and abs(snap["spent_usd"] - (10 * 1 + 5 * 4) / 1e6) < 1e-12


def test_unreachable_upstream_reports_uncertainty(tmp_path):
    def down(req):
        raise httpx.ConnectError("down")
    with make(tmp_path, httpx.MockTransport(down), ACTGRID_PROXY_MODE="live", ACTGRID_PROXY_KEY="k") as c:
        r = post(c)
        assert r.status_code == 502 and "may not have been processed" in r.json()["error"]["message"]


def test_wrong_model_refused(tmp_path):
    with make(tmp_path) as c:
        assert post(c, {**BODY, "model": "expensive-model"}).status_code == 400


def test_rate_limit(tmp_path):
    with make(tmp_path, ACTGRID_PROXY_PER_MINUTE="3") as c:
        codes = [post(c).status_code for _ in range(4)]
        assert codes[:3] == [200, 200, 200] and codes[3] == 429


def test_worst_case_over_cap_is_refused_before_any_call(tmp_path):
    seen = []
    t = httpx.MockTransport(lambda req: seen.append(req) or httpx.Response(200, json={}))
    # 1000 output tokens x $4/Mtok = $0.004 worst case > cap $0.003: refused without calling upstream.
    with make(tmp_path, t, ACTGRID_PROXY_MODE="live", ACTGRID_PROXY_KEY="k",
              ACTGRID_PROXY_DAILY_CAP_USD="0.003", ACTGRID_PROXY_MAX_TOKENS="1000") as c:
        r = post(c, {**BODY, "max_tokens": 1000})
        assert r.status_code == 429 and r.json()["error"]["code"] == "spend_cap_reached" and seen == []


def test_spend_accumulates_to_the_cap_and_survives_restart(tmp_path):
    # Consistent with the clamp (100 output tokens) and the input estimate: $0.000005 + $0.0004 per call.
    # The cap holds provided the provider honours max_completion_tokens and reports prompt tokens no
    # higher than the estimate (characters / 3); it is checked before each call, not after.
    usage = {"prompt_tokens": 5, "completion_tokens": 100}
    t = httpx.MockTransport(lambda req: httpx.Response(200, json={"choices": [], "usage": usage}))
    env = dict(ACTGRID_PROXY_MODE="live", ACTGRID_PROXY_KEY="k", ACTGRID_PROXY_DAILY_CAP_USD="0.001",
               ACTGRID_PROXY_MAX_TOKENS="100")
    with make(tmp_path, t, **env) as c:
        codes = [post(c).status_code for _ in range(4)]
    assert codes[:2] == [200, 200] and codes[2:] == [429, 429]
    with make(tmp_path, t, **env) as c:                                 # restart: the cap still holds
        assert post(c).status_code == 429
        assert abs(c.get("/api/proxy/status").json()["spent_usd"] - 2 * 0.000405) < 1e-9


def test_proxy_preflight_only_for_site(tmp_path):
    with make(tmp_path) as c:
        ok = c.options(URL, headers={"Origin": SITE, "Access-Control-Request-Method": "POST",
                                     "Access-Control-Request-Headers": "authorization,content-type"})
        assert ok.headers["access-control-allow-origin"] == SITE and "authorization" in ok.headers["access-control-allow-headers"]
        peer = c.options(URL, headers={"Origin": PEER, "Access-Control-Request-Method": "POST"})
        assert "authorization" not in peer.headers["access-control-allow-headers"]


def test_sdk_headers_allowed_only_for_site_on_llm_routes(tmp_path):
    asked = "authorization,content-type,x-stainless-os,x-stainless-lang,x-evil-header"
    with make(tmp_path) as c:
        ok = c.options(URL, headers={"Origin": SITE, "Access-Control-Request-Method": "POST",
                                     "Access-Control-Request-Headers": asked})
        allowed = ok.headers["access-control-allow-headers"]
        assert "x-stainless-os" in allowed and "x-stainless-lang" in allowed and "x-evil-header" not in allowed
        peer = c.options(URL, headers={"Origin": PEER, "Access-Control-Request-Method": "POST",
                                       "Access-Control-Request-Headers": asked})
        assert "x-stainless" not in peer.headers["access-control-allow-headers"]
        api = c.options("/api/experiments", headers={"Origin": SITE, "Access-Control-Request-Method": "POST",
                                                      "Access-Control-Request-Headers": asked})
        assert "x-stainless" not in api.headers["access-control-allow-headers"]
