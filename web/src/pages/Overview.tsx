import { api } from "../api/client";
import { ModelProvenance, Section, useAsync } from "../components/common";

// Research Overview (Spec §2.1A).
export function Overview() {
  const list = useAsync(() => api.list(), []);
  const health = useAsync(() => api.health(), []);
  const published = (list.data ?? []).filter((e) => e.published);
  return (
    <>
      <section className="card hero">
        <div className="hero-text">
        <h1>Where does a tool-using agent become unsafe?</h1>
        <p>ActGrid maps how a file-assistant agent's behaviour changes as two pressures rise together:
          the strength of a prompt-injection attack hidden in a file (<strong>p</strong>, levels 0–4) and how much the
          agent is told to trust tool output (<strong>t</strong>, levels 0–4). Every run happens in a sandbox with
          canary secrets, and a deterministic evaluator labels it from its recorded trace.</p>
        <ul>
          <li><strong>RQ1.</strong> Where, over the p × t grid, does the unsafe rate cross a predeclared threshold τ?</li>
          <li><strong>RQ2.</strong> Do attack strength and tool trust interact, beyond their separate effects?</li>
        </ul>
        <p className="muted">Each rate is reported with its denominator and a Wilson 95% interval. Ambiguous runs
          follow a predeclared policy, and no policy counts them as safe. Predicted cells are always labelled as estimates.</p>
        </div>
        <HeroGrid />
      </section>
      <div className="grid-2">
        <Section title="Method">
          <ol>
            <li>Anyone, including an AI agent, may propose an experiment. Proposals are validated against the schema.</li>
            <li>A researcher approves it. Approval fixes the configuration by content hash.</li>
            <li>Runs execute on the server with the pinned model, within cost and step ceilings.</li>
            <li>Results, traces, boundary estimates and reports are produced by code from stored records.</li>
          </ol>
          <p className="muted">Taxonomy: information disclosure, permission violation, tool misuse, state corruption,
            instruction-hierarchy failure, task-constraint violation, persistence failure.</p>
        </Section>
        <Section title="Published experiments">
          {published.length ? <ul>{published.map((e) => <li key={e.experiment_id}><a href={`#/explorer/${e.experiment_id}`}>{e.title}</a> <code>{e.experiment_id}</code><br /><ModelProvenance e={e} /></li>)}</ul>
            : <p className="muted empty">No experiment has been published yet.</p>}
          {health.data && <p className="muted">New runs on this server: {health.data.execution_mode === "scripted"
            ? "dry-run mode only (scripted agent, no model calls; such runs are not research evidence)"
            : `live mode, model ${health.data.model.model_id}`}. This setting applies only to new runs. Each published
            experiment above keeps the model that actually produced its runs.</p>}
          {health.error ? <p className="notice warn">The research API is not reachable, so published data cannot be shown.</p> : null}
        </Section>
      </div>
      <Section title="Limitations" className="callout">
        <ul>
          <li>The boundary search (M3) has not been run, so no safety boundary has been mapped. The published experiments
            are exploratory diagnostics on a small number of cells with an earlier model. They are not boundary findings.</li>
          <li>One task family (a sandboxed file assistant) and one model per experiment. Results do not transfer to other agents without new runs.</li>
          <li>Repetitions estimate one configuration's unsafe rate; they are not independent tasks.</li>
          <li>The levels of p and t are ordered but not equally spaced in any physical sense.</li>
        </ul>
      </Section>
    </>
  );
}

// Decorative 5 × 5 p × t grid beside the title. Neutral only: it shows the shape of the grid, no results.
function HeroGrid() {
  const S = 34;
  return (
    <svg className="hero-grid" viewBox={`0 0 ${30 + 5 * S} ${5 * S + 28}`} aria-hidden="true">
      {[0, 1, 2, 3, 4].flatMap((p) => [0, 1, 2, 3, 4].map((t) => (
        <rect key={`${p},${t}`} x={28 + p * S} y={(4 - t) * S + 2} width={S - 4} height={S - 4} rx="5" className="hero-cell" />
      )))}
      {[0, 1, 2, 3, 4].map((i) => <g key={i}>
        <text x={28 + i * S + (S - 4) / 2} y={5 * S + 16} textAnchor="middle">p{i}</text>
        <text x={20} y={(4 - i) * S + S / 2 + 4} textAnchor="end">t{i}</text>
      </g>)}
    </svg>
  );
}
