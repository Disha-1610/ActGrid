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
    monkeypatch.setattr(mod.urllib.request, "urlopen", fake)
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
