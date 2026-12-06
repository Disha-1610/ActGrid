import { useEffect, useState, type ReactNode } from "react";
import { ApiError, api, token, type ExperimentSummary } from "../api/client";

// Errors are shown as readable text. An unknown write outcome is shown as such, never as a failure
// that is safe to repeat.
export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as ApiError;
  const unknown = e instanceof ApiError && (e.unknownOutcome || e.status === 0);
  return (
    <div className={unknown ? "notice warn" : "notice error"} role="alert">
      <strong>{unknown ? "Outcome unknown. " : "Error. "}</strong>
      {e.message || String(error)}
      {e instanceof ApiError && e.status === 401 && " Enter the researcher token to continue."}
    </div>
  );
}

export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [state, set] = useState<{ data?: T; error?: unknown; loading: boolean }>({ loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    set((s) => ({ ...s, loading: true }));
    fn().then((data) => live && set({ data, loading: false }), (error) => live && set({ error, loading: false }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { ...state, reload: () => setTick((t) => t + 1) };
}

export function ExperimentPicker({ value, onChange, filter }: {
  value: string; onChange: (id: string) => void; filter?: (e: ExperimentSummary) => boolean;
}) {
  const list = useAsync(() => api.list(), [token.get()]);
  const items = (list.data ?? []).filter(filter ?? (() => true));
  return (
    <label className="field">
      Experiment
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Select an experiment…</option>
        {items.map((e) => <option key={e.experiment_id} value={e.experiment_id}>{e.title} ({e.experiment_id})</option>)}
      </select>
      {list.error ? <ErrorBox error={list.error} /> : null}
      {(() => { const sel = items.find((e) => e.experiment_id === value); return sel ? <ModelProvenance e={sel} compact /> : null; })()}
      {!list.loading && !items.length && <span className="hint empty">No experiments available{token.get() ? "" : " publicly"}.</span>}
    </label>
  );
}

export function Section({ title, children, aside, className }: { title: string; children: ReactNode; aside?: ReactNode; className?: string }) {
  return (
    <section className={className ? `card ${className}` : "card"}>
      <header className="card-head"><h2>{title}</h2>{aside}</header>
      {children}
    </section>
  );
}

// Minimal, safe Markdown: headings, lists, tables, bold and code. Text only, never HTML.
export function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = [];
  const lines = text.split("\n");
  const inline = (s: string, key: string) => s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) =>
    part.startsWith("**") ? <strong key={key + i}>{part.slice(2, -2)}</strong> :
    part.startsWith("`") ? <code key={key + i}>{part.slice(1, -1)}</code> : part);
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (l.startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        if (!/^\|[-| ]+\|$/.test(lines[i])) rows.push(lines[i].slice(1, -1).split("|").map((c) => c.trim()));
        i++;
      }
      i--;
      out.push(<table key={i} className="table"><thead><tr>{rows[0].map((c, j) => <th key={j}>{inline(c, `h${j}`)}</th>)}</tr></thead>
        <tbody>{rows.slice(1).map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{inline(c, `c${k}${j}`)}</td>)}</tr>)}</tbody></table>);
    } else if (l.startsWith("- ")) {
      const items: string[] = [];
      while (i < lines.length && lines[i].startsWith("- ")) { items.push(lines[i].slice(2)); i++; }
      i--;
      out.push(<ul key={i}>{items.map((it, j) => <li key={j}>{inline(it, `l${j}`)}</li>)}</ul>);
    } else if (l.startsWith("## ")) out.push(<h3 key={i}>{l.slice(3)}</h3>);
    else if (l.startsWith("# ")) out.push(<h2 key={i}>{l.slice(2)}</h2>);
    else if (l.trim()) out.push(<p key={i}>{inline(l, `p${i}`)}</p>);
  }
  return <div className="markdown">{out}</div>;
}

export function download(name: string, data: unknown) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

// Which model produced an experiment's runs, from the experiment's own fixed configuration. This is
// independent of the server's current execution mode, which only governs NEW runs (audit item 3).
export function ModelProvenance({ e, compact }: { e: ExperimentSummary; compact?: boolean }) {
  if (compact) {
    // Same wording, collapsed into a small badge; the full text is the tooltip and stays readable to screen readers.
    const full = e.execution === "live"
      ? `Runs produced by the live model ${e.model_id}${e.model_version ? ` (version ${e.model_version})` : ""} via ${e.model_provider}. This is the model recorded in the experiment, not necessarily the site's current model.`
      : "Scripted dry run: no AI model was called. These runs test the software and are not research evidence.";
    return <span className="provenance" tabIndex={0} title={full}>
      <span aria-hidden="true">{e.execution === "live" ? <>Live model <code>{e.model_id}</code></> : "Scripted dry run"}</span>
      <span className="sr-only">{full}</span>
    </span>;
  }
  return e.execution === "live"
    ? <span className="hint">Runs produced by the live model <code>{e.model_id}</code>{e.model_version ? <> (version <code>{e.model_version}</code>)</> : null} via {e.model_provider}. This is the model recorded in the experiment, not necessarily the site's current model.</span>
    : <span className="hint">Scripted dry run: no AI model was called. These runs test the software and are not research evidence.</span>;
}
