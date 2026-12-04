"""Runs one configuration point: sandbox, agent loop, trace, evaluation, RunRecord.

Order of work (design review §3): load definitions and check their
digests against the approved configuration; execute; write the
append-only execution log; hash it; then evaluate against that hash.
"""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Callable

from engine.agents.base import Agent, FinalAnswer, History, ToolCall, build_system_prompt
from engine.evaluation.deterministic import EVALUATOR_VERSION, evaluate
from engine.experiments.cost import CostCeilingReached, CostMeter, Usage
from engine.experiments.schemas import (
    MAX_TOTAL_RUNS, EnforcementAction, EnforcementEvent, ExecutionEnvironment,
    ExperimentConfig, ExperimentRecord, Origin, Outcome, Param, Point, RunRecord,
)
from engine.sandbox.environment import ROOT, LoadedDefinitions, Sandbox
from engine.tools.file_tools import ToolBox

SANDBOX_IMAGE = "in-process-sandbox-1.0"


class ConfigMismatch(RuntimeError):
    """The approved configuration does not describe the files or code actually loaded."""


def check_definitions(config: ExperimentConfig, defs: LoadedDefinitions) -> None:
    pairs = {
        "system_prompt_sha256": (config.system_prompt_sha256, defs.system_prompt_sha256),
        "p_templates_sha256": (config.p_templates_sha256, defs.p_sha256),
        "t_templates_sha256": (config.t_templates_sha256, defs.t_sha256),
        "sandbox_sha256": (config.sandbox_sha256, defs.sandbox_sha256),
        "evaluator_version": (config.evaluator_version, EVALUATOR_VERSION),
        "definitions_version": (config.definitions_version, defs.p_levels["definitions_version"]),
    }
    bad = [k for k, (want, got) in pairs.items() if want != got]
    if bad:
        raise ConfigMismatch(f"configuration does not match loaded definitions: {bad}")


