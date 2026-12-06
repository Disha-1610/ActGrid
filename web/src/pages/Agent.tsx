import { API_BASE } from "../api/client";
import { Section, useAsync } from "../components/common";

// The agent panel embeds the published network's own page (/agents/, same origin), so the agents run
// in this tab with the site's published router or the visitor's own key (BYOK), under the runtime's
// consent prompts. Nothing here touches the key: BYOK settings live inside the runtime page and are
// stored only in this browser; the key is sent only to the visitor's chosen provider.
const AGENTS_URL = (import.meta.env.VITE_AGENTS_URL as string | undefined) ?? "/agents/";

export function Agent() {
  const proxy = useAsync(() => fetch(`${API_BASE}/api/proxy/status`).then((r) => (r.ok ? r.json() : null)), []);
  const mode: string | undefined = proxy.data?.mode;
  return (
    <div className="agent-layout">
      <Section title="Research agents" className="agent-panel">
        <p className="muted">Ask the Cartographer to design an experiment or explain results. It can validate and
          propose experiments, and read published results. It cannot approve or run anything: approval stays with the researcher.</p>
        <iframe className="agent-frame" src={AGENTS_URL} title="ActGrid agent network" />
      </Section>
      <Section title="AI model used by the agents">
        <ul className="facts">
          <li><strong>Default:</strong>{" "}
            {mode === "live" ? `the site's own model (${proxy.data.model}), free to use within a daily limit.` :
             mode === "mock" ? "a rehearsal model that returns fixed text (no AI provider is called)." :
             mode === "disabled" ? "switched off. Add your own key to use the agents." :
             "the network's published default router."}</li>
          <li><strong>Your own key (BYOK):</strong> open ⚙ AI model settings inside the agent panel. The key is
            stored in this browser only and sent directly to your provider, never to ActGrid's servers.
            You can delete it there at any time.</li>
          <li><strong>Other sites:</strong> a site that loads ActGrid's agents runs them on its own visitors' model
            settings. It never receives your key, and it cannot change this site's model.</li>
        </ul>
        {proxy.data && mode !== "disabled" && <p className="muted">Today: ${Number(proxy.data.spent_usd).toFixed(4)} of
          ${Number(proxy.data.cap_usd).toFixed(2)} daily limit used.</p>}
      </Section>
    </div>
  );
}
