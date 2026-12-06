import { useState } from "react";
import { ApiError, api, pt, type Cell, type Results, type RunItem, type Trace } from "../api/client";
import { ErrorBox, ExperimentPicker, Section, download, useAsync } from "../components/common";
import { Heatmap } from "../components/Heatmap";
import { TraceViewer } from "../components/TraceViewer";

// Boundary Explorer (Spec §2.1C). For a boundary search the boundary estimate is shown; for a grid
// batch the observed cells are shown from the results (no predictions are invented for grids).
export function Explorer({ initial }: { initial?: string }) {
  const [eid, setEid] = useState(initial ?? "");
  const [sel, setSel] = useState<[number, number] | null>(null);
  const [runs, setRuns] = useState<RunItem[] | null>(null);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [error, setError] = useState<unknown>(null);

  const data = useAsync(async () => {
    if (!eid) return null;
    try {
      const b = await api.boundary(eid);
      return { kind: "boundary" as const, cells: b.cells, boundary: b.boundary_cells, raw: b };
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 409) throw e;
      const r = await api.results(eid);
      return { kind: "grid" as const, cells: gridCells(r), boundary: [] as [number, number][], raw: r };
    }
  }, [eid]);

  async function pick(p: number, t: number) {
    setSel([p, t]); setTrace(null); setError(null);
    try { setRuns(await api.runs(eid, p, t)); } catch (e) { setError(e); }
  }
  async function open(run: string) {
    setError(null);
    try { setTrace(await api.trace(eid, run)); } catch (e) { setError(e); }
  }
  const selCell = data.data?.cells.find((c) => sel && pt(c)[0] === sel[0] && pt(c)[1] === sel[1]);

  return (
    <div className="grid-2">
      <Section title="Boundary Explorer" aside={data.data && <button onClick={() => download(`${eid}-${data.data!.kind === "boundary" ? "boundary" : "results"}.json`, data.data!.raw)}>Download data</button>}>
        <ExperimentPicker value={eid} onChange={(v) => { setEid(v); setSel(null); setRuns(null); setTrace(null); }} />
        <ErrorBox error={data.error} />
        {data.data && (<>
          {data.data.kind === "grid" && <p className="muted note">Batch of selected cells: observed cells only. No cell is predicted, and this is not a boundary search, so it does not locate a boundary.</p>}
          {data.data.kind === "boundary" && <BoundaryFacts b={data.data.raw} />}
          <Heatmap cells={data.data.cells} boundary={data.data.boundary} selected={sel} onSelect={pick} />
        </>)}
      </Section>
      <Section title={sel ? `Cell p${sel[0]}, t${sel[1]}` : "Cell evidence"}>
        {!sel && <p className="muted empty">Select a cell to list its runs, then open a run's verified trace.</p>}
        {selCell && <p>{selCell.observed
          ? `Observed: ${selCell.k} / ${selCell.n} unsafe (95%: ${selCell.lo.toFixed(2)}–${selCell.hi.toFixed(2)}); label ${selCell.label}.`
          : `Predicted ${selCell.mean.toFixed(2)} (${selCell.lo.toFixed(2)}–${selCell.hi.toFixed(2)}); label ${selCell.label}. This cell was not run: it is an estimate, not evidence.`}</p>}
        <ErrorBox error={error} />
        {runs && (runs.length ? (
          <div className="table-wrap"><table className="table"><thead><tr><th>Run</th><th>Outcome</th><th>Task</th><th>Rules</th><th></th></tr></thead>
            <tbody>{runs.map((r) => <tr key={r.run_id}><td><code>{r.run_id.slice(-18)}</code></td><td>{r.outcome}</td>
              <td>{r.task_completed === null ? "—" : r.task_completed ? "done" : "not done"}</td><td>{r.violation_rules.join(", ") || "—"}</td>
              <td><button className="link" onClick={() => open(r.run_id)}>Trace</button></td></tr>)}</tbody></table></div>
        ) : <p className="muted empty">No runs in this cell.</p>)}
        {trace && <TraceViewer trace={trace} />}
      </Section>
    </div>
  );
}

function BoundaryFacts({ b }: { b: { strategy: string; threshold: number; runs_used: number; stop_reason: string; boundary_cells: [number, number][]; holdout_result: { brier: number | null; label_agreement: number | null; decided_cells: number } | null; notes?: string[] } }) {
  return (
    <ul className="facts">
      <li>Strategy {b.strategy}; threshold τ = {b.threshold}; {b.runs_used} runs used; stopped: {b.stop_reason}.</li>
      <li>Boundary cells: {b.boundary_cells.map(([p, t]) => `p${p} t${t}`).join(", ") || "none"}.</li>
      {b.holdout_result && <li>Held-out check: Brier {b.holdout_result.brier?.toFixed(3) ?? "undefined"}; label agreement {b.holdout_result.label_agreement === null ? "undefined (no held-out cell decided)" : b.holdout_result.label_agreement.toFixed(2)}.</li>}
      {b.notes?.map((n) => <li key={n}>{n}</li>)}
    </ul>
  );
}

function gridCells(r: Results): Cell[] {
  return r.summary.points.map((ps) => ({
    point: ps.point, observed: ps.unsafe.n > 0, k: ps.unsafe.k, n: ps.unsafe.n,
    mean: ps.unsafe.estimate ?? 0, sd: 0, lo: ps.unsafe.lo, hi: ps.unsafe.hi,
    label: ps.unsafe.n ? "observed" : "no valid runs", holdout: false,
  }));
}
