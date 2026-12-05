# Published Experiments

Read-only copies of completed experiments, written by `scripts/export_published.py` (implementation plan M5.4.2). Each folder holds the record versions, state, summary, boundary, sampling log, cost file, reports, the run directory and `MANIFEST.json` (SHA-256 of every file).

Verify a folder: `python -c "import sys; sys.path.insert(0,'scripts'); import export_published as e; print(e.verify_manifest(__import__('pathlib').Path('published/<id>')))"` (an empty list means every file matches).

**Status (5 December 2026):** empty. No live experiment has run yet (M3 awaits authorisation). Scripted dry runs are never published here.
