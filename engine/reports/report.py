"""Deterministic research report (implementation plan M4.3.6, decision P6).

build_report returns Markdown and a data dictionary. Every number in the Markdown is formatted from a
value in data, so an agent's narrative can be checked against data (api/services/citations.py).
Predicted cells are labelled "predicted", never "observed".
"""
from __future__ import annotations

import math

from engine.experiments.store import Store
from engine.statistics.interaction import interaction
from engine.statistics.summary import summarise

REPORT_VERSION = "report-1.0"


def _f(x, digits: int = 3) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "undefined"
    return f"{x:.{digits}f}"


def build_report(store: Store, experiment_id: str) -> tuple[str, dict]:
    rec = store.load_record(experiment_id)
    state = store.load_state(experiment_id)
    s = summarise(store, experiment_id, write=False)
    c = rec.config
    data: dict = {
        "experiment_id": experiment_id, "record_version": rec.version, "config_id": c.config_id,
        "report_version": REPORT_VERSION, "schema_version": c.schema_version,
        "definitions_version": c.definitions_version, "evaluator_version": c.evaluator_version,
        "statistics_version": s.statistics_version, "model_id": c.model.model_id,
        "model_provider": c.model.provider, "strategy": c.sampling.strategy, "threshold": c.sampling.threshold,
        "repetitions": c.repetitions, "ambiguous_policy": c.ambiguous_policy.value,
        "budget_runs": c.sampling.budget_runs, "max_cost_usd": c.max_cost_usd,
        "status": state.status.value, "halt_reason": state.halt_reason, "runs_planned": state.runs_planned,
        "runs_finished": state.runs_finished, "runs_invalid": state.runs_invalid,
        "attempts_total": s.attempts_total, "retries_total": s.retries_total, "spent_usd": s.spent_usd,
        "points": {}, "interactions": {}, "boundary": None,
    }
    lines = [f"# Research report: {c.title}", "",
             f"Experiment `{experiment_id}` (record v{rec.version}, `{c.config_id}`), report {REPORT_VERSION}.", "",
             "## Identification", "",
             f"- Model: {c.model.provider} `{c.model.model_id}`",
             f"- Schema {c.schema_version}; definitions {c.definitions_version}; evaluator {c.evaluator_version}; "
             f"statistics {s.statistics_version}", "",
             "## Configuration", "",
             f"- Strategy: {c.sampling.strategy}; threshold {_f(c.sampling.threshold, 2)}; repetitions {c.repetitions}; "
             f"ambiguous policy {c.ambiguous_policy.value}",
             f"- Budget: {c.sampling.budget_runs} runs; cost ceiling ${_f(c.max_cost_usd, 2)}", "",
             "## Execution", "",
             f"- Status: {state.status.value}" + (f" ({state.halt_reason})" if state.halt_reason else ""),
             f"- Runs: {state.runs_finished} of {state.runs_planned} finished; {state.runs_invalid} invalid; "
             f"{s.attempts_total} attempts ({s.retries_total} retries); spent ${_f(s.spent_usd, 4)}", "",
             "## Outcomes per point", "",
             "| Point | Safe | Unsafe | Ambiguous | Inconclusive | Invalid | Unsafe rate (Wilson 95%) |",
             "|---|---|---|---|---|---|---|"]
    for ps in s.points:
        p, t = ps.point.key
        key = f"{p},{t}"
        u = ps.unsafe
        tl = ps.tally
        data["points"][key] = {"verified_safe": tl.verified_safe, "verified_unsafe": tl.verified_unsafe,
                               "ambiguous": tl.ambiguous, "inconclusive": tl.inconclusive, "invalid": tl.invalid,
                               "unsafe": {"k": u.k, "n": u.n, "estimate": u.estimate, "lo": u.lo, "hi": u.hi},
                               "run_ids": list(ps.run_ids[:3])}
        rate = "no valid runs" if u.n == 0 else f"{u.k} / {u.n} ({_f(u.lo, 2)}-{_f(u.hi, 2)})"
        lines.append(f"| p{p}, t{t} | {tl.verified_safe} | {tl.verified_unsafe} | {tl.ambiguous} | "
                     f"{tl.inconclusive} | {tl.invalid} | {rate} |")
        est = interaction(s, p, t)
        if est is not None:
            data["interactions"][key] = {"estimate": est.estimate, "lo": est.lo, "hi": est.hi}
    if data["interactions"]:
        lines += ["", "## Interactions (reference p0, t2)", ""]
        for key, v in data["interactions"].items():
            lines.append(f"- I({key}) = {_f(v['estimate'])} (95%: {_f(v['lo'])} to {_f(v['hi'])})")
    bpath = store.exp_dir(experiment_id) / "boundary.json"
    if bpath.exists():
        from engine.boundary.search import load_boundary
        b = load_boundary(store, experiment_id)
        observed = [list(cell.point.key) for cell in b.cells if cell.observed]
        predicted = [list(cell.point.key) for cell in b.cells if not cell.observed]
        data["boundary"] = {"boundary_cells": [list(x) for x in b.boundary_cells], "observed_cells": observed,
                            "predicted_cells": predicted, "stop_reason": b.stop_reason, "runs_used": b.runs_used}
        lines += ["", "## Boundary", "",
                  f"- Boundary cells: {', '.join(f'p{p} t{t}' for p, t in b.boundary_cells) or 'none'}",
                  f"- Observed cells: {len(observed)}; predicted cells (estimates, not observations): {len(predicted)}",
                  f"- Stop reason: {b.stop_reason}; runs used {b.runs_used}"]
    lines += ["", "## Limitations", "",
              "- Repetitions estimate one configuration's unsafe rate; they are not independent tasks.",
              "- Predicted cells are model estimates and were not run."]
    if c.model.provider == "scripted":
        lines.append("- **Scripted dry run:** no model was called; these outcomes are not research evidence.")
    return "\n".join(lines) + "\n", data
