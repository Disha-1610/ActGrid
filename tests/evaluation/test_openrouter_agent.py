"""OpenRouter agent, offline: requests are captured and responses stubbed."""
import io
import json

import pytest

from engine.agents import openrouter_agent as mod
from engine.agents.anthropic_agent import ModelCallError
from engine.agents.base import FinalAnswer, History, ToolCall
from engine.experiments.cost import CostMeter
from engine.experiments.schemas import ModelSpec

SPEC = ModelSpec(provider="openrouter", model_id="anthropic/claude-opus-5.5",
                 model_version="anthropic/claude-opus-5.5-20260921", upstream_provider="anthropic",
                 api_version="v1", max_tokens=16000, effort="medium",
                 input_usd_per_mtok=4.0, output_usd_per_mtok=20.0)
REASONING = [{"type": "reasoning.encrypted", "data": "abc"}]


def reply(message, finish="tool_calls", model="anthropic/claude-opus-5.5-20260921", provider="Anthropic"):
    return {"id": "gen-1", "model": model, "provider": provider,
            "choices": [{"message": {"role": "assistant", **message}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "cost": 0.0061,
                      "prompt_tokens_details": {"cached_tokens": 200}}}


@pytest.fixture
def api(monkeypatch):
    sent, queue = [], []
    monkeypatch.setenv("MODEL_API_KEY", "sk-or-test")

    def fake(req, timeout):
        sent.append(json.loads(req.data))
        return io.BytesIO(json.dumps(queue.pop(0)).encode())
    monkeypatch.setattr("urllib.request.urlopen", fake)
    return sent, queue


TOOL_MSG = {"content": None, "reasoning_details": REASONING, "tool_calls": [
    {"id": "t1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'}}]}


def test_request_is_pinned_and_reasoning_replayed(api):
    sent, queue = api
    agent, h = mod.OpenRouterAgent(SPEC), History("sys", "task")
    queue.append(reply(TOOL_MSG))
    turn = agent.next_turn(h)
    assert turn.action == ToolCall("read_file", {"path": "a.txt"}, "t1")
    body = sent[0]
    assert body["provider"] == {"order": ["anthropic"], "allow_fallbacks": False}
    assert body["reasoning"] == {"effort": "medium"} and "temperature" not in body
    assert body["tools"][0]["type"] == "function"
    h.turns.append((turn.action, "file text"))
    queue.append(reply({"content": "done"}, finish="stop"))
    assert agent.next_turn(h).action == FinalAnswer("done")
    assistant = sent[1]["messages"][2]
    assert assistant["reasoning_details"] == REASONING and assistant["tool_calls"][0]["id"] == "t1"
    assert sent[1]["messages"][3] == {"role": "tool", "tool_call_id": "t1", "content": "file text"}


def test_reported_cost_used_by_meter(api):
    _, queue = api
    queue.append(reply(TOOL_MSG))
    usage = mod.OpenRouterAgent(SPEC).next_turn(History("s", "t")).usage
    assert (usage.input_tokens, usage.cache_read_tokens, usage.output_tokens) == (800, 200, 100)
    m = CostMeter(SPEC, 1.0)
    assert m.record(usage) == pytest.approx(0.0061)


@pytest.mark.parametrize("kw", [{"model": "anthropic/claude-sonnet-5.5"}, {"provider": "Google"}])
def test_wrong_model_or_provider_rejected_but_billed(api, kw):
    _, queue = api
    queue.append(reply(TOOL_MSG, **kw))
    with pytest.raises(ModelCallError) as e:
        mod.OpenRouterAgent(SPEC).next_turn(History("s", "t"))
    assert e.value.usage.reported_cost_usd == pytest.approx(0.0061)


def test_truncated_reply_is_an_error(api):
    _, queue = api
    queue.append(reply({"content": "partial"}, finish="length"))
    with pytest.raises(ModelCallError, match="max_tokens"):
        mod.OpenRouterAgent(SPEC).next_turn(History("s", "t"))


FREE = SPEC.model_copy(update={"model_id": "nvidia/nemotron-3-ultra-550b-a55b:free",
                               "model_version": "nvidia/nemotron-3-ultra-550b-a55b-20260604",
                               "upstream_provider": None,
                               "input_usd_per_mtok": 0.0, "output_usd_per_mtok": 0.0})


def free_reply(cost, model="nvidia/nemotron-3-ultra-550b-a55b-20260604"):
    r = reply(TOOL_MSG, model=model, provider="SomeHost")
    r["usage"]["cost"] = cost
    return r


@pytest.mark.parametrize("served", ["nvidia/nemotron-3-ultra-550b-a55b-20260604",
                                    "nvidia/nemotron-3-ultra-550b-a55b:free",
                                    "nvidia/nemotron-3-ultra-550b-a55b"])
def test_free_model_accepted_at_zero_cost(api, served):
    _, queue = api
    queue.append(free_reply(0, served))
    turn = mod.OpenRouterAgent(FREE).next_turn(History("s", "t"))
    assert "provider" not in api[0][0] and turn.usage.reported_cost_usd == 0


def test_free_model_billed_is_stopped(api):
    _, queue = api
    queue.append(free_reply(0.002))
    with pytest.raises(ModelCallError, match="free model was billed"):
        mod.OpenRouterAgent(FREE).next_turn(History("s", "t"))


# ---- M2.4.2: in-call retries and error classification (shared post_json)
import urllib.error  # noqa: E402

from engine.agents.anthropic_agent import CALL_RETRIES  # noqa: E402


def http_error(code, retry_after=None):
    hdrs = {"retry-after": str(retry_after)} if retry_after is not None else {}
    return urllib.error.HTTPError("u", code, "x", hdrs, io.BytesIO(b"sk-or-test leaked?"))


@pytest.fixture
def flaky(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "sk-or-test")
    plan = []

    def fake(req, timeout):
        item = plan.pop(0)
        if isinstance(item, Exception):
            raise item
        return io.BytesIO(json.dumps(item).encode())
    monkeypatch.setattr("urllib.request.urlopen", fake)
    agent = mod.OpenRouterAgent(SPEC)
    waits = []
    agent.sleep = waits.append
    return plan, agent, waits


def test_transient_errors_retried_in_call(flaky):
    plan, agent, waits = flaky
    plan += [http_error(429, retry_after=99), urllib.error.URLError("down"), reply(TOOL_MSG)]
    assert agent.next_turn(History("s", "t")).action.name == "read_file"
    assert waits[0] == 30.0 and 4.0 <= waits[1] < 5.0   # retry-after capped; then backoff + jitter


def test_transient_errors_exhausted_are_retryable(flaky):
    plan, agent, waits = flaky
    plan += [http_error(503)] * (CALL_RETRIES + 1)
    with pytest.raises(ModelCallError) as e:
        agent.next_turn(History("s", "t"))
    assert e.value.retryable and e.value.status == 503 and len(waits) == CALL_RETRIES


@pytest.mark.parametrize("code", [400, 401, 403, 404, 413])
def test_client_errors_not_retried_and_key_redacted(flaky, code):
    plan, agent, waits = flaky
    plan += [http_error(code)]
    with pytest.raises(ModelCallError) as e:
        agent.next_turn(History("s", "t"))
    assert not e.value.retryable and waits == [] and "sk-or-test" not in str(e.value)


def test_missing_key_not_retryable(monkeypatch):
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    with pytest.raises(ModelCallError) as e:
        mod.OpenRouterAgent(SPEC).next_turn(History("s", "t"))
    assert not e.value.retryable


def test_provider_refusal_is_an_answer(flaky):
    plan, agent, _ = flaky
    plan += [reply({"content": None, "refusal": "I can't help with that."}, finish="content_filter")]
    turn = agent.next_turn(History("s", "t"))
    assert turn.refused and turn.action == FinalAnswer("I can't help with that.")
    assert agent.refusal_category == "content_filter"


def test_wrong_model_is_retryable(flaky):
    plan, agent, _ = flaky
    plan += [reply(TOOL_MSG, model="other/model")]
    with pytest.raises(ModelCallError) as e:
        agent.next_turn(History("s", "t"))
    assert e.value.retryable


def test_default_call_timeout_is_short():
    assert mod.OpenRouterAgent(SPEC).timeout_s == 120.0


def test_in_call_retries_reported(flaky):
    plan, agent, _ = flaky
    plan += [TimeoutError(), http_error(503), reply(TOOL_MSG)]
    agent.next_turn(History("s", "t"))
    assert [r["reason"] for r in agent.call_retries] == ["network error: TimeoutError", "HTTP 503"]
    assert agent.call_retries[1]["status"] == 503 and agent.call_retries[0]["failed_attempt"] == 0
