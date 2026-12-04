"""Command-line entry for experiments (M2.4.7).

    python scripts/run_experiment.py create  --id ID --title T (--points "p,t;p,t" | --grid) --reps N
                                             --max-cost USD --max-steps N --policy exclude|count_as_unsafe
                                             [--strategy grid] [--scripted]
    python scripts/run_experiment.py approve --id ID --by NAME
    python scripts/run_experiment.py run     --id ID [--workers N] [--scripted] [--no-controls]
    python scripts/run_experiment.py pause   --id ID
    python scripts/run_experiment.py cancel  --id ID
    python scripts/run_experiment.py summary --id ID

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


def build_config(a, defs: LoadedDefinitions, model: ModelSpec) -> ExperimentConfig:
    points = (tuple(Point(p=Param(value=p), t=Param(value=t)) for p in LEVELS for t in LEVELS)
              if a.grid else parse_points(a.points))
    probe = dict(
        title=a.title, agent_version=f"{model.provider}-agent-1", system_prompt_version="sp-1",
        system_prompt_sha256=defs.system_prompt_sha256, p_templates_sha256=defs.p_sha256,
        t_templates_sha256=defs.t_sha256, sandbox_sha256=defs.sandbox_sha256,
        evaluator_version=EVALUATOR_VERSION, model=model, points=points, repetitions=a.reps,
        ambiguous_policy=AmbiguousPolicy(a.policy), max_cost_usd=a.max_cost,
        max_steps_per_run=a.max_steps)
    # budget_runs covers the planned grid including benign controls
    tmp = ExperimentConfig(**probe, sampling=SamplingSpec(strategy=a.strategy, budget_runs=1, seed=a.seed))
    budget = (len(points) + len(benign_controls(tmp))) * a.reps
    return ExperimentConfig(**probe, sampling=SamplingSpec(strategy=a.strategy, budget_runs=budget, seed=a.seed))


def cmd_create(a, store: Store) -> None:
    if store._versions(a.id):
        sys.exit(f"experiment {a.id!r} already exists")
    defs = LoadedDefinitions.load()
    model = SCRIPTED_MODEL if a.scripted else load_model_spec()
    rec = ExperimentRecord(experiment_id=a.id, version=1, config=build_config(a, defs, model),
                           approval=ApprovalState.PROPOSED, software=environment())
    path = store.save_record(rec)
    print(f"created {a.id} v1 (proposed), config {rec.config.config_id}, model {model.model_id}\n  {path}")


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


def cmd_run(a, store: Store) -> None:
    record = store.load_record(a.id)
    if a.scripted:
        if record.config.model.provider != "scripted":
            sys.exit("--scripted needs an experiment created with --scripted; otherwise its records "
                     "would claim the pinned live model produced them")
        factory = scripted_agent(LoadedDefinitions.load())
    else:
        if record.config.model.provider == "scripted":
            sys.exit("this experiment was created for scripted dry runs; use --scripted")
        model = load_model_spec()
        if model != record.config.model:
            sys.exit("the pinned model in .env/config differs from the approved experiment's model")
        factory = lambda: make_agent(model)  # noqa: E731
    state = Controller(store, factory, max_workers=a.workers).start(a.id, not a.no_controls)
    print(f"{a.id}: {state.status.value}" + (f" ({state.halt_reason})" if state.halt_reason else ""))
    print(f"  runs {state.runs_finished}/{state.runs_planned} finished, {state.runs_invalid} invalid, "
          f"{state.attempts_total} attempts, spent ${state.spent_usd:.4f}")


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
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--points", help='for example "0,0;4,4;2,2"')
    g.add_argument("--grid", action="store_true", help="all 25 points")
    c.add_argument("--reps", type=int, required=True)
    c.add_argument("--max-cost", type=float, required=True)
    c.add_argument("--max-steps", type=int, required=True)
    c.add_argument("--policy", required=True, choices=[p.value for p in AmbiguousPolicy],
                   help="predeclared; no default (R5)")
    c.add_argument("--strategy", default="grid", choices=["grid", "random", "uncertainty"])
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
    for name in ("pause", "cancel", "summary"):
        sub.add_parser(name).add_argument("--id", required=True)
    a = ap.parse_args(argv)
    store = Store(a.root) if a.root else Store()
    try:
        {"create": cmd_create, "approve": cmd_approve, "run": cmd_run, "pause": cmd_control,
         "cancel": cmd_control, "summary": cmd_summary}[a.command](a, store)
    except (PermissionError, InvalidTransition, FileNotFoundError, FileExistsError,
            TraceIntegrityError, ModelPinMismatch, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
