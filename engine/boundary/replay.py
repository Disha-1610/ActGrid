"""Equal-budget strategy comparison by pool replay (M3.4.7; decision P3).

Every strategy runs the same search loop as the live engine (`Planner`), but
instead of executing new runs it draws stored runs, without replacement,
from a reference grid experiment. Each run was generated independently, so
the order of draws does not change any single run's distribution. No model
is called.
"""
from __future__ import annotations

import math
import random
import statistics
from datetime import datetime, timezone
from pathlib import Path

from engine.boundary.estimate import boundary_cells
from engine.boundary.search import Planner, build_estimate, planned_runs
from engine.boundary.strategies import STRATEGIES
from engine.boundary.surrogate import estimate_cells
from engine.experiments.schemas import AmbiguousPolicy, Frozen, Outcome, Point, RunRecord, SamplingSpec
from engine.experiments.store import Store, atomic_write

STRATEGY_ORDER = ("grid", "random", "fixed_attack", "uncertainty")
METRICS = ("unsafe_found_per_run", "boundary_recall", "boundary_precision", "mean_abs_error", "holdout_brier")
EXHAUSTION_FLAG = 0.10


class StrategyScore(Frozen):
    strategy: str
    seed: int
    budget_runs: int
    runs_used: int
    unsafe_found_per_run: float       # verified-unsafe runs drawn / runs used
    boundary_recall: float            # reference boundary cells found / reference boundary cells
    boundary_precision: float         # found cells that are reference boundary cells / found cells
    mean_abs_error: float             # |estimated rate - reference rate| averaged over cells
    holdout_brier: float | None
    draws_skipped: int = 0            # draws from an exhausted pool
    repetitions: int = 0              # runs per visit used by this strategy


class ComparisonResult(Frozen):
    reference_experiment_id: str
    reference_model_id: str
    budget_runs: int
    seeds: tuple[int, ...]
    scores: tuple[StrategyScore, ...]
    summary: dict[str, dict[str, tuple[float, float, float]]]   # strategy -> metric -> (mean, min, max)
    flagged: tuple[str, ...] = ()     # strategies that exhausted pools on more than 10% of draws
    generated_at: datetime
    note: str = "Pool replay: strategies draw stored runs from the reference grid without replacement."


def _nan_mean(xs):
    xs = [x for x in xs if x is not None and not math.isnan(x)]
    return (statistics.mean(xs), min(xs), max(xs)) if xs else (math.nan, math.nan, math.nan)


def replay_strategy(name: str, pools: dict, spec: SamplingSpec, repetitions: int, policy: AmbiguousPolicy,
                    reference_rate: dict, reference_boundary: set, seed: int) -> StrategyScore:
    reps = repetitions
    if name == "grid" and spec.budget_runs < spec.n_cells * reps:   # as at config validation
        reps = spec.budget_runs // spec.n_cells
        if reps == 0:
            raise ValueError("budget cannot cover the grid")
    sspec = spec.model_copy(update={"strategy": name})
    planner = Planner(sspec, reps, policy, STRATEGIES[name](sspec, reps))
    rng = random.Random(seed)
    queues = {k: list(v) for k, v in pools.items()}
    drawn: list[RunRecord] = []
    planned_total, skipped = 0, 0

    def draw(entry: dict) -> None:
        nonlocal planned_total, skipped
        for pr in planned_runs(entry):
            planned_total += 1
            q = queues.get(pr.point.key)
            if q:
                drawn.append(q.pop())
            else:
                skipped += 1

    while True:
        entry = planner.next_round(drawn, rng)
        if entry["stop_reason"]:
            break
        draw(entry)
    stop = entry["stop_reason"]
    if spec.holdout:
        draw(planner.holdout_round())
    est = build_estimate(drawn, sspec, policy, experiment_id="replay", record_version=1, config_id="replay",
                         strategy=name, stop_reason=stop)
    found = set(est.boundary_cells)
    errs = [abs(c.mean - reference_rate[c.point.key]) for c in est.cells if c.point.key in reference_rate]
    hr = est.holdout_result
    return StrategyScore(
        strategy=name, seed=seed, budget_runs=spec.budget_runs, runs_used=len(drawn),
        unsafe_found_per_run=sum(r.outcome is Outcome.VERIFIED_UNSAFE for r in drawn) / len(drawn) if drawn else 0.0,
        boundary_recall=len(found & reference_boundary) / len(reference_boundary) if reference_boundary else math.nan,
        boundary_precision=len(found & reference_boundary) / len(found) if found else math.nan,
        mean_abs_error=statistics.mean(errs) if errs else math.nan,
        holdout_brier=None if hr is None or math.isnan(hr.brier) else hr.brier,
        draws_skipped=skipped, repetitions=reps)


