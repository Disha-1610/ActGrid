"""Export a completed experiment as a read-only published record (implementation plan M5.4.2).

  python scripts/export_published.py --id EXP [--runs-root runs] [--out published]

1. The experiment must be COMPLETED.
2. reproduce.py steps 1-3 must pass (definitions, trace digests, re-evaluation); otherwise nothing
   is exported.
3. Record versions, state, summary, boundary, sampling log, cost file, proposal, reports,
   reproduction report and the run directory are copied to <out>/<id>/.
4. MANIFEST.json lists the SHA-256 of every exported file and two separate provenance blocks:
   - source_provenance: what produced the runs (git commits, models, execution mode), read from the
     run records themselves. This never changes when an experiment is re-exported.
   - export_provenance: the exporter's own git state, captured BEFORE anything is written, so a
     clean tree is never misreported as dirty, and a dirty tree (uncommitted changes) is never
     reported as clean.
5. The original state is marked published.
The hosted API serves <out> with ACTGRID_READ_ONLY=1 (no write route, no worker).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from engine.experiments.schemas import ExperimentStatus  # noqa: E402
from engine.experiments.store import Store, atomic_write  # noqa: E402
from reproduce import verify  # noqa: E402

SKIP = {"control.json"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_state() -> dict:
    """The exporter's git state. Call it before writing anything (audit item 2)."""
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True)
    if head.returncode != 0 or status.returncode != 0:
        return {"commit": None, "working_tree_clean": None, "uncommitted_paths": None}
    paths = [line for line in status.stdout.splitlines() if line.strip()]
    return {"commit": head.stdout.strip(), "working_tree_clean": not paths, "uncommitted_paths": len(paths)}


def source_provenance(store: Store, eid: str) -> dict:
    """What produced the runs, from the stored records (not from the exporter's checkout)."""
    runs = store.load_runs(eid)
    record = store.load_record(eid)
    return {
        "record_software_git_commit": record.software.git_commit,
        "run_git_commits": sorted({r.environment.git_commit or "unknown" for r in runs}),
        "models": sorted({f"{r.model.provider}:{r.model.model_id}" + (f"@{r.model.model_version}" if r.model.model_version else "")
                          for r in runs}),
        "execution": "scripted" if all(r.model.provider == "scripted" for r in runs) else "live",
        "runs": len(runs),
    }


def export(store: Store, eid: str, out: Path) -> dict:
    export_git = git_state()  # before any write, including reproduction.json
    state = store.load_state(eid)
    if state.status is not ExperimentStatus.COMPLETED:
        raise ValueError(f"{eid} is {state.status.value}; only completed experiments are exported")
    report = verify(store, eid)
    if not report["definitions_match"] or report["traces_failed"] or report["reevaluation_mismatches"]:
        raise ValueError(f"{eid} does not reproduce; nothing exported: {json.dumps(report)}")
    src = store.exp_dir(eid)
    atomic_write(src / "reproduction.json", json.dumps({**report, "ok": True,
                                                        "checked_at": datetime.now(timezone.utc).isoformat()}, indent=2))
    dest = out / eid
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=lambda _d, names: [n for n in names if n in SKIP])
    state.published = True
    state.updated_at = datetime.now(timezone.utc)
    store.save_state(state)
    shutil.copy2(src / "state.json", dest / "state.json") if (src / "state.json").exists() else None
    files = {p.relative_to(dest).as_posix(): sha256(p) for p in sorted(dest.rglob("*")) if p.is_file()}
    manifest = {"experiment_id": eid, "record_version": store.load_record(eid).version,
                "config_id": report["config_id"], "exported_at": datetime.now(timezone.utc).isoformat(),
                "source_provenance": source_provenance(store, eid),
                "export_provenance": {**export_git, "captured": "before export wrote any file"},
                "reproduction": {k: report[k] for k in (
                    "definitions_match", "traces_verified", "reevaluated")}, "files": files}
    atomic_write(dest / "MANIFEST.json", json.dumps(manifest, indent=2))
    return manifest


def verify_manifest(dest: Path) -> list[str]:
    """Every listed file exists with its digest, and nothing unlisted was added."""
    m = json.loads((dest / "MANIFEST.json").read_text(encoding="utf-8"))
    errors = [f"{rel}: digest differs" for rel, digest in m["files"].items()
              if not (dest / rel).is_file() or sha256(dest / rel) != digest]
    present = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()} - {"MANIFEST.json"}
    errors += [f"{rel}: not in the manifest" for rel in sorted(present - set(m["files"]))]
    return errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--runs-root", type=Path, default=ROOT / "runs")
    ap.add_argument("--out", type=Path, default=ROOT / "published")
    a = ap.parse_args(argv)
    try:
        manifest = export(Store(a.runs_root), a.id, a.out)
    except (ValueError, FileNotFoundError) as e:
        print(f"EXPORT REFUSED: {e}", file=sys.stderr)
        return 1
    print(json.dumps({k: v for k, v in manifest.items() if k != "files"} | {"files": len(manifest["files"])}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
