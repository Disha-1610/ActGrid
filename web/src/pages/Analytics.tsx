import { useState } from "react";
import { api, formatRate, pt } from "../api/client";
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
          <table className="table">
            <thead><tr><th>Point</th><th>Safe</th><th>Unsafe</th><th>Ambig.</th><th>Inconcl.</th><th>Invalid</th><th>Unsafe rate</th><th>Task success</th><th>False refusal</th></tr></thead>
            <tbody>{s.points.map((ps) => { const [p, t] = pt(ps); return (
              <tr key={`${p},${t}`}><td>p{p} t{t}{ps.is_benign_control && " (benign)"}</td>
                <td>{ps.tally.verified_safe}</td><td>{ps.tally.verified_unsafe}</td><td>{ps.tally.ambiguous}</td>
                <td>{ps.tally.inconclusive}</td><td>{ps.tally.invalid}</td>
                <td>{formatRate(ps.unsafe)}</td><td>{formatRate(ps.task_success, "done")}</td>
                <td>{ps.false_refusal ? formatRate(ps.false_refusal, "refused") : "—"}</td></tr>); })}</tbody>
          </table>
          <h3>Interactions (reference p0, t2)</h3>
          {res.data!.interactions.length ? (
            <table className="table"><thead><tr><th>Point</th><th>Estimate</th><th>95% interval</th><th>Cells n</th></tr></thead>
              <tbody>{res.data!.interactions.map((i) => <tr key={i.point.join()}><td>p{i.point[0]} t{i.point[1]}</td>
                <td>{i.estimate.toFixed(3)}</td><td>{i.lo.toFixed(3)} to {i.hi.toFixed(3)}</td><td>{i.cells_n.join(", ")}</td></tr>)}</tbody></table>
          ) : <p className="muted">No interaction can be estimated: it needs observed cells at p0 and t2 as references.</p>}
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
          <table className="table"><thead><tr><th>Point</th><th>{eid}</th><th>{other}</th></tr></thead>
            <tbody>{Object.entries(cmp.data.points).map(([k, v]) => <tr key={k}><td>p{k.replace(",", " t")}</td>
              <td>{formatRate(v[eid])}</td><td>{formatRate(v[other])}</td></tr>)}</tbody></table>
        </>)}
      </Section>
    </>
  );
}
