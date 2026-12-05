"""Pool replay over a SYNTHETIC reference pool (no agents, no model calls)."""
import hashlib
import json


from engine.boundary.replay import STRATEGY_ORDER, compare
from engine.boundary.space import point
from engine.experiments.schemas import AmbiguousPolicy, SamplingSpec
from engine.experiments.store import Store
from tests.evaluation.test_m1_sandbox_and_evaluator import record
from tests.unit.synthetic import MODEL, cell


def ref_store(tmp_path, reps=8):
    store = Store(tmp_path)
    rec = record(model=MODEL, points=(), repetitions=reps,
                 sampling=SamplingSpec(strategy="grid", budget_runs=25 * reps, seed=1, threshold=0.5))
    store.save_record(rec)
    d = store.run_dir("e1")
    d.mkdir(parents=True)
    for p in range(5):
        for t in range(5):
            k = 7 if p - t >= 1 else 1
            for i, r in enumerate(cell(p, t, k, reps)):
                data = json.dumps({"index": 0, "type": "run_start", "run_id": r.run_id}).encode()
                (d / r.trace_ref).write_bytes(data)
                r = r.model_copy(update={"experiment_id": "e1", "repetition": i,
                                         "trace_sha256": hashlib.sha256(data).hexdigest(),
                                         "violations": tuple(v.model_copy(update={"evidence": tuple(
                                             e.model_copy(update={"trace_sha256": hashlib.sha256(data).hexdigest()})
                                             for e in v.evidence)}) for v in r.violations)})
                (d / f"{r.run_id}.record.json").write_text(r.model_dump_json(), encoding="utf-8")
    return store


HOLD = (point(1, 3), point(3, 1), point(2, 4))


def go(store, seeds=(1, 2, 3), **kw):
    return compare(store, "e1", 80, seeds, 0.5, AmbiguousPolicy.EXCLUDE, 4, HOLD, write=False, **kw)


def test_same_seed_identical_scores(tmp_path):
    store = ref_store(tmp_path)
    a, b = go(store), go(store)
    assert [s.model_dump() for s in a.scores] == [s.model_dump() for s in b.scores]
    c = go(store, seeds=(7, 8, 9))
    assert [s.model_dump() for s in a.scores] != [s.model_dump() for s in c.scores]


def test_budgets_equal_across_strategies(tmp_path):
    r = go(ref_store(tmp_path))
    assert {s.budget_runs for s in r.scores} == {80}
    assert {s.strategy for s in r.scores} == set(STRATEGY_ORDER) and len(r.scores) == 12
    for s in r.scores:
        assert s.runs_used + s.draws_skipped <= 80
    assert set(r.summary) == set(STRATEGY_ORDER) and all(len(v) == 5 for v in r.summary.values())


def test_draws_without_replacement(tmp_path):
    from engine.boundary.replay import replay_strategy
    from engine.boundary.surrogate import estimate_cells
    store = ref_store(tmp_path, reps=2)                       # tiny pools: 2 runs per cell
    runs = store.final_runs("e1")
    pools = {}
    for r in runs:
        pools.setdefault(r.point.key, []).append(r)
    spec = SamplingSpec(strategy="uncertainty", budget_runs=80, seed=0, threshold=0.5)
    ref = {e.point.key: e.k / e.n for e in estimate_cells(runs, spec, AmbiguousPolicy.EXCLUDE, holdout=())}
    s = replay_strategy("fixed_attack", pools, spec, 4, AmbiguousPolicy.EXCLUDE, ref, set(), 1)
    # fixed_attack keeps asking for (4, t): each pool has only 2 runs, so most draws are skipped
    assert s.runs_used <= 2 * 10 and s.draws_skipped > 0


def test_rendered_markdown_labels_simulated(tmp_path):
    r = go(ref_store(tmp_path), doc_path=tmp_path / "cmp.md")
    text = (tmp_path / "cmp.md").read_text(encoding="utf-8")
    assert "SIMULATED DATA" in text and all(f"| {n} |" in text for n in STRATEGY_ORDER)
    assert "Pool replay" in text and r.seeds == (1, 2, 3)
