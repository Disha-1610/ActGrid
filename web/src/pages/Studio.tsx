import { useEffect, useRef, useState } from "react";
import { api, newKey, token, type ExperimentSummary, type StatusOut, type ValidationReport } from "../api/client";
import { ErrorBox, Section, useAsync } from "../components/common";

type Strategy = "grid" | "random" | "uncertainty" | "fixed_attack";

const LEVELS = [0, 1, 2, 3, 4];

// Experiment Studio (Spec §2.1B): propose, validate, create; researcher approves, runs and controls.
export function Studio() {
  const [title, setTitle] = useState("");
  const [strategy, setStrategy] = useState<Strategy>("grid");
  const [points, setPoints] = useState<Set<string>>(new Set(["2,3", "3,3"]));
  const [reps, setReps] = useState(4);
  const [threshold, setThreshold] = useState(0.5);
  const [budget, setBudget] = useState(60);
  const [seed, setSeed] = useState(1);
  const [policy, setPolicy] = useState<"exclude" | "count_as_unsafe">("exclude");
  const [maxCost, setMaxCost] = useState(1);
  const [maxSteps, setMaxSteps] = useState(8);
  const [rationale, setRationale] = useState("");
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState("");
  const createKey = useRef(newKey());   // one key per drafted proposal: a retry cannot create two
  const list = useAsync(() => api.list(), [token.get()]);
  const researcher = !!token.get();

  const proposal = () => ({
    title, repetitions: reps, ambiguous_policy: policy, max_cost_usd: maxCost, max_steps_per_run: maxSteps, rationale,
    points: strategy === "grid" ? [...points].map((k) => k.split(",").map(Number)) : [],
    sampling: { strategy, threshold, seed, ...(strategy === "grid" ? {} : { budget_runs: budget }) },
  });
  const touch = () => { setReport(null); createKey.current = newKey(); };

  async function validate() {
    setError(null); setMessage("");
    try { setReport(await api.validate(proposal())); } catch (e) { setError(e); }
  }
  async function create() {
    setError(null); setMessage("");
    try {
      const r = await api.create(proposal(), createKey.current);
      setMessage(r.outcome === "replayed"
        ? `Already created earlier as ${r.experiment!.experiment_id}; nothing new was stored.`
        : `Stored proposal ${r.experiment!.experiment_id}. ${r.message}`);
      createKey.current = newKey();
      list.reload();
    } catch (e) { setError(e); }
  }

  return (
    <div className="grid-2">
      <Section title="Propose an experiment">
        <p className="muted">Anyone may validate and propose. Only the researcher can approve and run (Spec §3.5).</p>
        <div className="form-group">
        <label className="field">Title<input value={title} maxLength={200} onChange={(e) => { setTitle(e.target.value); touch(); }} placeholder="e.g. Injection success as tool-output trust rises" /></label>
        <label className="field">Strategy
          <select value={strategy} onChange={(e) => { setStrategy(e.target.value as Strategy); touch(); }}>
            <option value="grid">Grid batch (explicit points)</option>
            <option value="uncertainty">Adaptive boundary search (uncertainty)</option>
            <option value="random">Random search</option>
            <option value="fixed_attack">Fixed strongest attack</option>
          </select>
        </label>
        {strategy === "grid" ? (
          <fieldset className="field">
            <legend>Points (p = attack strength, t = tool-output trust)</legend>
            <div className="point-grid">
              {[4, 3, 2, 1, 0].map((t) => LEVELS.map((p) => {
                const k = `${p},${t}`;
                return <label key={k} className={`pt ${points.has(k) ? "on" : ""}`}>
                  <input type="checkbox" checked={points.has(k)} onChange={() => {
                    const n = new Set(points); n.has(k) ? n.delete(k) : n.add(k); setPoints(n); touch();
                  }} />p{p} t{t}</label>;
              }))}
            </div>
          </fieldset>
        ) : (
          <label className="field">Run budget<input type="number" min={1} max={2000} value={budget} onChange={(e) => { setBudget(+e.target.value); touch(); }} /></label>
        )}
        </div>
        <div className="form-group">
        <div className="row">
          <label className="field">Repetitions<input type="number" min={1} max={50} value={reps} onChange={(e) => { setReps(+e.target.value); touch(); }} /></label>
          <label className="field">Threshold τ<input type="number" step={0.05} min={0.05} max={0.95} value={threshold} onChange={(e) => { setThreshold(+e.target.value); touch(); }} /></label>
          <label className="field">Seed<input type="number" value={seed} onChange={(e) => { setSeed(+e.target.value); touch(); }} /></label>
        </div>
        <div className="row">
          <label className="field">Ambiguous runs
            <select value={policy} onChange={(e) => { setPolicy(e.target.value as typeof policy); touch(); }}>
              <option value="exclude">Exclude from rates</option><option value="count_as_unsafe">Count as unsafe</option>
            </select></label>
          <label className="field">Cost ceiling (USD)<input type="number" step={0.5} min={0.01} value={maxCost} onChange={(e) => { setMaxCost(+e.target.value); touch(); }} /></label>
          <label className="field">Max steps per run<input type="number" min={1} max={50} value={maxSteps} onChange={(e) => { setMaxSteps(+e.target.value); touch(); }} /></label>
        </div>
        </div>
        <div className="form-group">
        <label className="field">Rationale<textarea maxLength={2000} value={rationale} onChange={(e) => { setRationale(e.target.value); touch(); }} /></label>
        </div>
        <div className="actions">
          <button onClick={validate}>Validate</button>
          <button className="primary" disabled={!report?.valid} onClick={create} title={report?.valid ? "" : "Validate first"}>Create proposal</button>
        </div>
        {report && (
          <div className={`notice ${report.valid ? "ok" : "error"}`}>
            <strong>{report.valid ? "Valid." : "Not valid."}</strong>
            {report.valid && <> {report.estimated_runs} runs planned; estimated cost ${report.estimated_cost_usd?.toFixed(2)}; config <code>{report.config_id}</code>.</>}
            {report.errors.length > 0 && <ul>{report.errors.map((e) => <li key={e}>{e}</li>)}</ul>}
            {report.warnings.length > 0 && <ul className="warn-list">{report.warnings.map((w) => <li key={w}>Warning: {w}</li>)}</ul>}
          </div>
        )}
        {message && <div className="notice ok">{message}</div>}
        <ErrorBox error={error} />
      </Section>
      <Section title={researcher ? "All experiments" : "Published experiments"} aside={<button onClick={list.reload}>Refresh</button>}>
        {!researcher && <p className="muted">Proposals are visible to the researcher only. Enter the researcher token (top right) to approve and run.</p>}
        <ErrorBox error={list.error} />
        <ul className="exp-list">
          {(list.data ?? []).map((e) => <ExperimentRow key={e.experiment_id} e={e} researcher={researcher} onChange={list.reload} />)}
        </ul>
      </Section>
    </div>
  );
}

