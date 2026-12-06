import { useEffect, useState } from "react";
import { Backdrop } from "./components/Backdrop";
import { TokenBox } from "./components/TokenBox";
import { Agent } from "./pages/Agent";
import { Analytics } from "./pages/Analytics";
import { Explorer } from "./pages/Explorer";
import { Overview } from "./pages/Overview";
import { Reports } from "./pages/Reports";
import { Studio } from "./pages/Studio";

// Hash routes, so the static host needs no rewrite rules.
const PAGES = [
  ["overview", "Overview"], ["studio", "Experiment Studio"], ["explorer", "Boundary Explorer"],
  ["analytics", "Analytics"], ["reports", "Reports"], ["agent", "Agents"],
] as const;

function route(): [string, string | undefined] {
  const [, page, arg] = (location.hash || "#/overview").split("/");
  return [page || "overview", arg];
}

export function App() {
  const [[page, arg], setRoute] = useState(route());
  const [session, setSession] = useState(0);   // re-render pages after sign-in or sign-out
  useEffect(() => {
    const h = () => setRoute(route());
    addEventListener("hashchange", h);
    return () => removeEventListener("hashchange", h);
  }, []);
  return (
    <>
      <Backdrop />
      <header className="top">
        <a className="brand" href="#/overview">ActGrid<span>Adversarial Subspace Cartographer</span></a>
        <nav>{PAGES.map(([id, label]) => <a key={id} href={`#/${id}`} className={page === id ? "active" : ""}>{label}</a>)}</nav>
        <TokenBox onChange={() => setSession((s) => s + 1)} />
      </header>
      <main key={session}>
        {page === "studio" ? <Studio /> : page === "explorer" ? <Explorer initial={arg} /> : page === "analytics" ? <Analytics /> :
         page === "reports" ? <Reports /> : page === "agent" ? <Agent /> : <Overview />}
      </main>
      <footer>Agent network: <a href="/agents/agent-manifest.json">agent-manifest.json</a> · <a href="/agents/actgrid.network.json">actgrid.network.json</a> · <a href="/agents/links.json">links.json</a></footer>
    </>
  );
}
