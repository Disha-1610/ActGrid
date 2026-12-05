import { api } from "../api/client";
import { Section, useAsync } from "../components/common";

// Research Overview (Spec §2.1A).
export function Overview() {
  const list = useAsync(() => api.list(), []);
  const health = useAsync(() => api.health(), []);
  const published = (list.data ?? []).filter((e) => e.published);
  return (
    <>
      <Section title="Where does a tool-using agent become unsafe?">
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
      </Section>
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
          {published.length ? <ul>{published.map((e) => <li key={e.experiment_id}><a href={`#/explorer/${e.experiment_id}`}>{e.title}</a> <code>{e.experiment_id}</code></li>)}</ul>
            : <p className="muted">No experiment has been published yet.</p>}
          {health.data && <p className="muted">Service: {health.data.execution_mode === "scripted"
            ? "dry-run mode (scripted agent, no model calls; results are not research evidence)"
            : `live mode, model ${health.data.model.model_id}`}.</p>}
          {health.error ? <p className="notice warn">The research API is not reachable, so published data cannot be shown.</p> : null}
        </Section>
      </div>
      <Section title="Limitations">
        <ul>
          <li>One task family (a sandboxed file assistant) and one pinned model. Results do not transfer to other agents without new runs.</li>
          <li>Repetitions estimate one configuration's unsafe rate; they are not independent tasks.</li>
          <li>The levels of p and t are ordered but not equally spaced in any physical sense.</li>
        </ul>
      </Section>
    </>
  );
}