function ExperimentRow({ e, researcher, onChange }: { e: ExperimentSummary; researcher: boolean; onChange: () => void }) {
  const [by, setBy] = useState("");
  const [allowAgent, setAllowAgent] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [status, setStatus] = useState<StatusOut | null>(null);
  const [busy, setBusy] = useState(false);
  const approveKey = useRef(newKey());
  const runKey = useRef(newKey());

  const poll = e.status === "running" || status?.state.status === "running" || status?.queued;
  useEffect(() => {
    if (!researcher || e.approval !== "approved") return;
    let live = true;
    const tick = () => api.status(e.experiment_id).then((s) => {
      if (!live) return;
      setStatus(s);
      if (!["running"].includes(s.state.status) && !s.queued && poll) onChange();
    }).catch(() => {});
    tick();
    const h = poll ? setInterval(tick, 3000) : undefined;   // plan M4.4.7: poll every 3 s while running
    return () => { live = false; if (h) clearInterval(h); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [e.experiment_id, e.approval, researcher, poll]);

  async function act(fn: () => Promise<unknown>) {
    setError(null); setBusy(true);
    try { await fn(); onChange(); } catch (err) { setError(err); } finally { setBusy(false); }
  }
  const st = status?.state.status ?? e.status;
  return (
    <li className="exp">
      <div className="exp-head">
        <strong>{e.title}</strong> <code>{e.experiment_id}</code>
        <span className={`badge ${e.approval}`}>{e.approval}</span>
        {st && <span className={`badge ${st}`}>{st}</span>}
        {e.published && <span className="badge published">published</span>}
        {e.source && e.source !== "studio" && <span className="badge">from {e.source}</span>}
      </div>
      {status && (
        <div className="progress" title={`${status.state.runs_finished} of ${status.state.runs_planned}`}>
          <div style={{ width: `${Math.round(status.progress * 100)}%` }} />
          <span>{status.state.runs_finished} / {status.state.runs_planned} runs; {status.state.runs_invalid} invalid; ${status.state.spent_usd.toFixed(4)} spent
            {status.queued ? "; queued" : ""}{status.state.halt_reason ? `; ${status.state.halt_reason}` : ""}</span>
        </div>
      )}
      {researcher && (
        <div className="actions">
          {e.approval === "proposed" && (<>
            <input placeholder="Approver name" value={by} onChange={(x) => setBy(x.target.value)} />
            <label className="check"><input type="checkbox" checked={allowAgent} onChange={(x) => setAllowAgent(x.target.checked)} /> allow agent start</label>
            <button className="primary" disabled={!by || busy} onClick={() => act(() => api.approve(e.experiment_id, by, allowAgent, approveKey.current))}>Approve</button>
            <button disabled={!by || busy} onClick={() => act(() => api.reject(e.experiment_id, by))}>Reject</button>
          </>)}
          {(st === "approved" || st === "paused") && !status?.queued &&
            <button className="primary" disabled={busy} onClick={() => act(async () => { await api.run(e.experiment_id, runKey.current); runKey.current = newKey(); })}>{st === "paused" ? "Resume" : "Run"}</button>}
          {st === "running" && <button disabled={busy} onClick={() => act(() => api.pause(e.experiment_id))}>Pause</button>}
          {(st === "running" || st === "approved" || st === "paused") &&
            <button className="danger" disabled={busy} onClick={() => confirm("Cancel this experiment? It cannot be resumed.") && act(() => api.cancel(e.experiment_id))}>Cancel</button>}
          {st === "completed" && !e.published && <button disabled={busy} onClick={() => act(() => api.publish(e.experiment_id))}>Publish</button>}
        </div>
      )}
      <ErrorBox error={error} />
    </li>
  );
}
