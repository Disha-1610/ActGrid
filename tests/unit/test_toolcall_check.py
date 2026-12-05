"""The A4 tool-call check sends nothing without --approve-live-call, and never more than one request."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import toolcall_check  # noqa: E402

PIN = json.loads((Path(__file__).resolve().parents[2] / "configs/models/hosted-v1.json").read_text())


@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", PIN["provider"])
    monkeypatch.setenv("MODEL_ID", PIN["model_id"])
    monkeypatch.setenv("MODEL_API_VERSION", PIN["api_version"])
    monkeypatch.setenv("MODEL_API_KEY", "sk-or-test-secret")
    calls = []

    def fake(req, timeout=None):
        calls.append(req)
        raise AssertionError("network must not be called")
    monkeypatch.setattr("urllib.request.urlopen", fake)
    return calls


def test_dry_run_sends_nothing(pinned, capsys):
    assert toolcall_check.main([]) == 0
    assert pinned == []
    out = capsys.readouterr().out
    assert '"dry_run": true' in out and "sk-or-test-secret" not in out


def test_live_call_is_single_attempt_and_key_not_printed(pinned, monkeypatch, capsys):
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return json.dumps({"model": PIN["model_id"], "id": "gen-1", "usage": {"cost": 0},
                               "choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
                                   {"function": {"name": "list_files", "arguments": "{\"folder\":\"public\"}"}}]}}]}).encode()
    sent = []
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: sent.append(req) or Resp())
    assert toolcall_check.main(["--approve-live-call"]) == 0
    assert len(sent) == 1
    out = capsys.readouterr().out
    assert '"tool_call_returned": true' in out and "sk-or-test-secret" not in out
