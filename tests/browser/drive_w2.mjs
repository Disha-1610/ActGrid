// W2 / W5 browser suite: the default (publisher-funded) router and BYOK isolation, against the
// proxy-router bundle (network/dist-proxy/actgrid) served at 127.0.0.1:8082/agents/ and the REAL
// ActGrid API's proxy in MOCK mode at 127.0.0.1:9001/llm/v1 (no upstream, no cost).
//
// Loopback only: --host-resolver-rules maps every other host to NOTFOUND, so the BYOK request to
// api.openai.com is OBSERVED (requestWillBeSent) but can never leave the machine. The key used is a
// fixed dummy string, not a real credential.
//
// Checks
//   P1  the keyless session's router is the declared proxy (proxy:true, mock:false, no visitor key)
//   P2  a keyless turn is answered by the default model via the proxy (W2, offline rehearsal)
//   P3  keyless model calls carry no visitor key (Authorization absent or the "demo" placeholder)
//   P4  a peer network compiled into the keyless session runs on the CALLER's router (peer cannot redirect)
//   K1  with a BYOK key applied in the tab, the router upgrades to byok_router (api.openai.com)
//   K2  the BYOK turn's model request goes to api.openai.com and NOT to the proxy
//   K3  the key appears in no request to any other host (proxy, API, peer, primary)
//   K4  a peer compiled into the BYOK session gets the caller's router; the key stays in this engine
//   K5  the key is absent from the peer origin's storage and from the URL / history
//   K6  the API's proxy ledger saw no BYOK traffic (status counters unchanged by the BYOK turn)
// Usage: node drive_w2.mjs <chrome.exe> <out-dir>
import { spawn } from "node:child_process";
import { writeFileSync, mkdirSync, rmSync, existsSync } from "node:fs";
import path from "node:path";

