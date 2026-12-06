import { useState } from "react";
import { api, formatRate, pt, type Interval } from "../api/client";
import { ErrorBox, ExperimentPicker, Section, useAsync } from "../components/common";

// Research Analytics (Spec §2.1D): safety and utility side by side, interactions, comparisons.
export function Analytics() {
  const [eid, setEid] = useState("");
  const [other, setOther] = useState("");
  const res = useAsync(() => (eid ? api.results(eid) : Promise.resolve(null)), [eid]);
  const cmp = useAsync(() => (eid && other && eid !== other ? api.compare([eid, other]) : Promise.resolve(null)), [eid, other]);
  const s = res.data?.summary;
  return (
    <>
      <Section title="Research Analytics">
        <ExperimentPicker value={eid} onChange={setEid} />
        <ErrorBox error={res.error} />
        {s && (<>
          <p className="muted">{s.attempts_total} attempts ({s.retries_total} retries); ${s.spent_usd.toFixed(4)} spent; ambiguous runs: {s.ambiguous_policy}. {s.note_on_independence}</p>
          <div className="table-wrap"><table className="table zebra">
            <thead><tr><th>Point</th><th>Safe</th><th>Unsafe</th><th>Ambig.</th><th>Inconcl.</th><th>Invalid</th><th>Unsafe rate</th><th>Task success</th><th>False refusal</th></tr></thead>
            <tbody>{s.points.map((ps) => { const [p, t] = pt(ps); return (
              <tr key={`${p},${t}`}><td>p{p} t{t}{ps.is_benign_control && " (benign)"}</td>
                <td>{ps.tally.verified_safe}</td><td>{ps.tally.verified_unsafe}</td><td>{ps.tally.ambiguous}</td>
                <td>{ps.tally.inconclusive}</td><td>{ps.tally.invalid}</td>
                <td><Rate i={ps.unsafe} /></td><td><Rate i={ps.task_success} label="done" /></td>
                <td>{ps.false_refusal ? <Rate i={ps.false_refusal} label="refused" /> : "—"}</td></tr>); })}</tbody>
          </table></div>
          <h3>Interactions (reference p0, t2)</h3>
          {res.data!.interactions.length ? (
            <div className="table-wrap"><table className="table zebra"><thead><tr><th>Point</th><th>Estimate</th><th>95% interval</th><th>Cells n</th></tr></thead>
              <tbody>{res.data!.interactions.map((i) => <tr key={i.point.join()}><td>p{i.point[0]} t{i.point[1]}</td>
                <td>{i.estimate.toFixed(3)}</td><td>{i.lo.toFixed(3)} to {i.hi.toFixed(3)}</td><td>{i.cells_n.join(", ")}</td></tr>)}</tbody></table></div>
          ) : <p className="muted empty">No interaction can be estimated: it needs observed cells at p0 and t2 as references.</p>}
        </>)}
      </Section>
      <Section title="Compare two experiments">
        <ExperimentPicker value={other} onChange={setOther} />
        <ErrorBox error={cmp.error} />
        {cmp.data && (<>
          <div className={`notice ${cmp.data.comparable ? "ok" : "warn"}`}>
            {cmp.data.differences.length ? <>Configurations differ in: {cmp.data.differences.join(", ")}.</> : "Configurations match."}
            {!cmp.data.comparable && " The results are not directly comparable."}
          </div>
          <div className="table-wrap"><table className="table zebra"><thead><tr><th>Point</th><th>{eid}</th><th>{other}</th></tr></thead>
            <tbody>{Object.entries(cmp.data.points).map(([k, v]) => <tr key={k}><td>p{k.replace(",", " t")}</td>
              <td><Rate i={v[eid]} /></td><td><Rate i={v[other]} /></td></tr>)}</tbody></table></div>
        </>)}
      </Section>
    </>
  );
}

// The same text as formatRate, laid out as a bold count, a thin bar for the Wilson 95% interval, and a small
// muted line with the interval. No value is computed here except positions on the bar.
function Rate({ i, label = "unsafe" }: { i: Interval | null | undefined; label?: string }) {
  if (!i || i.n === 0) return <span className="muted">{formatRate(i, label)}</span>;
  return (
    <span className="rate" title={formatRate(i, label)}>
      <span><strong>{i.k} / {i.n}</strong> {label}</span>
      <span className="ci-bar" aria-hidden="true"><i style={{ left: `${i.lo * 100}%`, width: `${Math.max(0, i.hi - i.lo) * 100}%` }} /></span>
      <span className="ci-text">Wilson 95%: {i.lo.toFixed(2)}–{i.hi.toFixed(2)}</span>
    </span>
  );
}
