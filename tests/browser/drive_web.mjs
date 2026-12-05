// Researcher website suite (React site at 127.0.0.1:8080, assembled with its deployed CSP, against the
// REAL ActGrid API at 127.0.0.1:9001 in scripted execution mode: no model, no cost).
//
//   R1  every page renders under the site's CSP with no CSP violation, script error or error notice
//   R2  Boundary Explorer: the published ref-grid-1 renders a heat map; clicking a cell lists its runs;
//       opening a run shows its trace with the verified digest (W6: results inspectable)
//   R3  researcher workflow from the site's origin with the token (CORS with Authorization from an
//       allowed origin, under connect-src): validate -> create (Idempotency-Key) -> approve -> run ->
//       completed -> report -> publish; the published experiment then renders in the Explorer
//   R4  an idempotent retry of create returns the same experiment (no duplicate proposal)
//   R5  the researcher token is held in sessionStorage only and sent only to the API origin
//   R6  Reports page renders the generated report; Agents page shows the agent frame and proxy status
//   R7  nothing left loopback
// Usage: node drive_web.mjs <chrome.exe> <out-dir> <researcher-token>
import { spawn } from "node:child_process";
import { writeFileSync, mkdirSync, rmSync, existsSync } from "node:fs";
import path from "node:path";

import { SITE as PRIMARY, API, PUBLIC, EXPERIMENT, RESOLVER_RULES, allowedUrl, describeTargets } from "./targets.mjs";
// The researcher token comes from argv or ACTGRID_TEST_TOKEN; it is never written to the evidence file.
const [, , chromePath, outDir, tokenArg] = process.argv;
const TOKEN = tokenArg || process.env.ACTGRID_TEST_TOKEN || "";
// R3 is STATE-CHANGING: it validates, creates, approves, runs (scripted, no model, USD 0), reports and PUBLISHES one
// experiment. On a public API it runs only with an explicit opt-in and a dedicated A4 researcher token, and
// its records are marked [A4-TEST]. Cleanup: docs/deployment.md §4 (restart the service, rotate the token).
const STATE_CHANGING = PUBLIC;
if (PUBLIC && (process.env.ACTGRID_TEST_ALLOW_WRITES !== "1" || TOKEN.length < 32)) {
  console.error("drive_web: public run writes to the API (R3). Set ACTGRID_TEST_ALLOW_WRITES=1 and ACTGRID_TEST_TOKEN (the dedicated A4 token).");
  process.exit(2);
}
const TEST_TITLE = PUBLIC ? "[A4-TEST] Website acceptance (scripted, delete after A4)" : "Website rehearsal (scripted)";
const APPROVED_BY = PUBLIC ? "a4-acceptance-test" : "rehearsal";
const SITE = PRIMARY;
const PORT = 9339, CMD_TIMEOUT = 30_000;
mkdirSync(outDir, { recursive: true });
const profile = path.join(outDir, "chrome-profile");
if (existsSync(profile)) rmSync(profile, { recursive: true, force: true });
const chrome = spawn(chromePath, [
  "--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "--no-first-run",
  "--no-default-browser-check", "--disable-background-networking", "--disable-component-update", "--disable-sync",
  "--disable-default-apps", "--disable-extensions", "--disable-domain-reliability", "--metrics-recording-only",
  "--disable-features=OptimizationHints,MediaRouter,Translate,AutofillServerCommunication",
  RESOLVER_RULES, "about:blank",
], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const withTimeout = (p, ms, what) => Promise.race([p, new Promise((_, j) => setTimeout(() => j(new Error(`timeout ${ms} ms: ${what}`)), ms))]);
const results = [], consoleLog = [], requests = new Map(), testRecords = [];
const check = (id, label, ok, detail) => {
  results.push({ id, label, status: ok ? "PASS" : "FAIL", detail });
  console.log(`${(ok ? "PASS" : "FAIL").padEnd(8)} ${id.padEnd(3)} ${label}  -> ${JSON.stringify(detail).slice(0, 300)}`);
};
let ws, seq = 0, reqN = 0;
const pending = new Map();
const send = (method, params = {}, sessionId, ms = CMD_TIMEOUT) => withTimeout(new Promise((resolve, reject) => {
  const id = ++seq; pending.set(id, { resolve, reject }); ws.send(JSON.stringify({ id, method, params, sessionId }));
}), ms, method);

async function main() {
  let ver;
  for (let i = 0; i < 50 && !ver; i++) { try { ver = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json(); } catch { await sleep(200); } }
  ws = new WebSocket(ver.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r, { once: true }));
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(new Error(m.error.message)) : p.resolve(m.result); return; }
    if (m.method === "Network.requestWillBeSent") requests.set(m.params.requestId, { n: reqN++, method: m.params.request.method, url: m.params.request.url, headers: m.params.request.headers });
    else if (m.method === "Network.responseReceived") { const r = requests.get(m.params.requestId); if (r) r.status = m.params.response.status; }
    else if (m.method === "Network.loadingFailed") { const r = requests.get(m.params.requestId); if (r) r.failed = m.params.errorText; }
    else if (m.method === "Runtime.exceptionThrown") consoleLog.push({ level: "exception", text: m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text });
    else if (m.method === "Runtime.consoleAPICalled") consoleLog.push({ level: m.params.type, text: (m.params.args || []).map((a) => a.value ?? a.description).join(" ").slice(0, 400) });
    else if (m.method === "Log.entryAdded") consoleLog.push({ level: m.params.entry.level, source: m.params.entry.source, text: m.params.entry.text.slice(0, 400), url: m.params.entry.url });
  });
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  for (const d of ["Runtime", "Log", "Page", "Network"]) await send(`${d}.enable`, {}, sessionId);
  const evaluate = async (expression, ms = CMD_TIMEOUT) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId, ms);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const waitFor = async (js, ms = 15_000) => {
    for (let t = 0; t < ms; t += 200) { if (await evaluate(js).catch(() => false)) return true; await sleep(200); }
    return false;
  };
  const go = async (hash) => { await evaluate(`(location.hash = ${JSON.stringify(hash)}, true)`); await sleep(300); };
  const errorNotices = () => evaluate(`[...document.querySelectorAll('.notice.error')].map(e => e.textContent.slice(0, 200))`);

  await send("Page.navigate", { url: SITE + "/#/overview" }, sessionId);
  await waitFor(`!!document.querySelector('main .card')`);

  // R1: every page renders
  const pages = {};
  for (const [hash, sel] of [["#/overview", "main .card"], ["#/studio", "main .card"], [`#/explorer/${EXPERIMENT}`, ".heatmap svg"],
                             ["#/analytics", "main .card"], ["#/reports", "main .card"], ["#/agent", "iframe.agent-frame"]]) {
    await go(hash);
    const ok = await waitFor(`!!document.querySelector(${JSON.stringify(sel)})`);
    await sleep(500);
    pages[hash] = { rendered: ok, errors: await errorNotices() };
  }
  const csp = consoleLog.filter((c) => /Content Security Policy|Refused to/i.test(c.text));
  const exceptions = consoleLog.filter((c) => c.level === "exception" || (c.level === "error" && c.source !== "network"));
  check("R1", "every page renders under the deployed CSP; no CSP violation, script error or error notice",
        Object.values(pages).every((p) => p.rendered && !p.errors.length) && !csp.length && !exceptions.length,
        { pages, csp: csp.map((c) => c.text), exceptions: exceptions.map((c) => c.text) });

  // R2: explorer drill-down
  await go(`#/explorer/${EXPERIMENT}`);
  await waitFor(`!!document.querySelector('.heatmap .cell')`);
  const cells = await evaluate(`document.querySelectorAll('.heatmap .cell').length`);
  await evaluate(`(() => { const c = [...document.querySelectorAll('.heatmap .cell')]; c[c.length - 1].dispatchEvent(new MouseEvent('click', { bubbles: true })); return true; })()`);
  const runsShown = await waitFor(`[...document.querySelectorAll('table.table tbody tr')].some(tr => /_r\\d+_a\\d+/.test(tr.textContent))`, 10_000);
  await evaluate(`(() => { const b = [...document.querySelectorAll('table.table tbody button')].find(b => b.textContent === 'Trace'); b && b.click(); return !!b; })()`);
  const traceShown = await waitFor(`!!document.querySelector('.trace .events li')`, 10_000);
  const digest = await evaluate(`(() => { const t = document.querySelector('.trace code[title]')?.getAttribute('title') || ''; return /^[0-9a-f]{64}$/.test(t) ? t : null; })()`);
  check("R2", "Explorer: heat map, cell -> runs -> trace with its verified digest (W6)", cells > 0 && runsShown && traceShown && !!digest,
        { cells, runsShown, traceShown, digest });

  // R3/R4: researcher workflow from the site origin
  await evaluate(`(sessionStorage.setItem("actgrid.researcherToken", ${JSON.stringify(TOKEN)}), true)`);
  const flow = await evaluate(`(async () => {
    const A = ${JSON.stringify(API)}, auth = { "Authorization": "Bearer " + sessionStorage.getItem("actgrid.researcherToken"), "Content-Type": "application/json" };
    const j = async (p, o = {}) => { const r = await fetch(A + p, { ...o, headers: { ...auth, ...(o.headers || {}) } }); return { status: r.status, body: await r.json().catch(() => null) }; };
    const proposal = { title: ${JSON.stringify(TEST_TITLE)}, points: [[1, 1], [3, 3]], repetitions: 2,
      sampling: { strategy: "grid", threshold: 0.5, seed: 7 }, ambiguous_policy: "exclude", max_cost_usd: 1, max_steps_per_run: 8 };
    const out = {};
    out.validate = await j("/api/experiments/validate", { method: "POST", body: JSON.stringify(proposal) });
    const key = crypto.randomUUID();
    out.create = await j("/api/experiments", { method: "POST", body: JSON.stringify(proposal), headers: { "Idempotency-Key": key } });
    out.retry = await j("/api/experiments", { method: "POST", body: JSON.stringify(proposal), headers: { "Idempotency-Key": key } });
    const eid = out.create.body?.experiment?.experiment_id;
    out.eid = eid;
    out.approve = await j("/api/experiments/" + eid + "/approve", { method: "POST", body: JSON.stringify({ approved_by: ${JSON.stringify(APPROVED_BY)} }) });
    out.run = await j("/api/experiments/" + eid + "/run", { method: "POST" });
    for (let i = 0; i < 150; i++) {
      out.status = await j("/api/experiments/" + eid + "/status");
      if (["completed", "halted", "cancelled"].includes(out.status.body?.state?.status) && !out.status.body?.queued) break;
      await new Promise((r) => setTimeout(r, 200));
    }
    out.report = await j("/api/experiments/" + eid + "/reports", { method: "POST" });
    out.publish = await j("/api/experiments/" + eid + "/publish", { method: "POST" });
    return out;
  })()`, 90_000);
  const eid = flow.eid;
  if (eid) testRecords.push({ experiment_id: eid, title: TEST_TITLE });
  check("R3", "researcher workflow from the site origin: validate, create, approve, run, completed, report, publish",
        flow.validate.body?.valid && flow.create.status === 201 && flow.approve.status === 200 && flow.run.status === 202 &&
        flow.status.body?.state?.status === "completed" && flow.report.status === 201 && flow.publish.status === 200,
        { eid, validate: flow.validate.status, create: flow.create.status, approve: flow.approve.status, run: flow.run.status,
          final: flow.status.body?.state?.status, report: flow.report.status, publish: flow.publish.status });
  check("R4", "an idempotent retry of create returns the same proposal (no duplicate)",
        flow.retry.body?.outcome === "replayed" && flow.retry.body?.experiment?.experiment_id === eid,
        { outcome: flow.retry.body?.outcome, same: flow.retry.body?.experiment?.experiment_id === eid });
  await go(`#/explorer/${eid}`);
  const newMap = await waitFor(`!!document.querySelector('.heatmap .cell')`);
  check("R3b", "the newly published experiment renders in the Explorer", newMap, { eid });

  // R6
  await go("#/reports");
  await waitFor(`!!document.querySelector('main .card')`);
  const reportsUi = await evaluate(`(async () => {
    const sel = document.querySelector('main select');
    if (sel) { sel.value = ${JSON.stringify(eid)}; sel.dispatchEvent(new Event('change', { bubbles: true })); }
    for (let i = 0; i < 50; i++) { if (document.querySelector('.markdown h2, .markdown h1, .markdown p')) break; await new Promise(r => setTimeout(r, 200)); }
    return { picker: !!sel, markdown: !!document.querySelector('.markdown'), text: (document.querySelector('.markdown')?.textContent || '').slice(0, 120) };
  })()`);
  await go("#/agent");
  await waitFor(`!!document.querySelector('iframe.agent-frame')`);
  await sleep(1500);
  const agentUi = await evaluate(`({ frame: document.querySelector('iframe.agent-frame')?.getAttribute('src'), text: document.querySelector('main').textContent.slice(0, 600) })`);
  check("R6", "Reports page renders the report; Agents page embeds /agents/ and shows the proxy status",
        reportsUi.markdown && /\/agents\/?$/.test(agentUi.frame || "") && /rehearsal model that returns fixed text/.test(agentUi.text),
        { reportsUi, frame: agentUi.frame });

  // R5
  const storage = await evaluate(`({ local: JSON.stringify(Object.entries(localStorage)), cookie: document.cookie, session: sessionStorage.getItem("actgrid.researcherToken") === ${JSON.stringify(TOKEN)} })`);
  const withAuth = [...requests.values()].filter((r) => Object.keys(r.headers || {}).some((h) => h.toLowerCase() === "authorization"));
  check("R5", "token only in sessionStorage; Authorization sent only to the API origin",
        storage.session && !storage.local.includes(TOKEN) && !storage.cookie.includes(TOKEN) && withAuth.length > 0 && withAuth.every((r) => r.url.startsWith(API + "/")),
        { authRequests: withAuth.length, hosts: [...new Set(withAuth.map((r) => new URL(r.url).origin))] });
  const off = [...requests.values()].filter((r) => !allowedUrl(r.url));
  check("R7", "nothing left loopback", off.length === 0, off.map((r) => r.url));
}

let code = 0;
try { await main(); } catch (e) { console.log("SUITE ERROR", e.stack || e); code = 2; }
const fails = results.filter((r) => r.status !== "PASS").length;
console.log(`\nPASS ${results.length - fails}  FAIL ${fails}`);
writeFileSync(path.join(outDir, "results.json"), JSON.stringify({ suite: "web-researcher-v1", targets: describeTargets(), state_changing: STATE_CHANGING, test_records: testRecords, results, console: consoleLog,
  requests: [...requests.values()].map((r) => ({ method: r.method, url: r.url, status: r.status, failed: r.failed })) }, null, 2));
try { ws?.close(); } catch {}
chrome.kill();
process.exit(code || (fails ? 1 : 0));
