// B1p: production variant of B1 (W1, D1.1), read-only.
//
// drive.mjs B1 requires the keyless mock router (router === "browser://mock"), so it can only pass on a
// mock-router build such as /agents-rehearsal/. This check judges the PRODUCTION bundle at /agents/: the
// same conditions as B1, except that the router must equal the router declared by the public manifest,
// fetched independently of the browser. B1 in drive.mjs is unchanged.
//
// Read-only: it opens the page and reads what the runtime loaded. It runs no chat turn, so no model,
// proxy or MCP tool is called. Usage: node drive_b1_prod.mjs <chrome.exe> <out-dir>
// Target: ACTGRID_TEST_SITE (default loopback), path /agents/ (fixed: this check is for production only).
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { writeFileSync, mkdirSync, rmSync, existsSync } from "node:fs";
import path from "node:path";
import { SITE, RESOLVER_RULES, describeTargets } from "./targets.mjs";

const [, , chromePath, outDir] = process.argv;
if (!chromePath || !outDir) { console.error("usage: node drive_b1_prod.mjs <chrome.exe> <out-dir>"); process.exit(2); }
const BASE = SITE + "/agents/";
const CMD_TIMEOUT = 30_000, PORT = 9339;
// The suite's own client name: Cloudflare refuses some default client names (deployment.md §5).
const UA = "actgrid-acceptance/1.0";
mkdirSync(outDir, { recursive: true });
const profile = path.join(outDir, "chrome-profile");
if (existsSync(profile)) rmSync(profile, { recursive: true, force: true });
const chrome = spawn(chromePath, [
  "--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
  "--disable-component-update", "--disable-sync", "--disable-default-apps", "--disable-extensions",
  "--disable-domain-reliability", "--disable-client-side-phishing-detection", "--metrics-recording-only",
  "--disable-features=OptimizationHints,MediaRouter,Translate,AutofillServerCommunication",
  RESOLVER_RULES, "about:blank",
], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const withTimeout = (p, ms, what) => Promise.race([p, new Promise((_, j) => setTimeout(() => j(new Error(`timeout after ${ms} ms: ${what}`)), ms))]);
const results = [], requests = [], consoleLog = [];
const check = (id, label, ok, detail) => {
  const s = ok ? "PASS" : "FAIL";
  results.push({ id, label, status: s, detail });
  console.log(`${s.padEnd(8)} ${id.padEnd(5)} ${label}  -> ${JSON.stringify(detail).slice(0, 400)}`);
};

let ws, seq = 0;
const pending = new Map();
const send = (method, params = {}, sessionId) => withTimeout(new Promise((resolve, reject) => {
  const id = ++seq;
  pending.set(id, { resolve, reject });
  ws.send(JSON.stringify({ id, method, params, sessionId }));
}), CMD_TIMEOUT, method);

async function fetchPublic(url) {
  const r = await fetch(url, { headers: { "User-Agent": UA }, cache: "no-store" });
  const body = Buffer.from(await r.arrayBuffer());
  return { status: r.status, body, sha256: createHash("sha256").update(body).digest("hex") };
}

async function main() {
  let ver;
  for (let i = 0; i < 150 && !ver; i++) { try { ver = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json(); } catch { await sleep(200); } }
  ws = new WebSocket(ver.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r, { once: true }));
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(new Error(m.error.message)) : p.resolve(m.result); return; }
    if (m.method === "Network.requestWillBeSent") requests.push({ method: m.params.request.method, url: m.params.request.url });
    if (m.method === "Runtime.exceptionThrown") consoleLog.push({ type: "exception", text: m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text });
    if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") consoleLog.push({ type: "error", text: (m.params.args || []).map((a) => a.value ?? a.description).join(" ") });
  });

  // 1. The public manifest and network, fetched outside the browser (the declared values to compare with).
  const manifestRes = await fetchPublic(BASE + "agent-manifest.json");
  const networkRes = await fetchPublic(BASE + "actgrid.network.json");
  const manifest = manifestRes.status === 200 ? JSON.parse(manifestRes.body.toString("utf-8")) : null;
  const declaredRouter = manifest?.llm_router?.base_url ?? null;
  let networkAgents = null;
  try { networkAgents = (JSON.parse(networkRes.body.toString("utf-8")).tools || []).map((t) => t.name); } catch { /* not JSON */ }

  // 2. The runtime in a fresh browser profile.
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  for (const d of ["Runtime", "Network", "Page"]) await send(`${d}.enable`, {}, sessionId);
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  await send("Page.navigate", { url: BASE }, sessionId);
  let ready = false;
  for (let i = 0; i < 150 && !ready; i++) {
    ready = await evaluate("!!(window.__nsweb && window.__nsweb.engine && window.__nsweb.engine.top && window.__nsweb.engine.top.llm)").catch(() => false);
    if (!ready) await sleep(200);
  }
  // Same expression as drive.mjs B1, plus the router the runtime actually uses (llm.baseUrl).
  const load = ready ? await evaluate(`(() => { const e = window.__nsweb.engine; return { name: e.top.network.name, frontMan: e.top.network.findFrontMan(),
     agents: (e.top.network.config.tools||[]).map(t=>t.name), router: e.top.manifest.llm_router?.base_url, activeRouter: e.top.llm?.baseUrl ?? null,
     mock: e.mockLLM, ui: !!document.querySelector('#ns-input'), href: location.href }; })()`) : null;

  const conds = {
    manifest_served: manifestRes.status === 200,
    network_served: networkRes.status === 200,
    network_json_lists_loaded_agents: Array.isArray(networkAgents) && JSON.stringify(networkAgents) === JSON.stringify(load?.agents ?? []),
    runtime_loaded: ready,
    name: load?.name === "actgrid",
    front_man: load?.frontMan === "cartographer_orchestrator",
    three_agents: (load?.agents || []).length === 3,
    ui_present: load?.ui === true,
    router_declared_by_public_manifest: !!declaredRouter && load?.router === declaredRouter,
    active_router_is_declared_router: !!declaredRouter && load?.activeRouter === declaredRouter,
    not_mock: load?.mock === false,
    page_is_production_path: load?.href === BASE,
  };
  check("B1p", "production ActGrid bundle loads and validates in the browser; router matches the public manifest (W1)",
    Object.values(conds).every(Boolean), { conds, load, declaredRouter });
  const modelOrTool = requests.filter((r) => r.method === "POST");
  check("B1r", "read-only: no POST request (no model, proxy or MCP call) during the check", modelOrTool.length === 0, modelOrTool);

  const pass = results.filter((r) => r.status === "PASS").length, fail = results.length - pass;
  writeFileSync(path.join(outDir, "results.json"), JSON.stringify({
    suite: "b1-production-v1", browser: ver.Browser, targets: describeTargets(), base: BASE, ran_at: new Date().toISOString(),
    artefacts: { "agent-manifest.json": { status: manifestRes.status, sha256: manifestRes.sha256 },
                 "actgrid.network.json": { status: networkRes.status, sha256: networkRes.sha256 } },
    declared_router: declaredRouter, results, console: consoleLog, requests,
  }, null, 2));
  console.log(`PASS ${pass}  FAIL ${fail}`);
  return fail;
}

main().then((fail) => { chrome.kill(); process.exit(fail ? 1 : 0); }, (e) => { console.error(e); chrome.kill(); process.exit(2); });
