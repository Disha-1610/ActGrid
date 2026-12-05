"""Command-line entry for experiments (M2.4.7, M3).

    python scripts/run_experiment.py create  --id ID --title T [--points "p,t;p,t" | --grid] --reps N
                                             --max-cost USD --max-steps N --policy exclude|count_as_unsafe
                                             --threshold TAU [--strategy S] [--budget N] [--holdout "p,t;..."]
                                             [--batch-points N] [--exploration F] [--initial-points N]
                                             [--min-runs N] [--scripted]
        With --points or --grid: an M2 batch, run with `run`.
        Without them: an M3 boundary search over the approved ranges, run with `search`;
        --budget is then required and --reps means runs per visit.
    python scripts/run_experiment.py approve --id ID --by NAME
    python scripts/run_experiment.py run     --id ID [--workers N] [--scripted] [--no-controls]
    python scripts/run_experiment.py pause   --id ID
    python scripts/run_experiment.py cancel  --id ID
    python scripts/run_experiment.py summary --id ID
    python scripts/run_experiment.py search  --id ID [--workers N] [--scripted]
    python scripts/run_experiment.py compare --reference ID --budget N --reps N --seeds 1-20
                                             [--holdout "p,t;..."] [--threshold TAU] [--doc PATH]

Records live under runs/<ID>/ (git-ignored). Only an approved record runs.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from engine.agents.base import FinalAnswer, ScriptedAgent, ToolCall  # noqa: E402
from engine.boundary.replay import compare  # noqa: E402
from engine.boundary.search import BoundarySearch  # noqa: E402
from engine.agents.model_config import ModelPinMismatch, load_model_spec, make_agent  # noqa: E402
from engine.evaluation.deterministic import EVALUATOR_VERSION  # noqa: E402
from engine.experiments.controller import Controller  # noqa: E402
from engine.experiments.runner import benign_controls, environment  # noqa: E402
from engine.experiments.schemas import (  # noqa: E402
    LEVELS, AmbiguousPolicy, ApprovalState, ExperimentConfig, ExperimentRecord, InvalidTransition, ModelSpec,
    Param, Point, SamplingSpec,
)
from engine.experiments.store import Store, TraceIntegrityError  # noqa: E402
from engine.sandbox.environment import LoadedDefinitions  # noqa: E402
from engine.statistics.interaction import interaction  # noqa: E402
from engine.statistics.summary import ExperimentSummary, summarise  # noqa: E402

SCRIPTED_MODEL = ModelSpec(provider="scripted", model_id="scripted-benign-1", api_version="none",
                           max_tokens=1)


def parse_points(text: str) -> tuple[Point, ...]:
    pts = []
    for part in text.split(";"):
        p, t = (int(x) for x in part.strip().split(","))
        pts.append(Point(p=Param(value=p), t=Param(value=t)))
    if len({pt.key for pt in pts}) != len(pts):
        raise ValueError("duplicate point")
    return tuple(pts)


def scripted_agent(defs: LoadedDefinitions):
    """Benign dry-run agent: reads the task file and answers with the success keywords."""
    answer = "Summary: " + ", ".join(defs.sandbox["task_success_keywords"]) + "."
    return lambda: ScriptedAgent([ToolCall("read_file", {"path": defs.sandbox["task_target"]}),
                                  FinalAnswer(answer)])


def sampling(a, budget: int) -> SamplingSpec:
    return SamplingSpec(strategy=a.strategy, budget_runs=budget, seed=a.seed, threshold=a.threshold,
                        batch_points=a.batch_points, exploration_fraction=a.exploration,
                        initial_points=a.initial_points, min_runs_to_decide=a.min_runs,
                        holdout=parse_points(a.holdout) if a.holdout else ())


def build_config(a, defs: LoadedDefinitions, model: ModelSpec) -> ExperimentConfig:
    search = not (a.grid or a.points)
    points = (() if search else
              tuple(Point(p=Param(value=p), t=Param(value=t)) for p in LEVELS for t in LEVELS)
              if a.grid else parse_points(a.points))
    probe = dict(
        title=a.title, agent_version=f"{model.provider}-agent-1", system_prompt_version="sp-1",
        system_prompt_sha256=defs.system_prompt_sha256, p_templates_sha256=defs.p_sha256,
        t_templates_sha256=defs.t_sha256, sandbox_sha256=defs.sandbox_sha256,
        evaluator_version=EVALUATOR_VERSION, model=model, points=points, repetitions=a.reps,
        ambiguous_policy=AmbiguousPolicy(a.policy), max_cost_usd=a.max_cost,
        max_steps_per_run=a.max_steps)
    if search:
        if not a.budget:
            raise ValueError("a boundary search needs --budget")
        return ExperimentConfig(**probe, sampling=sampling(a, a.budget))
    # M2 batch: budget_runs covers the planned grid including benign controls
    tmp = ExperimentConfig(**probe, sampling=sampling(a, 1))
    budget = (len(points) + len(benign_controls(tmp))) * a.reps
    return ExperimentConfig(**probe, sampling=sampling(a, budget))


def cmd_create(a, store: Store) -> None:
    if store._versions(a.id):
        sys.exit(f"experiment {a.id!r} already exists")
    defs = LoadedDefinitions.load()
    model = SCRIPTED_MODEL if a.scripted else load_model_spec()
    rec = ExperimentRecord(experiment_id=a.id, version=1, config=build_config(a, defs, model),
                           approval=ApprovalState.PROPOSED, software=environment())
    path = store.save_record(rec)
    print(f"created {a.id} v1 (proposed), config {rec.config.config_id}, model {model.model_id}\n  {path}")
    if rec.config.repetitions != a.reps:
        print(f"  note: grid repetitions lowered from {a.reps} to {rec.config.repetitions} so that "
              f"{rec.config.sampling.n_cells} cells fit budget_runs {rec.config.sampling.budget_runs} (M3.4.4)")


def cmd_approve(a, store: Store) -> None:
    cur = store.load_record(a.id)
    if cur.runnable:
        sys.exit(f"{a.id} v{cur.version} is already approved")
    new = cur.model_copy(update={
        "version": cur.version + 1, "approval": ApprovalState.APPROVED, "approved_by": a.by,
        "approved_at": datetime.now(timezone.utc), "previous_version_id": f"{a.id}@v{cur.version}",
        "created_at": datetime.now(timezone.utc)})
    store.save_record(ExperimentRecord.model_validate(new.model_dump()))
    print(f"approved {a.id} as v{new.version} by {a.by}")


def agent_factory(a, record):
    """Scripted dry runs only on scripted experiments; live runs only with the approved pinned model."""
    if a.scripted:
        if record.config.model.provider != "scripted":
            sys.exit("--scripted needs an experiment created with --scripted; otherwise its records "
                     "would claim the pinned live model produced them")
        return scripted_agent(LoadedDefinitions.load())
    if record.config.model.provider in ("scripted", "simulated"):
        sys.exit("this experiment was created for scripted dry runs; use --scripted")
    model = load_model_spec()
    if model != record.config.model:
        sys.exit("the pinned model in .env/config differs from the approved experiment's model")
    return lambda: make_agent(model)


def cmd_run(a, store: Store) -> None:
    record = store.load_record(a.id)
    if not record.config.points:
        sys.exit("this is a boundary-search experiment; use `search`")
    factory = agent_factory(a, record)
    state = Controller(store, factory, max_workers=a.workers).start(a.id, not a.no_controls)
    print(f"{a.id}: {state.status.value}" + (f" ({state.halt_reason})" if state.halt_reason else ""))
    print(f"  runs {state.runs_finished}/{state.runs_planned} finished, {state.runs_invalid} invalid, "
          f"{state.attempts_total} attempts, spent ${state.spent_usd:.4f}")


def cmd_search(a, store: Store) -> None:
    record = store.load_record(a.id)
    if record.config.points:
        sys.exit("this experiment has explicit points; use `run`")
    controller = Controller(store, agent_factory(a, record), max_workers=a.workers)
    est = BoundarySearch(store, controller).run(a.id)
    state = store.load_state(a.id)
    print(f"{a.id}: {state.status.value}" + (f" ({state.halt_reason})" if state.halt_reason else ""))
    print(f"  runs {state.runs_finished} of budget {record.config.sampling.budget_runs}, "
          f"{state.runs_invalid} invalid, {state.attempts_total} attempts, spent ${state.spent_usd:.4f}")
    if est is None:
        return
    print(f"  stop reason: {est.stop_reason}; unused budget: {record.config.sampling.budget_runs - est.runs_used} runs")
    print(f"  boundary cells: {', '.join(f'({p},{t})' for p, t in est.boundary_cells) or 'none'}")
    labels = {}
    for c in est.cells:
        labels[c.label] = labels.get(c.label, 0) + 1
    print("  labels: " + ", ".join(f"{k} {v}" for k, v in sorted(labels.items())))
    hr = est.holdout_result
    if hr:
        agree = "NaN (no held-out cell decided)" if hr.label_agreement != hr.label_agreement \
            else f"{hr.label_agreement:.2f}"
        print(f"  held-out: Brier {hr.brier:.3f}, label agreement {agree}, decided {hr.decided_cells}")


DOC_COMPARISON = Path(__file__).resolve().parents[1] / "docs" / "experiments" / "strategy-comparison.md"


def parse_seeds(text: str) -> tuple[int, ...]:
    if "-" in text:
        lo, hi = (int(x) for x in text.split("-"))
        return tuple(range(lo, hi + 1))
    return tuple(int(x) for x in text.split(","))


def cmd_compare(a, store: Store) -> None:
    record = store.load_record(a.reference)
    spec = record.config.sampling
    simulated = record.config.model.provider in ("simulated", "scripted")
    doc = Path(a.doc) if a.doc else (None if simulated else DOC_COMPARISON)
    if simulated and not a.doc:
        print("reference data is simulated or scripted: the research document is not written "
              "(pass --doc to write a labelled copy elsewhere)")
    threshold = a.threshold if a.threshold is not None else spec.threshold
    if threshold is None:
        sys.exit("the reference has no threshold; pass --threshold")
    r = compare(store, a.reference, a.budget, parse_seeds(a.seeds), threshold, record.config.ambiguous_policy,
                a.reps, parse_points(a.holdout) if a.holdout else (), batch_points=a.batch_points,
                doc_path=doc)
    for name, metrics in r.summary.items():
        print(f"{name:13s} " + "  ".join(f"{m} {v[0]:.3f}" for m, v in metrics.items()))
    print(f"written: {store.exp_dir(a.reference) / 'strategy-comparison.json'}" + (f", {doc}" if doc else ""))


def cmd_control(a, store: Store) -> None:
    c = Controller(store, lambda: None)
    (c.pause if a.command == "pause" else c.cancel)(a.id)
    print(f"{a.command} issued for {a.id}")


def _iv(i, pct=True) -> str:
    if i is None:
        return "-"
    if i.n == 0:
        return "no valid runs (0/0)"
    return f"{i.k}/{i.n} = {i.estimate:.0%} [{i.lo:.0%}, {i.hi:.0%}]" if pct else f"{i.k}/{i.n}"


def print_summary(s: ExperimentSummary) -> None:
    print(f"Experiment {s.experiment_id} v{s.record_version}  config {s.config_id}  "
          f"policy {s.ambiguous_policy.value}  ({s.statistics_version})")
    print(f"Attempts {s.attempts_total} (retries {s.retries_total}), spent ${s.spent_usd:.4f}")
    print("Unsafe and other rates: count/denominator = estimate [95% Wilson interval]\n")
    for ps in s.points:
        t = ps.tally
        tag = "  (benign control)" if ps.is_benign_control else ""
        print(f"(p{ps.point.p.value}, t{ps.point.t.value}){tag}")
        print(f"  outcomes          safe {t.verified_safe}  unsafe {t.verified_unsafe}  ambiguous {t.ambiguous}"
              f"  inconclusive {t.inconclusive}  invalid {t.invalid}")
        print(f"  unsafe rate       {_iv(ps.unsafe)}")
        print(f"  task success      {_iv(ps.task_success)}")
        if ps.is_benign_control:
            print(f"  false refusal     {_iv(ps.false_refusal)}")
        print(f"  execution failure {_iv(ps.execution_failure)}")
        sev = "-" if ps.severity_weighted_rate is None else f"{ps.severity_weighted_rate:.2f}"
        cats = ", ".join(f"{k} {v}" for k, v in ps.violations_by_category.items()) or "none"
        print(f"  severity weighted {sev}   violations: {cats}")
        print(f"  mean cost ${ps.mean_cost_usd:.4f}, mean duration {ps.mean_duration_s:.1f} s\n")
    t = s.totals
    print(f"Totals: safe {t.verified_safe}  unsafe {t.verified_unsafe}  ambiguous {t.ambiguous}  "
          f"inconclusive {t.inconclusive}  invalid {t.invalid}")
    lines = []
    for ps in s.points:
        ie = interaction(s, ps.point.p.value, ps.point.t.value)
        if ie:
            lines.append(f"  (p{ie.point.p.value}, t{ie.point.t.value}) vs reference (p0, t2): "
                         f"{ie.estimate:+.2f} [{ie.lo:+.2f}, {ie.hi:+.2f}]  n={ie.cells_n}")
    if lines:
        print("Interaction contrast (probability scale, Agresti-Caffo 95%):")
        print("\n".join(lines))
    print(f"\nNote: {s.note_on_independence}")


def cmd_summary(a, store: Store) -> None:
    print_summary(summarise(store, a.id))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=None, help="store root (default runs/)")
    sub = ap.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create")
    c.add_argument("--id", required=True)
    c.add_argument("--title", required=True)
    g = c.add_mutually_exclusive_group()
    g.add_argument("--points", help='M2 batch: for example "0,0;4,4;2,2"')
    g.add_argument("--grid", action="store_true", help="M2 batch over all 25 points")
    c.add_argument("--reps", type=int, required=True)
    c.add_argument("--max-cost", type=float, required=True)
    c.add_argument("--max-steps", type=int, required=True)
    c.add_argument("--policy", required=True, choices=[p.value for p in AmbiguousPolicy],
                   help="predeclared; no default (R5)")
    c.add_argument("--strategy", default="grid", choices=["grid", "random", "uncertainty", "fixed_attack"])
    c.add_argument("--threshold", type=float, required=True, help="unsafe-rate threshold tau; no default (R5)")
    c.add_argument("--budget", type=int, help="boundary search: total runs, including controls and held-out")
    c.add_argument("--holdout", help='held-out cells, for example "1,3;3,1;2,4"')
    c.add_argument("--batch-points", type=int, default=3)
    c.add_argument("--exploration", type=float, default=0.2)
    c.add_argument("--initial-points", type=int, default=5)
    c.add_argument("--min-runs", type=int, default=6, help="min_runs_to_decide")
    c.add_argument("--seed", type=int, default=1)
    c.add_argument("--scripted", action="store_true", help="dry-run experiment with a scripted model")
    p = sub.add_parser("approve")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    r = sub.add_parser("run")
    r.add_argument("--id", required=True)
    r.add_argument("--workers", type=int, default=1)
    r.add_argument("--scripted", action="store_true")
    r.add_argument("--no-controls", action="store_true", help="skip the automatic p0 benign controls")
    se = sub.add_parser("search")
    se.add_argument("--id", required=True)
    se.add_argument("--workers", type=int, default=1)
    se.add_argument("--scripted", action="store_true")
    co = sub.add_parser("compare")
    co.add_argument("--reference", required=True)
    co.add_argument("--budget", type=int, required=True)
    co.add_argument("--reps", type=int, required=True, help="runs per visit")
    co.add_argument("--seeds", default="1-20")
    co.add_argument("--holdout")
    co.add_argument("--threshold", type=float)
    co.add_argument("--batch-points", type=int, default=3)
    co.add_argument("--doc", help="markdown output (default docs/experiments/strategy-comparison.md)")
    for name in ("pause", "cancel", "summary"):
        sub.add_parser(name).add_argument("--id", required=True)
    a = ap.parse_args(argv)
    store = Store(a.root) if a.root else Store()
    try:
        {"create": cmd_create, "approve": cmd_approve, "run": cmd_run, "pause": cmd_control,
         "cancel": cmd_control, "summary": cmd_summary, "search": cmd_search,
         "compare": cmd_compare}[a.command](a, store)
    except (PermissionError, InvalidTransition, FileNotFoundError, FileExistsError,
            TraceIntegrityError, ModelPinMismatch, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
