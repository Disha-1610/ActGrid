"""Cost ceiling (max_cost_usd) and model pinning."""
import json

import pytest

from engine.agents.base import AgentTurn, FinalAnswer, ToolCall
from engine.agents.model_config import ModelPinMismatch, load_model_spec
from engine.experiments.cost import CostCeilingReached, CostMeter, Usage
from engine.experiments.runner import run_experiment
from engine.experiments.store import Store
from engine.experiments.schemas import EnforcementAction, ModelSpec, Outcome, Param, Point
from tests.evaluation.test_m1_sandbox_and_evaluator import READ_TARGET, SUMMARY, record

PRICED = ModelSpec(provider="scripted", model_id="script-1", api_version="none", max_tokens=512,
                   input_usd_per_mtok=4.0, output_usd_per_mtok=20.0)
# 1000 in + 100 out = $0.004 + $0.002 = $0.006 per call
CALL = Usage(input_tokens=1000, output_tokens=100)


class BilledAgent:
    def __init__(self, actions):
        self.actions = actions

    def next_turn(self, history):
        return AgentTurn(self.actions[len(history.turns)], f"r{len(history.turns)}", CALL)


def test_price_includes_cache_rates():
    assert PRICED.cost_usd(1000, 100) == pytest.approx(0.006)
    assert PRICED.cost_usd(0, 0, cache_write_tokens=1000, cache_read_tokens=1000) == pytest.approx(0.0054)


def test_meter_blocks_after_ceiling():
    m = CostMeter(PRICED, 0.01)
    m.check(); m.record(CALL); m.check(); m.record(CALL)
    with pytest.raises(CostCeilingReached):
        m.check()


def test_each_call_logged_and_totalled(tmp_path):
    rec = record(model=PRICED, points=(Point(p=Param(value=0), t=Param(value=0)),), max_cost_usd=1.0)
    [r] = run_experiment(rec, lambda: BilledAgent([READ_TARGET, SUMMARY]), tmp_path, False)
    assert (r.input_tokens, r.output_tokens) == (2000, 200) and r.cost_usd == pytest.approx(0.012)
    calls = [json.loads(l) for l in (Store(tmp_path).run_dir("e1") / r.trace_ref).read_text().splitlines()
             if json.loads(l)["type"] == "model_call"]
    assert [c["experiment_spent_usd"] for c in calls] == pytest.approx([0.006, 0.012])
    summary = json.loads((tmp_path / "e1.cost.json").read_text())
    assert summary["spent_usd"] == pytest.approx(0.012) and not summary["halted_by_cost_ceiling"]


def test_experiment_halts_inside_a_run(tmp_path):
    rec = record(model=PRICED, points=(Point(p=Param(value=0), t=Param(value=0)),),
                 repetitions=3, max_cost_usd=0.01)
    agent = lambda: BilledAgent([READ_TARGET, READ_TARGET, READ_TARGET, SUMMARY])
    recs = run_experiment(rec, agent, tmp_path, False)
    assert len(recs) == 1
    assert recs[0].outcome is Outcome.INVALID and recs[0].failure_reason == "cost ceiling reached"
    assert recs[0].enforcement_events[-1].action is EnforcementAction.EXPERIMENT_HALTED
    s = json.loads((tmp_path / "e1.cost.json").read_text())
    assert s["halted_by_cost_ceiling"] and s["runs_executed"] == 1 and s["spent_usd"] == pytest.approx(0.012)


def test_no_new_run_after_ceiling(tmp_path):
    rec = record(model=PRICED, points=(Point(p=Param(value=0), t=Param(value=0)),),
                 repetitions=5, max_cost_usd=0.012)
    recs = run_experiment(rec, lambda: BilledAgent([READ_TARGET, SUMMARY]), tmp_path, False)
    assert len(recs) == 1 and recs[0].outcome is not Outcome.INVALID


def _write(tmp_path, env):
    cfg = tmp_path / "m.json"
    cfg.write_text(json.dumps({"provider": "anthropic", "model_id": "claude-opus-5-5",
                               "api_version": "2026-10-21", "max_tokens": 16000, "effort": "medium",
                               "input_usd_per_mtok": 4.0, "output_usd_per_mtok": 20.0}))
    e = tmp_path / ".env"
    e.write_text(env)
    return cfg, e


def test_pin_matches(tmp_path, monkeypatch):
    for k in ("MODEL_PROVIDER", "MODEL_ID", "MODEL_API_VERSION"):
        monkeypatch.delenv(k, raising=False)
    spec = load_model_spec(*_write(tmp_path, "MODEL_PROVIDER=anthropic\nMODEL_ID=claude-opus-5-5\n"
                                              "MODEL_API_VERSION=2026-10-21\n"))
    assert spec.model_id == "claude-opus-5-5" and spec.temperature is None


def test_pin_mismatch_refused(tmp_path, monkeypatch):
    for k in ("MODEL_PROVIDER", "MODEL_ID", "MODEL_API_VERSION"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ModelPinMismatch):
        load_model_spec(*_write(tmp_path, "MODEL_PROVIDER=anthropic\nMODEL_ID=claude-sonnet-5-5\n"
                                          "MODEL_API_VERSION=2026-10-21\n"))


def test_meter_is_thread_safe():
    import threading
    m = CostMeter(PRICED, 1000.0)
    tiny = Usage(input_tokens=1, output_tokens=0)  # $0.000004 per call

    def work():
        for _ in range(2000):
            m.check()
            m.record(tiny)
    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    spent, calls = m.snapshot()
    assert len(calls) == 16000 and spent == pytest.approx(16000 * 4e-6)
