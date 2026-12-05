// M4a browser suite v5 (B1-B28, B21u): v4 plus
//   - B18c option 3 (approved 5 December 2026): a cancelled GET SSE stream is accepted ONLY when it is
//     tied to one MCP session (mcp-session-id issued by that endpoint's initialize response and carried
//     by the GET), received 200 text/event-stream before it was cancelled, and was cancelled after a
//     recorded turn-end cleanup (MultiServerMCPClient.close called from closeMcpSessions in runTurn)
//     for that endpoint, inside that turn. Everything else still fails B18c and B18.
//   - B21u: run-time positive and negative control of the caller-side allow.from_downstream filter.
// Usage: node drive.mjs <chrome.exe> <out-dir> <stub-call-log>   (normally via run_suite.py)
// Isolation: loopback only (--host-resolver-rules), Chrome background services off, keyless mock router.
// Runtime under test: the shipped static bundle (ts-package/engine.js; findings R0).
// Every DevTools command has a timeout; every agent turn races an in-page timer, and on timeout the
// harness records where the turn stopped (last trace events) instead of waiting forever.
import { spawn, execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { writeFileSync, readFileSync, mkdirSync, rmSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const [, , chromePath, outDir, stubLogArg] = process.argv;
const HERE = path.dirname(fileURLToPath(import.meta.url));
import { SITE, PEER, API, PUBLIC, AGENTS_PATH, EXPERIMENT, RESOLVER_RULES, under, hostOf, allowedUrl, describeTargets } from "./targets.mjs";
// Server-side MCP call log (ACTGRID_CALL_LOG on the API, or the stub). A public deployment has none unless one is
// passed explicitly; checks that need it then report UNVERIFIED, never PASS (no assertion is weakened).
// ACTGRID_TEST_CALL_LOG=remote (public targets, or loopback with the test-only override below): read the
// temporary, token-protected A4 log from the API
// (api/test_call_log.py) through call_log_client.mjs. A read failure stops the suite; it is never "no calls".
// Test-only: ACTGRID_TEST_REMOTE_LOG_LOOPBACK=1 exercises remote mode against a LOOPBACK API
// (tests/browser/run_remote_log.py). It is refused when any target is public, so it cannot alter a public run.
const LOOPBACK_REMOTE = process.env.ACTGRID_TEST_REMOTE_LOG_LOOPBACK === "1";
if (LOOPBACK_REMOTE && (PUBLIC || process.env.ACTGRID_TEST_CALL_LOG !== "remote")) {
  throw new Error("ACTGRID_TEST_REMOTE_LOG_LOOPBACK=1 is only for loopback targets with ACTGRID_TEST_CALL_LOG=remote");
}
const REMOTE_LOG = (PUBLIC || LOOPBACK_REMOTE) && process.env.ACTGRID_TEST_CALL_LOG === "remote";
// NEGATIVE CONTROL ONLY (tests/browser/run_remote_log.py --negative-control): deliberately treats the given
// unrelated session hashes as the browser's own, to prove the isolation checks detect contamination. Allowed
// only together with the loopback override, so never on a public run; the evidence is labelled accordingly.
const NEGATIVE_CONTROL = (process.env.ACTGRID_TEST_NEGATIVE_CONTROL_SESSIONS || "").split(",").filter(Boolean);
if (NEGATIVE_CONTROL.length && (!LOOPBACK_REMOTE || !NEGATIVE_CONTROL.every((h) => /^[0-9a-f]{64}$/.test(h)))) {
  throw new Error("ACTGRID_TEST_NEGATIVE_CONTROL_SESSIONS is a loopback-only negative control of sha256 hashes");
}
// Optional expected API process instance (restart probe): a stricter expectation only; it never relaxes a check.
const EXPECTED_INSTANCE = process.env.ACTGRID_TEST_LOG_INSTANCE || null;
if (EXPECTED_INSTANCE && !/^[0-9a-f]{32}$/.test(EXPECTED_INSTANCE)) throw new Error("ACTGRID_TEST_LOG_INSTANCE is not an instance ID");
const STUB_LOG = stubLogArg || (REMOTE_LOG ? "remote" : PUBLIC ? null : path.join(HERE, "calls.jsonl"));
const MARK = "[actgrid-harness]";
const DEMO = "demo-customer-token-123";      // value the shipped ui.js injects (finding R1.1, D6)
const CMD_TIMEOUT = 30_000;                  // any single DevTools command
const TURN_TIMEOUT = 180_000;                // one agent turn (in-page race)
const SUITE_TIMEOUT = 25 * 60_000;           // whole suite: hard stop
mkdirSync(outDir, { recursive: true });
const profile = path.join(outDir, "chrome-profile");
if (existsSync(profile)) rmSync(profile, { recursive: true, force: true });
const PORT = 9337;
const chrome = spawn(chromePath, [
  "--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
  "--disable-component-update", "--disable-sync", "--disable-default-apps", "--disable-extensions",
  "--disable-domain-reliability", "--disable-client-side-phishing-detection", "--metrics-recording-only",
  "--disable-features=OptimizationHints,MediaRouter,Translate,AutofillServerCommunication",
  RESOLVER_RULES,
  "about:blank",
], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const withTimeout = (p, ms, what) => Promise.race([p, new Promise((_, j) => setTimeout(() => j(new Error(`timeout after ${ms} ms: ${what}`)), ms))]);
const results = [], consoleLog = [], turns = [];
const net = new Map(); // requestId -> {page, method, url, postData, status, failed, canceled, t0, tEnd, seq*}
// Every CDP event gets a sequence number in arrival order. Ordering across domains (console marks vs
// network events) is judged by this sequence; if the browser ever delivered them out of order the
// B18c rule below would REJECT, never accept, so the ordering assumption cannot hide a failure.
let evSeq = 0;
const marks = []; // harness marks from the page: {seq, page, type, ...}
const check = (id, label, ok, detail, status) => {
  const s = status || (ok === null ? "UNVERIFIED" : ok ? "PASS" : "FAIL");
  results.push({ id, label, status: s, detail });
  console.log(`${s.padEnd(8)} ${id.padEnd(5)} ${label}${detail !== undefined ? "  -> " + String(typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 300) : ""}`);
};
const HAVE_LOG = STUB_LOG !== null;
// ok when the log exists; null (UNVERIFIED) when the server-side part cannot be observed, unless the
// browser-side part already FAILS, which stays FAIL.
const withLog = (browserOk, logOk) => (!browserOk ? false : HAVE_LOG ? logOk : null);
// Remote mode: the client aborts (non-zero exit, so execFileSync throws and the suite stops) on any error or
// if the API process instance changes after the first read. Only entries recorded in MCP sessions that the
// server issued to THIS browser count (session hashes observed through DevTools); anything else is ignored.
let logInstance = EXPECTED_INSTANCE;
const logStats = { readCount: 0, entriesTotal: 0, entriesOwn: 0, sessionsObserved: 0 };
const sha256 = (s) => createHash("sha256").update(s).digest("hex");
const ownSessions = () => new Set([...[...net.values()].flatMap((q) => [q.sid, q.respSid]).filter(Boolean).map(sha256), ...NEGATIVE_CONTROL]);
// Isolation evidence (remote mode): the execution window of each log-dependent check and every log read with the
// sequence numbers it attributed to this browser. Recording only; no check reads these.
const logWindows = [], logReads = [];
let openWindow = null;
const windowStart = (id) => { openWindow = { id, start: Date.now() / 1000 }; };
const windowEnd = (id) => { if (openWindow?.id === id) { logWindows.push({ ...openWindow, end: Date.now() / 1000 }); openWindow = null; } };
const remoteCalls = () => {
  const out = JSON.parse(execFileSync(process.execPath, [path.join(HERE, "call_log_client.mjs"), API, ...(logInstance ? [logInstance] : [])],
    { encoding: "utf8", timeout: 60_000, stdio: ["ignore", "pipe", "inherit"] }));
  logInstance = logInstance || out.instance;
  const own = ownSessions();
  const mine = out.entries.filter((e) => own.has(e.session));
  logReads.push({ t: Date.now() / 1000, window: openWindow?.id || null, total: out.entries.length, ownSeqs: mine.map((e) => e.seq) });
  Object.assign(logStats, { readCount: logStats.readCount + 1, entriesTotal: out.entries.length, entriesOwn: mine.length, sessionsObserved: own.size });
  return mine;
};
const stubCalls = () => STUB_LOG === "remote" ? remoteCalls() : (HAVE_LOG && existsSync(STUB_LOG) ? readFileSync(STUB_LOG, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)) : []);
const callsSince = (n) => stubCalls().slice(n);

let ws, seq = 0;
const pending = new Map(), sessions = new Map();
const send = (method, params = {}, sessionId, ms = CMD_TIMEOUT) => withTimeout(new Promise((resolve, reject) => {
  const id = ++seq;
  pending.set(id, { resolve, reject });
  ws.send(JSON.stringify({ id, method, params, sessionId }));
}), ms, method);

async function openPage(url, label) {
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  sessions.set(sessionId, label);
  for (const domain of ["Runtime", "Log", "Page"]) await send(`${domain}.enable`, {}, sessionId);
  await send("Network.enable", { maxPostDataSize: 65536 }, sessionId);
  await send("Page.navigate", { url }, sessionId);
  const evaluate = async (expression, ms = CMD_TIMEOUT) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId, ms);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const ready = async () => {
    for (let i = 0; i < 150; i++) {
      if (await evaluate("!!(window.__nsweb && window.__nsweb.engine && window.__nsweb.engine.top)").catch(() => false)) return;
      await sleep(200);
    }
    throw new Error(`${label}: runtime did not finish loading within 30 s`);
  };
  await ready();
  return { evaluate, sessionId, ready, label };
}

// Observes the shipped engine's own methods (no behaviour change):
//  _resolvePeer(url, chain, request): what neuro-san hands to a peer (outbound sly_data)
//  _traceMessage(message): peer messages carrying sly_data (inbound)
// Turn-end cleanup observer. It wraps the close() of the bundle's OWN MultiServerMCPClient (the same
// module instance the runtime uses: same URL, so the browser returns the cached module) and emits a
// mark with the client's server URLs and whether the call came from closeMcpSessions inside runTurn.
// It changes no behaviour: the original close() runs unchanged.
const INSTRUMENT = `(async () => {
  const e = window.__nsweb.engine;
  const mod = await import(new URL("runtime/ts-package/generated/neuro-san/neuro-san.mjs", location.href).href);
  const C = mod.MultiServerMCPClient;
  if (!C.prototype.__actgridObserved) {
    const close = C.prototype.close;
    C.prototype.close = function (...args) {
      let urls = [];
      try { urls = Object.values(this.config.mcpServers || {}).map((s) => s.url).filter(Boolean); } catch {}
      const stack = String(new Error().stack || "");
      console.debug(${JSON.stringify(MARK)} + " " + JSON.stringify({ type: "mcp-close", turn: window.__turnName || null, urls,
        fromCleanup: /closeMcpSessions/.test(stack) && /runTurn/.test(stack) }));
      return close.apply(this, args);
    };
    C.prototype.__actgridObserved = true;
  }
  if (!window.__inst) {
    window.__inst = { peerRequests: [], peerMessages: [] };
    const resolve = e._resolvePeer.bind(e);
    e._resolvePeer = async (url, chain, request, spans) => {
      window.__inst.peerRequests.push({ url, slyKeys: Object.keys(request?.sly_data || {}), sly: request?.sly_data || null });
      const resolved = await resolve(url, chain, request, spans);
      // B21u only: the peer releases the listed keys upstream (in memory, test-only).
      if (window.__peerUpstream && resolved?.config?.tools) {
        const front = resolved.config.tools[0];
        front.allow = { ...(front.allow || {}), to_upstream: { sly_data: window.__peerUpstream } };
      }
      return resolved;
    };
    const traceMessage = e._traceMessage.bind(e);
    e._traceMessage = (message, parent) => {
      const fromPeer = Array.isArray(message?.origin) && message.origin.some((o) => /^https?:/.test(o?.tool || ""));
      if (fromPeer && message?.sly_data && Object.keys(message.sly_data).length) window.__inst.peerMessages.push({ type: message.type, slyKeys: Object.keys(message.sly_data) });
      return traceMessage(message, parent);
    };
  }
  return true;
})()`;
const PRELUDE = (decision) => `(() => {
  window.__consents = [];
  window.__nsweb.engine.onConsent = async (info) => { window.__consents.push({ kind: info.kind, phase: info.phase, peerOrigin: info.peerOrigin }); return ${JSON.stringify(decision)}; };
  window.__nsweb.engine.resetHistory?.();
  window.__inst.peerRequests = []; window.__inst.peerMessages = [];
  window.__traceStart = window.__nsweb.trace.export().events.length;
  return true; })()`;
const PRELUDE_HOOK = (hookJs) => `(() => {
  window.__nsweb.engine.onConsent = ${hookJs};
  window.__nsweb.engine.resetHistory?.();
  window.__inst.peerRequests = []; window.__inst.peerMessages = [];
  window.__traceStart = window.__nsweb.trace.export().events.length;
  window.__consents = [];
  return true; })()`;
// Same call the shipped UI made before the patch (ui.js:559), including its injected sly_data; raced against a timer.
const TURN = (text) => `(async () => {
  let text, error, timedOut = false;
  const run = window.__nsweb.engine.runTurn(${JSON.stringify(text)}, { slyData: { backend_token: ${JSON.stringify(DEMO)} } })
    .then((r) => { text = r.text; }, (e) => { error = String(e && e.message || e); });
  await Promise.race([run, new Promise((r) => setTimeout(() => { timedOut = true; r(); }, ${TURN_TIMEOUT}))]);
  const events = window.__nsweb.trace.export().events.slice(window.__traceStart);
  const tools = events.filter(e => e.kind === "tool" && e.tool).map(e => ({ tool: e.tool, toolKind: e.toolKind, phase: e.phase, status: e.status, error: e.error }));
  return { text: String(text ?? ''), error, timedOut, consents: window.__consents, inst: window.__inst,
           toolStarts: [...new Set(tools.filter(t => t.phase === 'start' || !t.phase).map(t => t.tool))],
           toolErrors: tools.filter(t => t.status === 'error').map(t => t.tool + ': ' + String(t.error).slice(0, 160)),
           tail: events.slice(-12).map(e => JSON.stringify(e).slice(0, 300)),
           events: events.map(e => ({ kind: e.kind, json: JSON.stringify(e).slice(0, 600) })) };
})()`;
const RESOLVE = (url, extra = "") => `(async () => {
  const e = window.__nsweb.engine;
  e.composition = { remoteCalls: 0, peerCalls: new Map(), maxRemoteCalls: 12, maxCallsPerPeer: 3, agentCalls: 1, maxAgentCalls: 48, deadlineSeconds: 180, deadline: Date.now() + 180000 };
  ${extra}
  try { const r = await e._resolvePeer(${JSON.stringify(url)}, [], { user_message: { text: "probe" } }, new Map()); return r.answer != null ? "answer: " + r.answer : "loaded: " + r.name; }
  catch (err) { return "error: " + err.message; }
})()`;
const has = (events, re) => events.some((e) => re.test(e.json));
const kindCount = (events, k) => events.filter((e) => e.kind === k).length;

const markJs = (obj) => `console.debug(${JSON.stringify(MARK)} + " " + ${JSON.stringify(JSON.stringify(obj))})`;
const turnStart = (page, name) => page.evaluate(`(() => { window.__turnName = ${JSON.stringify(name)}; ${markJs({ type: "turn-start", turn: name })}; return true; })()`);
const turnEnd = (page, name) => page.evaluate(`(() => { ${markJs({ type: "turn-end", turn: name })}; window.__turnName = null; return true; })()`);
const closedNotes = (events) => events.filter((e) => e.kind === "mcp_sessions_closed").map((e) => { try { return JSON.parse(e.json).count ?? null; } catch { return null; } });

async function turn(page, name, decision, text, turnJs) {
  await page.evaluate(PRELUDE(decision));
  await turnStart(page, name);
  const t0 = Date.now();
  const r = await page.evaluate((turnJs || TURN)(text), TURN_TIMEOUT + 20_000);
  await turnEnd(page, name);
  r.closedNotes = closedNotes(r.events);
  const record = { page: page.label, name, decision, ms: Date.now() - t0, timedOut: r.timedOut, error: r.error,
                   toolStarts: r.toolStarts, toolErrors: r.toolErrors, consents: r.consents,
                   peerRequests: r.inst.peerRequests.map((p) => ({ url: p.url, slyKeys: p.slyKeys })), mcpSessionsClosedNotes: r.closedNotes, tail: r.timedOut ? r.tail : undefined };
  turns.push(record);
  console.log(`  turn ${name}: ${record.ms} ms${r.timedOut ? " TIMED OUT" : ""}; tools=${JSON.stringify(r.toolStarts)}; peerRequests=${r.inst.peerRequests.length}${r.error ? "; error=" + r.error : ""}`);
  return r;
}

const hardStop = setTimeout(() => { console.log("SUITE HARD TIMEOUT"); finish(2); }, SUITE_TIMEOUT);
let finished = false, browserVersion = null;
async function finish(code) {
  if (finished) return; finished = true;
  clearTimeout(hardStop);
  const requests = [...net.values()];
  writeFileSync(path.join(outDir, "results.json"), JSON.stringify({ suite: "m4a-browser-v5", browser: browserVersion, targets: describeTargets(), call_log: { mode: STUB_LOG === "remote" ? "remote" : HAVE_LOG ? "file" : "none", instance: logInstance, loopbackOverride: LOOPBACK_REMOTE, negativeControl: NEGATIVE_CONTROL.length > 0, ...logStats, windows: logWindows, reads: logReads }, results, turns, marks, console: consoleLog, requests }, null, 2));
  try { ws?.close(); } catch {}
  chrome.kill();
  await sleep(800);
  const n = (s) => results.filter((r) => r.status === s).length;
  console.log(`\nPASS ${n("PASS")}  FAIL ${n("FAIL")}  UNTESTED ${n("UNTESTED")}; ${consoleLog.length} console entries; ${requests.length} requests`);
  process.exit(code ?? (n("FAIL") ? 1 : 0));
}

try {
  let version;
  for (let i = 0; i < 50 && !version; i++) { try { version = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json(); } catch { await sleep(200); } }
  if (!version) throw new Error("Chrome DevTools endpoint did not start");
  ws = new WebSocket(version.webSocketDebuggerUrl);
  await withTimeout(new Promise((r, j) => { ws.onopen = r; ws.onerror = j; }), CMD_TIMEOUT, "websocket open");
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id); pending.delete(msg.id);
      msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
      return;
    }
    const page = sessions.get(msg.sessionId) || "browser";
    const p = msg.params || {};
    const seqNow = ++evSeq;
    if (msg.method === "Runtime.consoleAPICalled") {
      const text = p.args.map((a) => a.value ?? a.description ?? "").join(" ");
      if (p.type === "debug" && text.startsWith(MARK + " ")) { try { marks.push({ seq: seqNow, page, ...JSON.parse(text.slice(MARK.length + 1)) }); } catch {} }
      else consoleLog.push({ page, level: p.type, text: text.slice(0, 400) });
    }
    if (msg.method === "Runtime.exceptionThrown") consoleLog.push({ page, level: "exception", text: (p.exceptionDetails.exception?.description || p.exceptionDetails.text || "").slice(0, 400) });
    if (msg.method === "Log.entryAdded") consoleLog.push({ page, level: `log-${p.entry.level}`, text: `${p.entry.text} ${p.entry.url || ""}`.slice(0, 400) });
    const hdr = (h, name) => { for (const [k, v] of Object.entries(h || {})) if (k.toLowerCase() === name) return v; return undefined; };
    if (msg.method === "Network.requestWillBeSent") net.set(p.requestId, { requestId: p.requestId, page, method: p.request.method, url: p.request.url, headers: p.request.headers, sid: hdr(p.request.headers, "mcp-session-id"), postData: p.request.postData ? p.request.postData.slice(0, 400) : undefined, t0: p.timestamp, seqStart: seqNow, initiator: p.initiator?.type });
    if (msg.method === "Network.responseReceived") { const r = net.get(p.requestId); if (r) { r.status = p.response.status; r.mime = p.response.mimeType; r.tResp = p.timestamp; r.seqResp = seqNow; r.respSid = hdr(p.response.headers, "mcp-session-id"); } }
    if (msg.method === "Network.loadingFinished") { const r = net.get(p.requestId); if (r) { r.tEnd = p.timestamp; r.seqEnd = seqNow; } }
    if (msg.method === "Network.loadingFailed") {
      const r = net.get(p.requestId);
      if (r) { r.failed = p.errorText; r.canceled = !!p.canceled; r.tEnd = p.timestamp; r.seqEnd = seqNow; }
      consoleLog.push({ page, level: "network-failed", requestId: p.requestId, text: `${p.errorText} ${p.canceled ? "(canceled)" : ""} ${p.corsErrorStatus ? JSON.stringify(p.corsErrorStatus) : ""} ${r ? r.method + " " + r.url : ""}` });
    }
  };
  browserVersion = version.Browser;
  console.log(`Browser: ${version.Browser}`);

  // ====================== primary site, origin 8080 ======================
  const A = await openPage(SITE + AGENTS_PATH, "actgrid@8080");
  await A.evaluate(INSTRUMENT);
  const load = await A.evaluate(`(() => { const e = window.__nsweb.engine; return { name: e.top.network.name, frontMan: e.top.network.findFrontMan(),
     agents: (e.top.network.config.tools||[]).map(t=>t.name), router: e.top.manifest.llm_router?.base_url, mock: e.mockLLM, ui: !!document.querySelector('#ns-input') }; })()`);
  check("B1", "ActGrid bundle loads and validates in the browser (W1)", load.name === "actgrid" && load.frontMan === "cartographer_orchestrator" && load.agents.length === 3 && load.ui && load.router === "browser://mock", load);

  windowStart("B3");
  let before = stubCalls().length;
  const t2 = await turn(A, "t2", "allow", `What did experiment ${EXPERIMENT} find, and how certain is it?`);
  const c2 = callsSince(before);
  windowEnd("B3");
  const endpoints = [...new Set(c2.map((c) => c.endpoint))].sort();
  check("B2", "front man delegates to both internal agents (W3)", !t2.timedOut && !t2.error && t2.toolStarts.includes("experiment_designer") && t2.toolStarts.includes("research_analyst"), t2.toolStarts);
  check("B3", "MCP calls reach all three role endpoints (W3)", withLog(true, ["analysis", "propose", "status"].every((e) => endpoints.includes(e))), c2.map((c) => `${c.endpoint}:${c.tool}`));
  check("B4", "no call reached the full /mcp endpoint; run_experiment never called (K1)", withLog(true, c2.length > 0 && !c2.some((c) => c.endpoint === "full" || c.tool === "run_experiment")), endpoints);
  check("B5", "consent requested before contacting the peer origin, naming it (W4)", t2.consents.some((c) => c.kind === "network" && c.peerOrigin.includes(hostOf(PEER))), t2.consents.filter((c) => c.kind === "network"));
  check("B6", "peer network fetched from second origin by exact name and run locally (W4)", kindCount(t2.events, "remote_fetch") > 0 && kindCount(t2.events, "remote_call") > 0 && has(t2.events, /actgrid_peer_probe/) && has(t2.events, /probe_echo|probe_front/),
        { remote_fetch: kindCount(t2.events, "remote_fetch"), remote_call: kindCount(t2.events, "remote_call") });
  check("B7", "composition cycle (probe -> actgrid) is stopped (W7)", has(t2.events, /composition_skip|already in this request's call chain/), "trace note composition_skip");
  check("B8", "consent requested for third-party MCP origin 9001, discovery and call (WAW 3.1)", t2.consents.some((c) => c.kind === "mcp" && c.phase === "discover") && t2.consents.some((c) => c.kind === "mcp" && c.phase === "call"), [...new Set(t2.consents.map((c) => `${c.kind}/${c.phase || "-"}@${c.peerOrigin}`))]);
  check("B20", "outbound: no private context reaches the peer (ActGrid allow lists empty; R1.2)", t2.inst.peerRequests.length > 0 && t2.inst.peerRequests.every((r) => r.slyKeys.length === 0), t2.inst.peerRequests.map((r) => ({ url: r.url, slyKeys: r.slyKeys })));
  check("B22", "inbound: peer releases no private context upstream (peer to_upstream empty; R1.3)", t2.inst.peerMessages.length === 0, t2.inst.peerMessages);

  windowStart("B9");
  before = stubCalls().length;
  const t3 = await turn(A, "t9-decline", "decline", `What did experiment ${EXPERIMENT} find?`);
  check("B9", "declined consent: nothing sent to that origin; visible message (W7)", withLog(!t3.timedOut && t3.consents.length > 0 && /declined/i.test(JSON.stringify(t3.events)) && kindCount(t3.events, "remote_fetch") === 0, callsSince(before).length === 0),
        { consents: t3.consents.length, stubCalls: callsSince(before).length, remote_fetch: kindCount(t3.events, "remote_fetch"), toolStarts: t3.toolStarts });
  windowEnd("B9");

  await A.evaluate(PRELUDE("allow"));
  const r10 = await A.evaluate(RESOLVE(PEER + "/agents/no_such_network"));
  check("B10", "unknown network name fails closed (WAW 3.2 step 5)", /^error: No published network named 'no_such_network'/.test(r10), r10);
  const r11 = await A.evaluate(RESOLVE(PEER + "/bad/bad_net"));
  check("B11", "invalid network rejected before any model call (W7)", /^error: .*failed validation.*ghost_agent/.test(r11), r11);
  const r12 = await A.evaluate(RESOLVE(PEER + "/agents/actgrid_peer_probe",
    `const m = e.top.manifest; window.__savedPolicy = m.peer_policy; m.peer_policy = { ...m.peer_policy, deny_origins: [${JSON.stringify(PEER)}] };`));
  await A.evaluate(`(() => { window.__nsweb.engine.top.manifest.peer_policy = window.__savedPolicy; return true; })()`);
  check("B12", "origin denied by peer policy is refused (W7)", /^error: Policy: .*refusing to contact it/.test(r12), r12);
  const r12b = await A.evaluate(RESOLVE(PEER + "/agents/actgrid_peer_probe", "e.composition.remoteCalls = 12;"));
  check("B12b", "over-budget request is skipped with a reason (W7)", /^answer: Skipped .*third-party calls was reached/.test(r12b), r12b);

  // B21 positive control, same position in the sequence as the failing v2 run. In-memory only.
  await A.evaluate(`(() => { const f = window.__nsweb.engine.top.network.config.tools[0]; window.__savedAllow = JSON.stringify(f.allow); f.allow = { ...f.allow, to_downstream: { sly_data: ["backend_token"] } }; return true; })()`);
  const t21 = await turn(A, "t21-control", "allow", `What did experiment ${EXPERIMENT} find?`);
  await A.evaluate(`(() => { window.__nsweb.engine.top.network.config.tools[0].allow = JSON.parse(window.__savedAllow); return true; })()`);
  const leaked = t21.inst.peerRequests.filter((r) => r.sly && r.sly.backend_token === DEMO);
  check("B21", "positive control: with to_downstream ['backend_token'] the peer receives it (proves B20 detects leakage)", !t21.timedOut && leaked.length > 0,
        { timedOut: t21.timedOut, error: t21.error, toolStarts: t21.toolStarts, peerRequests: t21.inst.peerRequests.map((r) => ({ url: r.url, slyKeys: r.slyKeys })) });

  // ---- B21u: caller-side allow.from_downstream filter, exercised at run time (R1.3 step 3) ----
  // No coded tool is needed: the caller forwards its value DOWN under a new key with the object
  // (renaming) form of to_downstream; the peer, configured in memory to release that key upstream,
  // returns it; the caller's own from_downstream rule then decides whether it is merged into the
  // caller's live sly_data. The caller never held b21u_key, so its presence afterwards can only
  // have come back through the filter under test. Peer change is in-memory and test-only.
  const B21U_KEY = "b21u_key";
  const B21U_TURN = (text) => TURN(text).replace(`{ slyData: { backend_token: ${JSON.stringify(DEMO)} } }`, "{ slyData: window.__b21uSly }")
    .replace("return { text:", "return { b21uAfter: { ...window.__b21uSly }, text:");
  async function b21uArm(name, fromDownstream) {
    await A.evaluate(`(() => {
      const e = window.__nsweb.engine, f = e.top.network.config.tools[0];
      window.__savedAllow = JSON.stringify(f.allow);
      f.allow = { ...f.allow, to_downstream: { sly_data: { backend_token: ${JSON.stringify(B21U_KEY)} } } };
      ${fromDownstream ? `f.allow.from_downstream = { sly_data: [${JSON.stringify(B21U_KEY)}] };` : "delete f.allow.from_downstream;"}
      window.__b21uSly = { backend_token: ${JSON.stringify(DEMO)} };
      window.__peerUpstream = [${JSON.stringify(B21U_KEY)}];
      // Pass-through spy (no behaviour change), active for this turn only: records every merge whose
      // source carries the key, with its call site, to find neuro-san's caller-side merge
      // (Object.assign(tool_caller.get_sly_data(), filtered), after the from_downstream filter).
      window.__b21uMerges = [];
      if (!window.__realAssign) window.__realAssign = Object.assign;
      Object.assign = function (target, ...sources) {
        if (sources.some((x) => x && typeof x === "object" && Object.prototype.hasOwnProperty.call(x, ${JSON.stringify(B21U_KEY)}))) {
          const site = (String(new Error().stack).split("\\n")[2] || "").trim();
          window.__b21uMerges.push({ site, targetHadKey: !!(target && Object.prototype.hasOwnProperty.call(target, ${JSON.stringify(B21U_KEY)})) });
        }
        return window.__realAssign.call(this, target, ...sources);
      };
      return true; })()`);
    const r = await turn(A, name, "allow", `What did experiment ${EXPERIMENT} find?`, B21U_TURN);
    const merges = await A.evaluate(`(() => { Object.assign = window.__realAssign; window.__nsweb.engine.top.network.config.tools[0].allow = JSON.parse(window.__savedAllow); window.__peerUpstream = null; window.__b21uSly = null; return window.__b21uMerges; })()`);
    const inbound = r.inst.peerMessages.filter((m) => m.slyKeys.includes(B21U_KEY));
    const sentDown = r.inst.peerRequests.filter((q) => q.slyKeys.includes(B21U_KEY));
    return { timedOut: r.timedOut, error: r.error, sentDown: sentDown.length, peerReturned: inbound.length,
             callerKeysAfter: Object.keys(r.b21uAfter || {}), requestObjectGotKey: (r.b21uAfter || {})[B21U_KEY] === DEMO,
             // requestObjectGotKey is informational only: DataDrivenChatSession.set_up copies the incoming
             // sly_data, so the page's object is not the caller's live sly_data (run 4, 5 December 2026).
             // The caller-side merge is LangChainRunContext.parse_tool_output: Object.assign(tool_caller
             // .get_sly_data(), <the external activation's from_downstream-filtered sly_data>).
             callerMerges: merges.filter((m) => /LangChainRunContext\.parse_tool_output \(.*neuro-san\.mjs:/.test(m.site) && !m.targetHadKey).length, allMerges: merges };
  }
  const armNeg = await b21uArm("t21u-deny", false);
  const armPos = await b21uArm("t21u-allow", true);
  check("B21u", "caller-side allow.from_downstream filter exercised at run time: peer returns the key in both arms; merged only when the caller allows it (R1.3 step 3)",
        !armNeg.timedOut && !armPos.timedOut && armNeg.sentDown > 0 && armPos.sentDown > 0 && armNeg.peerReturned > 0 && armPos.peerReturned > 0 && armNeg.callerMerges === 0 && armPos.callerMerges === 1,
        { withoutFromDownstream: armNeg, withFromDownstream: armPos });

  // ---- D7: consent fails closed (patch) ----
  for (const [id, label, hook] of [
    ["B24", "no consent hook attached: no third-party contact; declined with a visible reason (D7)", "null"],
    ["B25", "consent hook returns nothing: treated as decline (D7)", "async () => undefined"],
  ]) {
    windowStart(id);
    before = stubCalls().length;
    const netBefore = net.size;
    await A.evaluate(PRELUDE_HOOK(hook));
    await turnStart(A, id);
    const t0 = Date.now();
    const r = await A.evaluate(TURN(`What did experiment ${EXPERIMENT} find?`), TURN_TIMEOUT + 20_000);
    await turnEnd(A, id);
    turns.push({ page: "actgrid@8080", name: id, ms: Date.now() - t0, timedOut: r.timedOut, error: r.error, toolStarts: r.toolStarts, peerRequests: r.inst.peerRequests.length, mcpSessionsClosedNotes: closedNotes(r.events) });
    const newReqs = [...net.values()].slice(netBefore).filter((q) => under(API)(q.url) || under(PEER)(q.url));
    const declinedNotes = r.events.filter((e) => e.kind === "consent" && /declined/.test(e.json));
    const reasonOk = id === "B24" ? declinedNotes.some((e) => /no consent interface is attached/.test(e.json)) : declinedNotes.length > 0;
    check(id, label, withLog(!r.timedOut && newReqs.length === 0 && kindCount(r.events, "remote_fetch") === 0 && reasonOk, callsSince(before).length === 0),
          { stubCalls: callsSince(before).length, requestsTo9001or8081: newReqs.length, remote_fetch: kindCount(r.events, "remote_fetch"), declinedNotes: declinedNotes.length });
    windowEnd(id);
  }
  await A.evaluate(PRELUDE("allow"));

  // B13: the real UI path; the expected answer may be anywhere in the chat.
  await send("Page.reload", {}, A.sessionId);
  await sleep(1000);
  await A.ready();
  await A.evaluate(INSTRUMENT);
  before = stubCalls().length;
  await A.evaluate(`(() => { const e = window.__nsweb.engine; window.__uiSly = []; const st = e.streamTurn.bind(e);
     e.streamTurn = (text, opts = {}) => { window.__uiSly.push(opts && opts.slyData !== undefined ? JSON.stringify(opts.slyData) : null); return st(text, opts); };
     return true; })()`);
  await A.evaluate(`(() => { const i = document.querySelector('#ns-input'); i.value = 'What is the status of experiment ${EXPERIMENT}?'; i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); return true; })()`);
  let clicks = 0, settled = false;
  await turnStart(A, "t13-ui");
  const uiDeadline = Date.now() + TURN_TIMEOUT;
  while (Date.now() < uiDeadline) {
    clicks += await A.evaluate(`(() => { const b = [...document.querySelectorAll('.ns-consent button[data-d="allow"]')]; b.forEach(x => x.click()); return b.length; })()`);
    const busy = await A.evaluate(`!!document.querySelector('.ns-consent .ns-consent-actions') || !!document.querySelector('.ns-status.busy')`);
    if (!busy && clicks > 0) { settled = true; break; }
    await sleep(300);
  }
  await turnEnd(A, "t13-ui");
  const bubbles = await A.evaluate(`[...document.querySelectorAll('.ns-msg.bot')].map(e => e.textContent)`);
  const uiSly = await A.evaluate(`window.__uiSly`);
  check("B28", "stock UI sends no private context (demo token removed; D6)", uiSly.length > 0 && uiSly.every((x) => x === null || x === "{}"), uiSly);
  const framed = bubbles.filter((t) => /at\s+\S+\s+\(https?:\/\/[^)]+:\d+:\d+\)/.test(t));
  check("B27", "no JavaScript stack frames in user-facing chat (error hygiene)", bubbles.length > 0 && framed.length === 0, framed.map((t) => t.slice(0, 160)));
  const answer = bubbles.find((t) => t.startsWith("(mock summary)"));
  check("B13", "UI path: typed request, consent approved via the page's own buttons, answer rendered in the chat", withLog(settled && clicks > 0 && !!answer, callsSince(before).length > 0),
        { settled, consentClicks: clicks, stubCalls: callsSince(before).length, answerStart: answer ? answer.slice(0, 80) : null });
  const traceA = await A.evaluate(`JSON.stringify(window.__nsweb.trace.export())`);

  // ====================== peer site, origin 8081, loads and invokes ActGrid ======================
  const B = await openPage(PEER + "/agents/", "peer@8081");
  await B.evaluate(INSTRUMENT);
  const loadB = await B.evaluate(`({ name: window.__nsweb.engine.top.network.name, frontMan: window.__nsweb.engine.top.network.findFrontMan() })`);
  check("B14", "peer-probe bundle loads and validates (second origin)", loadB.name === "actgrid_peer_probe" && loadB.frontMan === "probe_front", loadB);
  before = stubCalls().length;
  const t7 = await turn(B, "t7-peer", "allow", "Ask ActGrid what experiments it has published.");
  const c7 = callsSince(before);
  check("B15", "another site loads ActGrid by URL and runs its agents in its own tab (Deliverable 5, W4)", !t7.timedOut && t7.consents.some((c) => c.kind === "network" && c.peerOrigin.includes(hostOf(SITE))) && kindCount(t7.events, "remote_call") > 0 && has(t7.events, /cartographer_orchestrator/),
        { consents: [...new Set(t7.consents.map((c) => `${c.kind}@${c.peerOrigin}`))], remote_call: kindCount(t7.events, "remote_call") });
  check("B16", "ActGrid's agents call its role MCP endpoints from the peer's origin (CORS, G2)", withLog(true, c7.length > 0 && !c7.some((c) => c.endpoint === "full")), c7.map((c) => `${c.endpoint}:${c.tool}`));
  check("B20p", "peer -> ActGrid: probe forwards no private context to ActGrid (probe allow lists empty)", t7.inst.peerRequests.length > 0 && t7.inst.peerRequests.every((r) => r.slyKeys.length === 0), t7.inst.peerRequests.map((r) => r.slyKeys));
  check("B22p", "ActGrid releases no private context back to the calling site (to_upstream empty)", t7.inst.peerMessages.length === 0, t7.inst.peerMessages);
  const traceB = await B.evaluate(`JSON.stringify(window.__nsweb.trace.export())`);

  // ====================== evidence ======================
  const requests = [...net.values()];
  check("B19", "trace never contains the private-context value on either site (R1.6)", !traceA.includes(DEMO) && !traceB.includes(DEMO), { traceA: traceA.length, traceB: traceB.length });
  const offHost = requests.filter((r) => { try { new URL(r.url); } catch { return false; } return !allowedUrl(r.url); });
  check("B17", "no request left loopback (no external network, no live model)", offHost.length === 0, offHost.slice(0, 5).map((r) => r.url));
  const mcpReqs = requests.filter((r) => under(API)(r.url) && r.method === "POST");
  const credHeaders = mcpReqs.filter((r) => Object.keys(r.headers || {}).some((h) => /^(authorization|x-api-key|cookie)$/i.test(h)) || JSON.stringify(r.headers || {}).includes(DEMO) || (r.postData || "").includes(DEMO));
  check("B5h", "MCP requests carry no credential headers or private-context values (R1.4)", mcpReqs.length > 0 && credHeaders.length === 0, { mcpPosts: mcpReqs.length, withCredentials: credHeaders.length });
  // B18c, rule (a): expected MCP notification handling (unchanged from v3): the client cancels the
  // body of a 202 Accepted reply to notifications/initialized, after the response arrived.
  const rpcMethod = (r) => { try { return JSON.parse(r.postData || "{}").method; } catch { return null; } };
  const expectedNotifyCancel = (r) => r.canceled && r.method === "POST" && under(API)(r.url) && rpcMethod(r) === "notifications/initialized" && r.status === 202 && r.tResp != null && r.tEnd >= r.tResp;
  // B18c, rule (b), option 3: a GET SSE stream closed by the recorded turn-end cleanup of its session.
  const closes = marks.filter((m) => m.type === "mcp-close").map((m, i) => ({ ...m, idx: i, used: new Set() }));
  const turnBounds = (page, name) => {
    const s0 = marks.find((m) => m.page === page && m.type === "turn-start" && m.turn === name);
    const s1 = marks.find((m) => m.page === page && m.type === "turn-end" && m.turn === name);
    return s0 && s1 ? [s0.seq, s1.seq] : null;
  };
  const issuedSid = (r) => requests.find((q) => q.page === r.page && q.url === r.url && q.method === "POST" && rpcMethod(q) === "initialize" && q.respSid === r.sid && q.seqResp != null && q.seqResp < r.seqStart);
  const whyNotCleanup = (r) => {
    if (!(r.canceled && r.method === "GET" && under(API)(r.url))) return "not a cancelled MCP GET";
    if (r.status !== 200 || r.mime !== "text/event-stream" || r.seqResp == null || !(r.seqResp < r.seqEnd)) return `no prior 200 text/event-stream (status ${r.status}, ${r.mime})`;
    if (!r.sid) return "GET carries no mcp-session-id";
    if (!issuedSid(r)) return `session ${r.sid} was not issued by this endpoint's initialize response`;
    if (requests.some((q) => q !== r && q.sid === r.sid && q.seqStart > r.seqEnd)) return `session ${r.sid} used again after the cancellation`;
    const c = closes.find((c) => c.page === r.page && c.fromCleanup && c.turn && c.urls.includes(r.url) && !c.used.has(r.url)
      && c.seq > r.seqResp && c.seq < r.seqEnd && (() => { const b = turnBounds(c.page, c.turn); return b && c.seq > b[0] && c.seq < b[1] && r.seqStart > b[0]; })());
    if (!c) return "no recorded turn-end cleanup (closeMcpSessions in runTurn) of this endpoint, in the stream's turn, between response and cancellation";
    c.used.add(r.url); r.cleanupTurn = c.turn; r.cleanupClose = c.idx;
    return null;
  };
  const canceled = requests.filter((r) => r.canceled);
  const accepted = { notify: [], cleanup: [] }, rejected = [];
  for (const r of canceled.sort((a, b) => a.seqEnd - b.seqEnd)) {
    if (expectedNotifyCancel(r)) { accepted.notify.push(r); continue; }
    const why = whyNotCleanup(r);
    if (why == null) accepted.cleanup.push(r); else rejected.push({ req: `${r.page} ${r.method} ${r.url} ${rpcMethod(r) || ""} ${r.status ?? "-"}`, why });
  }
  // Each turn's cleanup must be the one the runtime itself recorded: the number of client closes seen
  // in a turn equals the count on that turn's mcp_sessions_closed trace note.
  const closesByTurn = {};
  for (const c of closes) closesByTurn[`${c.page}/${c.turn}`] = (closesByTurn[`${c.page}/${c.turn}`] || 0) + 1;
  const noteMismatch = turns.filter((t) => t.mcpSessionsClosedNotes !== undefined).filter((t) => {
    const seen = closesByTurn[`${t.page}/${t.name}`] || 0, noted = (t.mcpSessionsClosedNotes || []).reduce((a, b) => a + (b || 0), 0);
    return seen !== noted;
  }).map((t) => ({ turn: `${t.page}/${t.name}`, closesObserved: closesByTurn[`${t.page}/${t.name}`] || 0, traceNote: t.mcpSessionsClosedNotes }));
  const strayCloses = closes.filter((c) => !c.fromCleanup || !c.turn);
  check("B18c", "every cancelled request is either a 202 notifications/initialized cancelled after its response, or a session-tied SSE stream closed by its recorded turn-end cleanup (option 3)",
        canceled.length > 0 && rejected.length === 0 && noteMismatch.length === 0 && strayCloses.length === 0,
        { canceled: canceled.length, acceptedNotificationCancels: accepted.notify.length, acceptedCleanupCancels: accepted.cleanup.length,
          cleanupByTurn: accepted.cleanup.reduce((m, r) => ({ ...m, [r.cleanupTurn]: (m[r.cleanupTurn] || 0) + 1 }), {}),
          rejected, noteMismatch, strayCloses: strayCloses.length });
  const acceptedIds = new Set([...accepted.notify, ...accepted.cleanup].map((r) => r.requestId));
  const errors = consoleLog.filter((c) => /error|exception|failed/i.test(c.level) && !(c.level === "network-failed" && acceptedIds.has(c.requestId)));
  check("B18", "browser console: no errors, exceptions or failed requests other than B18c-accepted cancellations", errors.length === 0, errors.slice(0, 10));
  const stalled = requests.filter((r) => under(API)(r.url) && r.method === "POST" && r.tEnd == null);
  check("B23", "no MCP request left unanswered (connection-pool exhaustion check)", stalled.length === 0, stalled.map((r) => `${r.page} ${rpcMethod(r)} ${r.url}`));
  const openStreams = requests.filter((r) => under(API)(r.url) && r.method === "GET" && r.tEnd == null);
  const gets = requests.filter((r) => under(API)(r.url) && r.method === "GET");
  check("B26", "no MCP SSE stream left open after the turns (D8 session cleanup)", gets.length > 0 && openStreams.length === 0,
        { getStreams: gets.length, stillOpen: openStreams.map((r) => `${r.page} ${r.url}`) });
  await finish();
} catch (e) {
  check("X", "driver error", false, e.stack || String(e));
  await finish(1);
}
