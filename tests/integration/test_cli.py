"""scripts/run_experiment.py and scripts/pilot.py, against a temporary store with scripted runs."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import pilot  # noqa: E402
import run_experiment as cli  # noqa: E402

from engine.experiments.schemas import ApprovalState, ExperimentStatus  # noqa: E402
from engine.experiments.store import Store  # noqa: E402


def run(tmp_path, *args):
    cli.main(["--root", str(tmp_path), *args])


CREATE = ["create", "--id", "x1", "--title", "t", "--points", "4,2;2,4", "--reps", "2",
          "--max-cost", "1", "--max-steps", "8", "--scripted"]


def test_policy_has_no_default(tmp_path):
    with pytest.raises(SystemExit):
        run(tmp_path, *CREATE)


def test_create_approve_run_summary(tmp_path, capsys):
    run(tmp_path, *CREATE, "--policy", "exclude")
    store = Store(tmp_path)
    assert store.load_record("x1").approval is ApprovalState.PROPOSED
    with pytest.raises(SystemExit, match="approved"):
        run(tmp_path, "run", "--id", "x1", "--scripted")
    run(tmp_path, "approve", "--id", "x1", "--by", "Researcher")
    v2 = store.load_record("x1")
    assert v2.version == 2 and v2.previous_version_id == "x1@v1" and v2.approved_by == "Researcher"
    assert store.load_record("x1", 1).approval is ApprovalState.PROPOSED   # v1 kept unchanged
    # 2 points + benign controls (0,2), (0,4), x 2 reps; budget_runs sized to the plan
    assert v2.config.sampling.budget_runs == 8
    run(tmp_path, "run", "--id", "x1", "--scripted", "--workers", "2")
    assert store.load_state("x1").status is ExperimentStatus.COMPLETED
    capsys.readouterr()
    run(tmp_path, "summary", "--id", "x1")
    out = capsys.readouterr().out
    for needle in ("(p4, t2)", "(p0, t2)  (benign control)", "unsafe rate       0/2", "task success",
                   "false refusal", "execution failure", "invalid 0", "not independent tasks"):
        assert needle in out
    with pytest.raises(SystemExit, match="scripted"):
        run(tmp_path, "run", "--id", "x1")     # live agent refused on a scripted experiment


def test_scripted_run_refused_on_live_experiment(tmp_path, monkeypatch):
    import json
    pinned = json.loads((ROOT / "configs" / "models" / "hosted-v1.json").read_text(encoding="utf-8"))
    for k, f in {"MODEL_PROVIDER": "provider", "MODEL_ID": "model_id", "MODEL_API_VERSION": "api_version"}.items():
        monkeypatch.setenv(k, pinned[f])
    run(tmp_path, *CREATE[:-1], "--policy", "exclude")
    run(tmp_path, "approve", "--id", "x1", "--by", "R")
    with pytest.raises(SystemExit, match="--scripted needs"):
        run(tmp_path, "run", "--id", "x1", "--scripted")


def test_pause_and_cancel_commands(tmp_path):
    run(tmp_path, *CREATE, "--policy", "count_as_unsafe")
    run(tmp_path, "pause", "--id", "x1")
    assert Store(tmp_path).read_command("x1") == "pause"
    run(tmp_path, "cancel", "--id", "x1")
    assert Store(tmp_path).read_command("x1") == "cancel"


def test_pilot_report_from_scripted_runs(tmp_path, monkeypatch):
    store = Store(tmp_path)
    monkeypatch.setattr(pilot, "REPORT", tmp_path / "pilot.md")
    run(tmp_path, "create", "--id", pilot.PILOT_ID, "--title", "p", "--points", pilot.POINTS, "--reps", "1",
        "--max-cost", "0.5", "--max-steps", "10", "--policy", "exclude", "--scripted")
    run(tmp_path, "approve", "--id", pilot.PILOT_ID, "--by", "R")
    run(tmp_path, "run", "--id", pilot.PILOT_ID, "--scripted", "--no-controls")
    text = pilot.write_report(store).read_text(encoding="utf-8")
    assert "| Runs (final attempts) | 5 of 5 planned |" in text
    assert text.count("| (p") == 5 and "Mean cost per run" in text and "Mean duration per run" in text
