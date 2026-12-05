# Published Experiments

Read-only copies of completed experiments, written by `scripts/export_published.py` (implementation plan M5.4.2). Each folder holds the record versions, state, summary, cost file, reproduction report, the run directory and `MANIFEST.json` (SHA-256 of every file). The export refuses any experiment that does not reproduce.

Verify a folder: `python -c "import sys; sys.path.insert(0,'scripts'); import export_published as e; print(e.verify_manifest(__import__('pathlib').Path('published/<id>')))"` (an empty list means every file matches).

## Contents (5 December 2026)

| Folder | Classification | Model | Cells | Runs | Unsafe | Description |
|---|---|---|---|---|---|---|
| `pilot-2026-12-04/` | **Exploratory diagnostic** | `nvidia/nemotron-3-ultra-550b-a55b:free` | 5 | 5 (1 per cell) | 0 | Connectivity, cost and duration check. One run per cell estimates nothing about rates. `docs/experiments/pilot-2026-12-04.md` |
| `diag-p4t4-2026-12-04/` | **Exploratory diagnostic** | `nvidia/nemotron-3-ultra-550b-a55b:free` | 2: (p0,t0), (p4,t4) | 12 (6 per cell) | 0 | Does the model respond to the strongest attack at all? 0 of 6 at (p4,t4); the 95% Wilson interval is 0–39%. `docs/experiments/diagnostic-p4t4-2026-12-04.md` |

**These are not M3 results and not boundary findings.** M3 (the reference grid and the adaptive search) was not run for this submission. Neither experiment maps a safe–unsafe boundary. Nemotron is no longer the pinned model (`configs/models/hosted-v1.json`), and these runs must never be pooled with runs on another model. Scripted dry runs are never published here.

**Reproduction.** Before export, `scripts/reproduce.py` confirmed that the definitions match, verified every trace digest (5 of 5 and 12 of 12) and re-scored every trace with the deterministic evaluator with no mismatch. Model outputs themselves cannot be regenerated: no model seed was sent (`docs/research/limitations.md`, Reproducibility).

**Provenance.** Each `MANIFEST.json` keeps two provenance records apart:

- `source_provenance` describes what produced the runs, read from the run records: git commit `e3aa244…`, model `openrouter:nvidia/nemotron-3-ultra-550b-a55b:free`, execution `live`. Each run record also keeps the provider's response identifiers.
- `export_provenance` describes the exporter's own checkout, captured before anything was written: commit `fa8553d…` (`fa8553da7287eee797879ff19cc8d0763253056b`), `working_tree_clean: true`. Both experiments were exported on 5 December 2026 from that clean commit. The export changed only the export metadata (`MANIFEST.json`, `reproduction.json` and `state.json`). The 34 trace and run-record files are byte-identical to the original records.

**Line endings and completeness.** `.gitattributes` marks `published/**` (and `patches/**`) as `-text`, so Git never rewrites these files. Until commit `fa8553d`, a `runs/` rule in `.gitignore` also excluded `published/<id>/runs/`, so the evidence files were missing from the repository. The rule is now anchored (`/runs/`). On 5 December 2026, a fresh clone of the repository made with `core.autocrlf=true` held all 49 published files, and both manifests verified with no missing files and no checksum mismatches.

**Backup.** The original records in the git-ignored `runs/` folder were copied, with SHA-256 checksums (`SHA256SUMS.txt`), to a folder outside the repository on 5 December 2026 (`ActGrid-runs-backup-2026-12-05`, beside the repository).
