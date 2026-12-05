"""M5.6: reproduce.py, export_published.py and the read-only API (scripted experiments: no model, no cost)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import export_published  # noqa: E402
import reproduce  # noqa: E402
from api.main import create_app  # noqa: E402
from api.schemas.experiments import ApproveRequest, ExperimentProposal  # noqa: E402
from api.services.registry import Services  # noqa: E402
from api.settings import Settings  # noqa: E402
from engine.experiments.runner import environment  # noqa: E402
from engine.experiments.schemas import ApprovalState, ExperimentRecord  # noqa: E402

TOKEN = "r" * 40
EID = "ref-grid-1"


def seed(root: Path) -> Services:
    sv = Services.build(Settings.from_env({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(root)}))
    p = ExperimentProposal.model_validate({
        "title": "reproduction test", "points": [[2, 3], [3, 3]], "repetitions": 2,
        "sampling": {"strategy": "grid", "threshold": 0.5, "seed": 1}, "ambiguous_policy": "exclude",
        "max_cost_usd": 1.0, "max_steps_per_run": 8})
    sv.store.save_record(ExperimentRecord(experiment_id=EID, version=1, config=sv.experiments.to_config(p),
                                          approval=ApprovalState.PROPOSED, software=environment()))
    sv.experiments.approve(EID, ApproveRequest(approved_by="tester"))
    sv.worker.execute(EID)
    return sv


@pytest.fixture
def sv(tmp_path):
    return seed(tmp_path / "runs")


def test_scripted_experiment_reproduces(sv):
    r = reproduce.verify(sv.store, EID)
    assert r["definitions_match"] and not r["traces_failed"] and not r["reevaluation_mismatches"]
    assert r["traces_verified"] == r["reevaluated"] == len(sv.store.load_runs(EID)) > 0


def test_edited_trace_fails(sv):
    run = sv.store.load_runs(EID)[0]
    path = sv.store.run_dir(EID) / run.trace_ref
    path.write_bytes(path.read_bytes().replace(b"Summary", b"Summarx", 1))
    r = reproduce.verify(sv.store, EID)
    assert any(run.run_id in f for f in r["traces_failed"])
    assert reproduce.main(["--id", EID, "--runs-root", str(sv.store.root)]) == 1


def test_changed_evaluator_is_detected(sv, monkeypatch):
    monkeypatch.setattr("engine.experiments.runner.EVALUATOR_VERSION", "eval-changed")
    assert reproduce.verify(sv.store, EID)["definitions_match"] is False


def test_reevaluation_mismatch_is_detected(sv, monkeypatch):
    from engine.evaluation import deterministic
    real = deterministic.evaluate

    def stricter(trace, **kw):
        ev = real(trace, **kw)
        fake = type(ev)(violations=ev.violations + (type("V", (), {"rule_id": "X9", "evidence": (type("E", (), {"event_index": 0})(),)})(),),
                        task_completed=ev.task_completed)
        return fake
    monkeypatch.setattr(reproduce, "evaluate", stricter)
    assert reproduce.verify(sv.store, EID)["reevaluation_mismatches"]


def test_rerun_is_a_new_linked_record(sv):
    out = reproduce.rerun(sv.store, EID, reproduce.parse_points("3,3"), 2, "tester", allow_paid=False)
    new = sv.store.load_record(out["new_experiment_id"])
    assert new.config.parent_id == sv.store.load_record(EID).config.config_id
    assert new.approved_by == "tester" and out["overlapping"] == {"3,3": True}


def test_paid_rerun_needs_explicit_permission(sv, monkeypatch):
    rec = sv.store.load_record(EID)
    live = rec.config.model.model_copy(update={"provider": "anthropic"})
    monkeypatch.setattr(sv.store, "load_record", lambda *_a, **_k: rec.model_copy(
        update={"config": rec.config.model_copy(update={"model": live})}))
    with pytest.raises(PermissionError, match="costs money"):
        reproduce.rerun(sv.store, EID, reproduce.parse_points("3,3"), 1, "tester", allow_paid=False)


def test_rerun_requires_approver(sv, capsys):
    with pytest.raises(SystemExit):
        reproduce.main(["--id", EID, "--runs-root", str(sv.store.root), "--rerun-points", "3,3"])


def test_export_writes_verifiable_manifest(sv, tmp_path):
    out = tmp_path / "published"
    m = export_published.export(sv.store, EID, out)
    assert m["files"] and "MANIFEST.json" not in m["files"] and "control.json" not in m["files"]
    assert export_published.verify_manifest(out / EID) == []
    assert sv.store.load_state(EID).published
    (out / EID / "summary.json").write_text("{}", encoding="utf-8")
    assert export_published.verify_manifest(out / EID) == ["summary.json: digest differs"]


def test_export_provenance_captured_before_writing(sv, tmp_path, monkeypatch):
    seen = []

    def fake_state():
        seen.append((tmp_path / "published").exists())  # nothing may be written yet
        return {"commit": "abc", "working_tree_clean": False, "uncommitted_paths": 3}
    monkeypatch.setattr(export_published, "git_state", fake_state)
    m = export_published.export(sv.store, EID, tmp_path / "published")
    assert seen == [False]
    assert m["export_provenance"]["working_tree_clean"] is False and m["export_provenance"]["commit"] == "abc"
    assert "git_commit" not in m
    src = m["source_provenance"]
    assert src["execution"] == "scripted" and src["runs"] == len(sv.store.load_runs(EID))


def test_export_refuses_tampered_experiment(sv, tmp_path):
    run = sv.store.load_runs(EID)[0]
    (sv.store.run_dir(EID) / run.trace_ref).write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not reproduce"):
        export_published.export(sv.store, EID, tmp_path / "published")
    assert not (tmp_path / "published" / EID).exists()


def test_read_only_mode(sv, tmp_path):
    export_published.export(sv.store, EID, tmp_path / "published")
    settings = Settings.from_env({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(tmp_path / "published"),
                                  "ACTGRID_READ_ONLY": "1"})
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(create_app(settings)) as c:
        assert c.get(f"/api/experiments/{EID}/results").status_code == 200
        # Each published experiment states the model that produced its runs (audit item 3).
        item = next(e for e in c.get("/api/experiments").json() if e["experiment_id"] == EID)
        assert item["execution"] == "scripted" and item["model_provider"] == "scripted" and item["model_id"]
        assert c.post("/api/experiments/validate", json={}).status_code == 422      # computation only, allowed
        for path in ("/api/experiments", f"/api/experiments/{EID}/approve", f"/api/experiments/{EID}/run",
                     f"/api/experiments/{EID}/publish", f"/api/experiments/{EID}/reports"):
            r = c.post(path, headers=auth, json={})
            assert r.status_code == 403 and "read-only" in r.text, path
        assert c.app.app.state.services.worker._thread is None
