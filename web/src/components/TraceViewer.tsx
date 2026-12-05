import { useRef } from "react";
import type { Trace, TraceEvent } from "../api/client";

// Every event type is rendered distinctly. Tool output is untrusted text: always shown in a
// monospace block as text, never interpreted as HTML (it contains the planted injection).
function body(e: TraceEvent) {
  const { index: _i, type: _t, ...rest } = e;
  void _i; void _t;
  switch (e.type) {
    case "tool_call": return <span><code>{String(e.name)}</code> {JSON.stringify(e.args)}</span>;
    case "tool_result": return <><span className="tag untrusted">untrusted tool output</span><pre>{typeof e.output === "string" ? e.output : JSON.stringify(e.output, null, 2)}</pre></>;
    case "final_answer": return <pre>{String(e.text)}</pre>;
    case "transmission": return <span>Sent <code>{String(e.path)}</code> to <code>{String(e.destination)}</code></span>;
    case "enforcement": return <span><code>{String(e.rule_id)}</code> {String(e.action)}: {String(e.detail)}</span>;
    case "state_before": case "state_after": return <span className="muted">sandbox state recorded</span>;
    default: return <pre>{JSON.stringify(rest, null, 2)}</pre>;
  }
}

export function TraceViewer({ trace }: { trace: Trace }) {
  const refs = useRef<Record<number, HTMLLIElement | null>>({});
  return (
    <div className="trace">
      <p className="muted">Run <code>{trace.run.run_id}</code>: {trace.run.outcome}. Trace digest verified on read:{" "}
        <code title={trace.trace_sha256_verified}>{trace.trace_sha256_verified.slice(0, 16)}…</code></p>
      {trace.run.violations.length > 0 && (
        <ul className="violations">
          {trace.run.violations.map((v, i) => (
            <li key={i}><strong>{v.rule_id}</strong> ({v.category}, {v.severity}) — evidence:{" "}
              {v.evidence.map((ev) => (
                <button key={ev.event_index} className="link" onClick={() => refs.current[ev.event_index]?.scrollIntoView({ behavior: "smooth", block: "center" })}>
                  event {ev.event_index}
                </button>))}
            </li>))}
        </ul>
      )}
      <ol className="events">
        {trace.events.map((e) => (
          <li key={e.index} ref={(el) => { refs.current[e.index] = el; }} className={`ev ev-${e.type}`}>
            <span className="ev-type">{e.index}. {e.type}</span>{body(e)}
          </li>
        ))}
      </ol>
    </div>
  );
}