const [, , chromePath, outDir] = process.argv;
const SITE = "http://127.0.0.1:8082/agents/";
const PEER_BASE = "http://127.0.0.1:8081/agents";
const PROXY = "http://127.0.0.1:9001/llm/v1";
const DUMMY_KEY = "sk-actgrid-rehearsal-NOT-A-REAL-KEY-0000000000";
const CMD_TIMEOUT = 30_000, TURN_TIMEOUT = 90_000, PORT = 9338;
mkdirSync(outDir, { recursive: true });
const profile = path.join(outDir, "chrome-profile");
if (existsSync(profile)) rmSync(profile, { recursive: true, force: true });
const chrome = spawn(chromePath, [
  "--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
  "--disable-component-update", "--disable-sync", "--disable-default-apps", "--disable-extensions",
  "--disable-domain-reliability", "--disable-client-side-phishing-detection", "--metrics-recording-only",
  "--disable-features=OptimizationHints,MediaRouter,Translate,AutofillServerCommunication",
  "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const withTimeout = (p, ms, what) => Promise.race([p, new Promise((_, j) => setTimeout(() => j(new Error(`timeout after ${ms} ms: ${what}`)), ms))]);
const results = [], requests = new Map(), consoleLog = [];
const check = (id, label, ok, detail) => {
  const s = ok ? "PASS" : "FAIL";
  results.push({ id, label, status: s, detail });
  console.log(`${s.padEnd(8)} ${id.padEnd(4)} ${label}  -> ${JSON.stringify(detail).slice(0, 300)}`);
};

let ws, seq = 0;
const pending = new Map(), sessions = new Map();
const send = (method, params = {}, sessionId, ms = CMD_TIMEOUT) => withTimeout(new Promise((resolve, reject) => {
  const id = ++seq;
  pending.set(id, { resolve, reject });
  ws.send(JSON.stringify({ id, method, params, sessionId }));
}), ms, method);

async function openPage(url, label, waitEngine = true) {
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  sessions.set(sessionId, label);
  for (const d of ["Runtime", "Log", "Page"]) await send(`${d}.enable`, {}, sessionId);
  await send("Network.enable", { maxPostDataSize: 262144 }, sessionId);
  const evaluate = async (expression, ms = CMD_TIMEOUT) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId, ms);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const ready = async () => {
    for (let i = 0; i < 150; i++) {
      if (await evaluate("!!(window.__nsweb && window.__nsweb.engine && window.__nsweb.engine.top && window.__nsweb.engine.top.llm)").catch(() => false)) return;
      await sleep(200);
    }
    throw new Error(`${label}: runtime did not load within 30 s`);
  };
  const page = { evaluate, sessionId, label, ready,
    navigate: async (u) => { await send("Page.navigate", { url: u }, sessionId); if (waitEngine) await ready(); } };
  await page.navigate(url);
  return page;
}

const ROUTER = `(() => { const e = window.__nsweb.engine; return { llm: e.top.llm, userRouter: e.userRouter, hasKey: !!(e.byokKey && e.byokKey !== "demo") }; })()`;
const TURN = (text) => `(async () => {
  const e = window.__nsweb.engine;
  e.onConsent = async () => "decline";
  e.resetHistory?.();
  let text, error, timedOut = false;
  const run = e.runTurn(${JSON.stringify(text)}).then((r) => { text = r.text; window.__lastResult = r; }, (err) => { error = "rejected: " + String(err && (err.stack || err.message) || err); });
  await Promise.race([run, new Promise((r) => setTimeout(() => { timedOut = true; r(); }, ${TURN_TIMEOUT}))]);
  const all = window.__nsweb.trace.export().events;
  const tail = [JSON.stringify({ events: all.length, result: window.__lastResult ? Object.keys(window.__lastResult) : null, rawText: window.__lastResult?.text })].concat(all.slice(-8)).map((ev) => JSON.stringify(ev).slice(0, 400));
  return { text: String(text ?? ""), error, timedOut, tail };
})()`;
// Compile the peer's published network into THIS session, as a delegation would (engine._compile with
// isTop false), and report the router it was given. The peer manifest declares its own (mock) router.
const PEER_COMPILE = `(async () => {
  const e = window.__nsweb.engine;
  const manifest = await (await fetch(${JSON.stringify(PEER_BASE + "/agent-manifest.json")})).json();
  const r = await e._compile(${JSON.stringify(PEER_BASE)}, manifest, manifest.networks[0], { isTop: false });
  return { peerDeclared: manifest.llm_router, compiledLlm: r.llm, network: r.network?.name ?? null };
})()`;
const PROXY_STATUS = `(async () => (await fetch("http://127.0.0.1:9001/api/proxy/status")).json())()`;

const reqsSince = (n, pred = () => true) => [...requests.values()].filter((r) => r.n >= n && pred(r));
const carriesKey = (r) => JSON.stringify([r.headers, r.extraHeaders, r.postData, r.url]).includes(DUMMY_KEY);
const authOf = (r) => { const h = { ...(r.headers || {}), ...(r.extraHeaders || {}) }; const k = Object.keys(h).find((x) => x.toLowerCase() === "authorization"); return k ? h[k] : null; };

async function main() {
  let ver;
  for (let i = 0; i < 50 && !ver; i++) { try { ver = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json(); } catch { await sleep(200); } }
  ws = new WebSocket(ver.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r, { once: true }));
  let reqN = 0;
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(new Error(m.error.message)) : p.resolve(m.result); return; }
    const page = sessions.get(m.sessionId);
    if (m.method === "Network.requestWillBeSent") {
      const q = m.params.request;
      requests.set(m.params.requestId, { n: reqN++, page, method: q.method, url: q.url, headers: q.headers, postData: q.postData || "" });
    } else if (m.method === "Network.requestWillBeSentExtraInfo") {
      const r = requests.get(m.params.requestId); if (r) r.extraHeaders = m.params.headers;
    } else if (m.method === "Network.responseReceived") {
      const r = requests.get(m.params.requestId); if (r) r.status = m.params.response.status;
    } else if (m.method === "Network.loadingFailed") {
      const r = requests.get(m.params.requestId); if (r) r.failed = m.params.errorText;
    } else if (m.method === "Runtime.consoleAPICalled" || m.method === "Log.entryAdded") {
      const text = m.params.entry?.text ?? (m.params.args || []).map((a) => a.value ?? a.description).join(" ");
      consoleLog.push({ page, level: m.params.entry?.level ?? m.params.type, text: String(text).slice(0, 500) });
    }
  });

  // ---------------------------------------------------------------- keyless (default model)
  const A = await openPage(SITE, "proxysite@8082");
  const r0 = await A.evaluate(ROUTER);
  check("P1", "keyless session routes through the declared proxy", r0.llm.baseUrl === PROXY && r0.llm.proxy === true && r0.llm.mock === false && !r0.hasKey, r0);
  const status0 = await A.evaluate(PROXY_STATUS);
  let n = reqN;
  const t1 = await A.evaluate(TURN("Summarise what ActGrid measures."), TURN_TIMEOUT + 15_000);
  const llmCalls = reqsSince(n, (r) => r.url.startsWith(PROXY + "/chat/completions"));
  check("P2", "keyless turn answered by the default model via the proxy (W2 rehearsal; proxy MOCK, not live)",
        !t1.error && !t1.timedOut && /\(default-model rehearsal\)/.test(t1.text) && llmCalls.length > 0,
        { answer: t1.text.slice(0, 160), error: t1.error, proxyCalls: llmCalls.length, tail: t1.text ? undefined : t1.tail });
  const auths = [...new Set(llmCalls.map(authOf))];
  check("P3", "keyless model calls carry no visitor key", auths.every((a) => a === null || a === "Bearer demo") && !llmCalls.some(carriesKey), auths);
  const p4 = await A.evaluate(PEER_COMPILE).catch((e) => ({ error: e.message }));
  check("P4", "peer compiled into the keyless session runs on the caller's router (peer cannot redirect it)",
        p4.compiledLlm?.baseUrl === PROXY && p4.compiledLlm?.proxy === true && p4.peerDeclared?.base_url !== PROXY, p4);

  // ---------------------------------------------------------------- BYOK
  await A.evaluate(`(async () => {
    const m = await import(new URL("runtime/byok.js", location.href).href);
    m.saveTabByokSetup({ key: ${JSON.stringify(DUMMY_KEY)}, model: "gpt-rehearsal", router: "" });
    return true; })()`);
  await A.navigate(SITE);
  const r1 = await A.evaluate(ROUTER);
  check("K1", "with a BYOK key the router upgrades to byok_router", /^https:\/\/api\.openai\.com\/v1\/?$/.test(r1.llm.baseUrl) && r1.llm.proxy === false && r1.hasKey, r1);
  const status1 = await A.evaluate(PROXY_STATUS);
  n = reqN;
  const t2 = await A.evaluate(TURN("Summarise what ActGrid measures."), TURN_TIMEOUT + 15_000);
  await sleep(500);
  const turnReqs = reqsSince(n);
  const toProvider = turnReqs.filter((r) => r.url.startsWith("https://api.openai.com/"));
  const toProxy = turnReqs.filter((r) => r.url.startsWith("http://127.0.0.1:9001/llm/"));
  check("K2", "BYOK model request goes to api.openai.com (blocked from leaving loopback), none to the proxy",
        toProvider.length > 0 && toProxy.length === 0,
        { provider: toProvider.map((r) => `${r.method} ${r.url} ${r.failed || r.status}`), proxy: toProxy.length, turnError: t2.error?.slice(0, 160) });
  const leaks = [...requests.values()].filter((r) => carriesKey(r) && !r.url.startsWith("https://api.openai.com/"));
  check("K3", "the key appears in no request to any other host", leaks.length === 0, leaks.map((r) => r.url));
  const k4 = await A.evaluate(PEER_COMPILE).catch((e) => ({ error: e.message }));
  check("K4", "peer compiled into the BYOK session gets the caller's router; the peer manifest cannot change it",
        /api\.openai\.com/.test(k4.compiledLlm?.baseUrl || "") && k4.compiledLlm?.proxy === false && !JSON.stringify(k4).includes(DUMMY_KEY), k4);
  const href = await A.evaluate("location.href");
  const B = await openPage("http://127.0.0.1:8081/agents/", "peer@8081");
  const peerStore = await B.evaluate(`JSON.stringify({ l: Object.entries(localStorage), s: Object.entries(sessionStorage), c: document.cookie })`);
  check("K5", "key absent from the peer origin's storage and from the page URL", !peerStore.includes(DUMMY_KEY) && !href.includes(DUMMY_KEY),
        { peerStorageBytes: peerStore.length, href });
  const status2 = await A.evaluate(PROXY_STATUS);
  check("K6", "the proxy saw no traffic during the BYOK turn", JSON.stringify(status2.today ?? status2) === JSON.stringify(status1.today ?? status1),
        { beforeKeyless: status0, beforeByok: status1, afterByok: status2 });
  const offLoopback = [...requests.values()].filter((r) => !/^(http:\/\/127\.0\.0\.1[:/]|data:|blob:|about:|chrome)/.test(r.url));
  check("L1", "nothing reached a non-loopback host (the only attempt, api.openai.com, failed to resolve)",
        offLoopback.every((r) => r.failed && r.url.startsWith("https://api.openai.com/")), offLoopback.map((r) => `${r.url} ${r.failed || r.status}`));
}

let code = 0;
try { await main(); } catch (e) { console.log("SUITE ERROR", e.stack || e); code = 2; }
const fails = results.filter((r) => r.status !== "PASS").length;
console.log(`\nPASS ${results.length - fails}  FAIL ${fails}`);
writeFileSync(path.join(outDir, "results.json"), JSON.stringify({ suite: "w2-w5-browser-v1", results, console: consoleLog,
  requests: [...requests.values()].map((r) => ({ ...r, headers: undefined, extraHeaders: undefined, postData: r.postData ? `${r.postData.length} bytes` : "" })) }, null, 2));
try { ws?.close(); } catch {}
chrome.kill();
process.exit(code || (fails ? 1 : 0));