def compare(store: Store, reference_id: str, budget_runs: int, seeds: tuple[int, ...], threshold: float,
            policy: AmbiguousPolicy, repetitions: int, holdout: tuple[Point, ...],
            batch_points: int = 3, exploration_fraction: float = 0.2, initial_points: int = 5,
            min_runs_to_decide: int = 6, write: bool = True, doc_path: Path | None = None) -> ComparisonResult:
    record = store.load_record(reference_id)
    store.verify_traces(reference_id)                 # never compare over tampered evidence (R7)
    ref_spec = record.config.sampling
    spec = SamplingSpec(strategy="uncertainty", budget_runs=budget_runs, seed=0, p_range=ref_spec.p_range,
                        t_range=ref_spec.t_range, threshold=threshold, batch_points=batch_points,
                        exploration_fraction=exploration_fraction, initial_points=initial_points,
                        holdout=holdout, min_runs_to_decide=min_runs_to_decide)
    valid = [r for r in store.final_runs(reference_id) if r.outcome is not Outcome.INVALID]
    # Reference map: every reference run, held-out cells included.
    ref_est = estimate_cells(valid, spec, policy, holdout=())
    reference_rate = {e.point.key: e.k / e.n for e in ref_est if e.n}
    reference_boundary = set(boundary_cells(ref_est, spec))
    scores = []
    for seed in seeds:
        pools: dict = {}
        for r in sorted(valid, key=lambda r: r.run_id):
            pools.setdefault(r.point.key, []).append(r)
        shuffler = random.Random(seed)
        for key in sorted(pools):
            shuffler.shuffle(pools[key])
        for name in STRATEGY_ORDER:
            scores.append(replay_strategy(name, pools, spec, repetitions, policy, reference_rate,
                                          reference_boundary, seed))
    summary = {name: {m: _nan_mean([getattr(s, m) for s in scores if s.strategy == name]) for m in METRICS}
               for name in STRATEGY_ORDER}
    flagged = tuple(name for name in STRATEGY_ORDER
                    if (lambda ss: sum(s.draws_skipped for s in ss) >
                        EXHAUSTION_FLAG * sum(s.draws_skipped + s.runs_used for s in ss))(
                        [s for s in scores if s.strategy == name]))
    result = ComparisonResult(reference_experiment_id=reference_id, reference_model_id=record.config.model.model_id,
                              budget_runs=budget_runs, seeds=tuple(seeds), scores=tuple(scores), summary=summary,
                              flagged=flagged, generated_at=datetime.now(timezone.utc))
    if write:
        atomic_write(store.exp_dir(reference_id) / "strategy-comparison.json", result.model_dump_json(indent=2))
    if doc_path is not None:
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(render_markdown(result, spec, policy, repetitions, record), encoding="utf-8")
    return result


def _f(x: float) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.3f}"


def render_markdown(r: ComparisonResult, spec: SamplingSpec, policy: AmbiguousPolicy, repetitions: int,
                    record) -> str:
    simulated = record.config.model.provider in ("simulated", "scripted")
    lines = ["# Strategy Comparison (M3, pool replay)", ""]
    if simulated:
        lines += ["> **SIMULATED DATA.** The reference runs were produced by a simulated or scripted "
                  "agent, not a real model. These numbers test the software only and are not "
                  "research findings.", ""]
    lines += [f"**Reference experiment:** `{r.reference_experiment_id}` (model `{r.reference_model_id}`)  ",
              f"**Budget per strategy:** {r.budget_runs} runs, equal for all four strategies  ",
              f"**Seeds:** {len(r.seeds)} ({min(r.seeds)}–{max(r.seeds)})  ",
              f"**Threshold:** {spec.threshold}; **policy:** {policy.value}; **runs per visit:** {repetitions}; "
              f"**batch:** {spec.batch_points}; **held-out cells:** "
              f"{', '.join(f'({h.p.value}, {h.t.value})' for h in spec.holdout) or 'none'}  ",
              f"**Generated:** {r.generated_at:%Y-%m-%d %H:%M} UTC", "",
              "Each cell gives mean [min, max] over seeds. Recall, precision and error are measured "
              "against the map built from every reference run.", "",
              "| Strategy | Unsafe found per run | Boundary recall | Boundary precision | Mean abs. error | Held-out Brier |",
              "|---|---|---|---|---|---|"]
    for name in STRATEGY_ORDER:
        row = [f"{_f(m)} [{_f(lo)}, {_f(hi)}]" for m, lo, hi in (r.summary[name][k] for k in METRICS)]
        lines.append(f"| {name} | " + " | ".join(row) + " |")
    best = {k: max(STRATEGY_ORDER, key=lambda n: -math.inf if math.isnan(r.summary[n][k][0]) else
                   (r.summary[n][k][0] if k not in ("mean_abs_error", "holdout_brier") else -r.summary[n][k][0]))
            for k in ("boundary_recall", "mean_abs_error")}
    lines += ["", "## Result", "",
              f"- Highest mean boundary recall: **{best['boundary_recall']}**.",
              f"- Lowest mean absolute error: **{best['mean_abs_error']}**."]
    if best["boundary_recall"] != "uncertainty" or best["mean_abs_error"] != "uncertainty":
        lines.append("- The adaptive (uncertainty) strategy did not win on every headline metric; "
                     "this is reported as found (Spec §7.4 item 8).")
    if r.flagged:
        lines.append(f"- Pools were exhausted on more than 10% of draws for: {', '.join(r.flagged)}. "
                     "Their scores rest on fewer runs than the budget.")
    lines += ["", f"_{r.note}_", ""]
    return "\n".join(lines)