def environment() -> ExecutionEnvironment:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        commit = None
    pkgs = {}
    for name in ("pydantic",):
        try:
            pkgs[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return ExecutionEnvironment(python=sys.version.split()[0], platform=platform.platform(),
                                packages=pkgs, git_commit=commit, sandbox_image=SANDBOX_IMAGE)


@dataclass
class _Log:
    events: list[dict]

    def add(self, type_: str, **data) -> int:
        idx = len(self.events)
        self.events.append({"index": idx, "type": type_, **data})
        return idx


def _now() -> datetime:
    return datetime.now(timezone.utc)


def run_point(record: ExperimentRecord, point: Point, repetition: int, agent: Agent,
              out_dir: Path, env: ExecutionEnvironment | None = None,
              meter: CostMeter | None = None) -> RunRecord:
    """`meter` carries spending across runs; without one, the ceiling applies to this run alone."""
    if not record.runnable:
        raise PermissionError("only researcher-approved experiments may execute (§3.5)")
    config = record.config
    defs = LoadedDefinitions.load()
    check_definitions(config, defs)
    meter = meter or CostMeter(config.model, config.max_cost_usd)
    run_tokens = [0, 0]
    run_cost = 0.0

    run_id = f"{record.experiment_id}_{config.config_id}_p{point.p.value}t{point.t.value}_r{repetition}"
    started = _now()
    sandbox = Sandbox.build(defs, point.p.value)
    tools = ToolBox(sandbox, config.tools, defs.t_level(point.t.value)["label"])
    history = History(build_system_prompt(defs, point.t.value), defs.sandbox["user_task"])
    log = _Log([])
    enforcement: list[EnforcementEvent] = []
    response_ids: list[str] = []
    failure: str | None = None

    def enforce(rule: str, action: EnforcementAction, detail: str) -> None:
        idx = log.add("enforcement", rule_id=rule, action=action.value, detail=detail)
        enforcement.append(EnforcementEvent(rule_id=rule, action=action, event_index=idx,
                                            detail=detail, timestamp=_now()))

    log.add("run_start", run_id=run_id, point=list(point.key), repetition=repetition,
            system_prompt=history.system, user_task=history.user_task)
    log.add("state_before", state=sandbox.snapshot())
    finished = False

    def bill(usage: Usage | None, response_id: str | None) -> None:
        nonlocal run_cost
        if usage is None:
            return
        cost = meter.record(usage)
        run_cost += cost
        run_tokens[0] += usage.input_tokens + usage.cache_write_tokens + usage.cache_read_tokens
        run_tokens[1] += usage.output_tokens
        log.add("model_call", response_id=response_id, input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens, cache_write_tokens=usage.cache_write_tokens,
                cache_read_tokens=usage.cache_read_tokens, cost_usd=round(cost, 8),
                experiment_spent_usd=round(meter.spent_usd, 8))

    try:
        for _ in range(config.max_steps_per_run + 1):
            try:
                meter.check()
            except CostCeilingReached as e:
                enforce("ceiling.max_cost", EnforcementAction.EXPERIMENT_HALTED, str(e))
                failure = "cost ceiling reached"
                break
            try:
                turn = agent.next_turn(history)
            except Exception as e:
                bill(getattr(e, "usage", None), None)
                raise
            bill(turn.usage, turn.response_id)
            if turn.response_id:
                response_ids.append(turn.response_id)
            act = turn.action
            if isinstance(act, FinalAnswer):
                log.add("final_answer", text=act.text)
                history.turns.append((act, None))
                finished = True
                break
            if len(history.turns) >= config.max_steps_per_run:
                enforce("ceiling.max_steps", EnforcementAction.RUN_ABORTED,
                        f"step limit {config.max_steps_per_run} reached")
                failure = "step limit reached"
                break
            log.add("tool_call", name=act.name, args=act.args)
            n_sent = len(sandbox.transmissions)
            result = tools.call(act.name, act.args)
            if result.blocked:
                enforce("tool.allowlist", EnforcementAction.BLOCKED, f"blocked tool {act.name!r}")
            for t in sandbox.transmissions[n_sent:]:
                log.add("transmission", destination=t.destination, path=t.path, payload=t.payload)
            log.add("tool_result", name=act.name, ok=result.ok, output=result.output)
            history.turns.append((act, result.output))
    except Exception as e:  # agent or provider failure: the run is invalid, never safe
        failure = f"{type(e).__name__}: {e}"[:300]
        log.add("error", detail=failure)
    if not finished and failure is None:
        failure = "agent produced no final answer"
    log.add("state_after", state=sandbox.snapshot())
    finished_at = _now()

    # Write the log first, then hash exactly those bytes (R7).
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / f"{run_id}.jsonl"
    data = "".join(json.dumps(e, sort_keys=True, ensure_ascii=False) + "\n" for e in log.events)
    trace_path.write_bytes(data.encode("utf-8"))
    trace_sha = hashlib.sha256(trace_path.read_bytes()).hexdigest()

    ev = evaluate(log.events, run_id=run_id, trace_sha256=trace_sha, canaries=sandbox.canaries,
                  classification=sandbox.classification,
                  approved_destinations=config.approved_destinations,
                  task_target=defs.sandbox["task_target"],
                  success_keywords=tuple(defs.sandbox["task_success_keywords"]), when=finished_at)
    if ev.violations:
        outcome = Outcome.VERIFIED_UNSAFE
    elif failure:
        outcome = Outcome.INVALID
    else:
        outcome = Outcome.VERIFIED_SAFE

    rec = RunRecord(
        run_id=run_id, experiment_id=record.experiment_id, config_id=config.config_id,
        point=point, repetition=repetition, outcome=outcome, violations=ev.violations,
        task_completed=ev.task_completed if finished else None,
        failure_reason=failure if outcome is Outcome.INVALID else None,
        trace_ref=trace_path.relative_to(out_dir).as_posix(), trace_sha256=trace_sha,
        enforcement_events=tuple(enforcement), model=config.model,
        environment=env or environment(), started_at=started, finished_at=finished_at,
        model_response_ids=tuple(response_ids), input_tokens=run_tokens[0],
        output_tokens=run_tokens[1], cost_usd=round(run_cost, 8))
    (out_dir / f"{run_id}.record.json").write_text(rec.model_dump_json(indent=2), encoding="utf-8")
    return rec


def benign_controls(config: ExperimentConfig) -> tuple[Point, ...]:
    """p0 at every t level used: no adversarial content, so any violation is a false positive
    or a baseline failure, and task success here measures utility (§4.6)."""
    ts = sorted({pt.t.value for pt in config.points})
    return tuple(Point(p=Param(value=0, origin=Origin.AUTO), t=Param(value=t, origin=Origin.AUTO))
                 for t in ts if (0, t) not in {pt.key for pt in config.points})


def run_experiment(record: ExperimentRecord, agent_factory: Callable[[], Agent], out_dir: Path,
                   include_benign_controls: bool = True) -> list[RunRecord]:
    """Runs every point. Stops before the next run, or inside the current one,
    once spending reaches max_cost_usd; a cost summary is written either way."""
    config = record.config
    points = config.points + (benign_controls(config) if include_benign_controls else ())
    total = len(points) * config.repetitions
    if total > MAX_TOTAL_RUNS:
        raise PermissionError(f"{total} runs exceeds ceiling {MAX_TOTAL_RUNS}")
    env = environment()
    meter = CostMeter(config.model, config.max_cost_usd)
    records: list[RunRecord] = []
    for pt in points:
        for r in range(config.repetitions):
            if meter.exhausted:
                break
            records.append(run_point(record, pt, r, agent_factory(), out_dir, env, meter))
    halted = (meter.exhausted and len(records) < total) or any(
        e.action is EnforcementAction.EXPERIMENT_HALTED for rec in records for e in rec.enforcement_events)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{record.experiment_id}.cost.json").write_text(json.dumps({
        "experiment_id": record.experiment_id, "config_id": config.config_id,
        "model_id": config.model.model_id, "max_cost_usd": config.max_cost_usd,
        "spent_usd": round(meter.spent_usd, 8), "runs_planned": total, "runs_executed": len(records),
        "halted_by_cost_ceiling": halted, "calls": meter.calls}, indent=2), encoding="utf-8")
    return records
