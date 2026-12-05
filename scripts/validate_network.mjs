// Validates a resolved ActGrid agent-network JSON against the rules in
// docs/architecture/m4a-plan-2026-12-04.md §1.3 (F1-F14) and constraint K2, as corrected by
// docs/architecture/m4a-runtime-findings-2026-12-04.md (R0-R2: the shipped static bundle runs
// ts-package/engine.js and neuro-san's own SlyDataRedactor; kernel.js/runner.js do not ship).
//
// Offline: no network access and no model calls.
//
// Usage:
//   node scripts/validate_network.mjs <network.json> [--front-man NAME] [--agents N] [--self-test] [--json]
// Environment:
//   NSDEPLOY_ROOT  path to the pinned nsDeploy clone (default: ../nsdeploy beside this repository)
//
// Validators, and where each comes from:
//   runtime  - the six validators nsDeploy's BUILT BROWSER BUNDLE runs
//              (nsdeploy/runtime/ts-package/generated/browser/neuro-san-network.mjs),
//              i.e. exactly what a visitor's browser enforces.
//   keywords - KeywordNetworkValidator constructed correctly (defect D2: the runtime
//              passes the network name as its keyword list, which disables the check).
//   params   - JSON Schema 2020-12 strict compile (stands in for neuro-san's Pydantic
//              phase, which needs a bundle-only shim) + neuro-san's Semantic phase.
//   cycles   - neuro-san CyclesNetworkValidator.
//   profile  - ActGrid rules F1, F2, F11, F13 and K2 (private context: forward nothing, accept nothing back).
//
// Exit code: 0 when every check passes, 1 otherwise, 2 on a usage or set-up error.

import { readFileSync, existsSync } from "node:fs";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const flag = (name) => args.includes(name);
const option = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 && i + 1 < args.length ? args[i + 1] : fallback;
};
const VALUE_OPTIONS = ["--front-man", "--agents"];
const networkPath = args.find((a, i) => !a.startsWith("--") && !VALUE_OPTIONS.includes(args[i - 1]));
if (!networkPath) {
  console.error("usage: node scripts/validate_network.mjs <network.json> [--front-man NAME] [--agents N] [--self-test] [--json]");
  process.exit(2);
}

const nsRoot = path.resolve(process.env.NSDEPLOY_ROOT || path.join(here, "..", "..", "nsdeploy"));
const browserDir = path.join(nsRoot, "nsdeploy/runtime/ts-package/generated/browser");
const buildDir = path.join(nsRoot, "runtime-build");
const pkgDir = path.join(buildDir, "node_modules/@cognizant-ai-lab/neuro-san/dist/generated/neuro_san/internals/validation/network");
for (const p of [browserDir, pkgDir]) {
  if (!existsSync(p)) {
    console.error(`nsDeploy not found or not built: ${p}\nSet NSDEPLOY_ROOT to the pinned nsDeploy clone.`);
    process.exit(2);
  }
}
const load = (p) => import(pathToFileURL(p).href);

// The built bundle exports one frozen namespace object, as the runtime's generated-bridge.js consumes it.
const browser = (await load(path.join(browserDir, "neuro-san-network.mjs"))).neuroSanNetwork;
const { KeywordNetworkValidator } = await load(path.join(pkgDir, "keyword_network_validator.js"));
const { SemanticParametersNetworkValidator } = await load(path.join(pkgDir, "semantic_parameters_network_validator.js"));
const { CyclesNetworkValidator } = await load(path.join(pkgDir, "cycles_network_validator.js"));
const Ajv = (await load(path.join(buildDir, "node_modules/ajv/dist/2020.js"))).default;

const copy = (o) => JSON.parse(JSON.stringify(o));

// Relative module paths reachable from <runtimeDir>/index.js, static and literal dynamic imports.
function importGraph(runtimeDir) {
  const seen = new Set();
  if (!existsSync(path.join(runtimeDir, "index.js"))) return seen;
  const queue = ["index.js"];
  const pattern = /(?:import|export)[^"']*?from\s*["'](\.[^"']+)["']|import\(\s*["'](\.[^"']+)["']\s*\)/g;
  while (queue.length) {
    const rel = path.posix.normalize(queue.shift());
    const file = path.join(runtimeDir, rel);
    if (seen.has(rel) || !existsSync(file)) continue;
    seen.add(rel);
    for (const m of readFileSync(file, "utf8").matchAll(pattern)) queue.push(path.posix.join(path.posix.dirname(rel), m[1] || m[2]));
  }
  return seen;
}

function schemaErrors(raw) {
  const ajv = new Ajv({ strict: true, allErrors: true });
  const errors = [];
  for (const agent of raw.tools || []) {
    const fn = agent && typeof agent === "object" ? agent.function : null;
    if (!fn || typeof fn !== "object" || !("parameters" in fn)) continue;
    if (fn.parameters === null) {
      errors.push(`${agent.name}: 'parameters' is null - use {} or remove the key`);
      continue;
    }
    try {
      ajv.compile(fn.parameters);
    } catch (e) {
      errors.push(`${agent.name}: ${e.message}`);
    }
  }
  return errors;
}

function profileErrors(raw, expectFrontMan, expectAgents) {
  const errors = [];
  // F1: top level object with a tools list and metadata.description.
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return ["F1: network must be a JSON object"];
  if (!Array.isArray(raw.tools) || raw.tools.length === 0) errors.push("F1: 'tools' must be a non-empty list");
  const description = raw.metadata?.description;
  if (typeof description !== "string" || !description.trim()) errors.push("F1: metadata.description must be a non-empty string");
  const agents = Array.isArray(raw.tools) ? raw.tools : [];
  // WAW §2.1: every LLM agent has instructions and a function description.
  for (const agent of agents) {
    if (typeof agent?.instructions !== "string" || !agent.instructions.trim()) errors.push(`WAW 2.1: ${agent?.name} has no instructions`);
    if (typeof agent?.function?.description !== "string" || !agent.function.description.trim()) errors.push(`WAW 2.1: ${agent?.name} has no function.description`);
  }
  // F2/F3: first agent is the graph front man.
  const filtered = browser.filterNetworkConfig(copy(raw));
  const frontMan = browser.findFrontMan(filtered);
  if (agents[0]?.name !== frontMan) errors.push(`F2: first agent '${agents[0]?.name}' is not the front man '${frontMan}'`);
  if (expectFrontMan && frontMan !== expectFrontMan) errors.push(`front man is '${frontMan}', expected '${expectFrontMan}'`);
  if (expectAgents != null && agents.length !== expectAgents) errors.push(`expected ${expectAgents} agents, found ${agents.length}`);
  // F11 and K2 (findings R1.2-R1.4). neuro-san's SlyDataRedactor applies the CALLING agent's rules:
  //   allow.sly_data / allow.to_downstream.sly_data  -> what that agent forwards to a peer
  //   allow.to_upstream.sly_data                     -> what this network returns when it is a peer
  //   allow.from_downstream(.sly_data)               -> what returned data is merged into this agent's
  //                                                     live sly_data (later read as MCP http_headers)
  // ActGrid carries no private context, so every rule must be absent or an empty list, on every agent.
  const KNOWN = ["sly_data", "to_downstream", "to_upstream", "from_downstream", "to_tracing"];
  for (const agent of agents) {
    const allow = agent?.allow;
    if (allow === undefined) continue;
    if (!allow || typeof allow !== "object" || Array.isArray(allow)) {
      errors.push(`F11: ${agent.name} 'allow' must be an object`);
      continue;
    }
    for (const key of Object.keys(allow)) {
      if (!KNOWN.includes(key)) errors.push(`F11: ${agent.name} allow.${key} is not recognised`);
    }
    if ("from_downstream" in allow) {
      errors.push(`K2: ${agent.name} declares allow.from_downstream; returned private data would be merged into its sly_data (findings R1.4)`);
    }
    const rules = { "allow.sly_data": allow.sly_data };
    for (const direction of ["to_downstream", "to_upstream", "to_tracing"]) {
      const block = allow[direction];
      if (block === undefined) continue;
      if (!block || typeof block !== "object" || Array.isArray(block)) {
        errors.push(`F11: ${agent.name} allow.${direction} must be an object`);
        continue;
      }
      rules[`allow.${direction}.sly_data`] = block.sly_data;
    }
    for (const [where, value] of Object.entries(rules)) {
      if (value === undefined) continue;
      if (!Array.isArray(value)) {
        errors.push(`F11: ${agent.name} ${where} must be a list of field names (ActGrid rule; boolean or object forms are not used)`);
      } else if (value.length) {
        errors.push(`K2: ${agent.name} ${where} names ${JSON.stringify(value)}; ActGrid forwards and returns no private context`);
      }
    }
  }
  for (const agent of agents) {
    if (agent?.function?.sly_data_output_schema) errors.push(`K2: ${agent.name} declares sly_data_output_schema; the network must not depend on private data returned`);
  }
  // F13: data-only, fully resolved.
  for (const agent of agents) {
    if (agent && ("class" in agent || "toolbox" in agent)) errors.push(`F13: ${agent.name} is a coded or toolbox tool; ActGrid publishes data-only agents`);
  }
  const text = JSON.stringify(raw);
  if (/\$\{/.test(text)) errors.push("F13: unresolved ${...} substitution");
  if (/file:\/\//.test(text)) errors.push("F13: file:// reference");
  if (/sk-[A-Za-z0-9_-]{16,}|x-api-key|Bearer\s+[A-Za-z0-9._-]{8,}/i.test(text)) errors.push("secret-like string in network");
  return errors;
}

export function validate(raw, { name = "network", frontMan = null, agents = null } = {}) {
  const filtered = browser.filterNetworkConfig(copy(raw));
  const result = {
    runtime: browser.validateNetwork(copy(filtered), name),
    keywords: new KeywordNetworkValidator(null, name).validate(copy(filtered)),
    params: [...schemaErrors(raw), ...new SemanticParametersNetworkValidator(name).validate(copy(filtered))],
    cycles: new CyclesNetworkValidator().validate(copy(filtered)),
    profile: [],
  };
  try {
    result.profile = profileErrors(raw, frontMan, agents);
  } catch (e) {
    result.profile = [`profile check failed: ${e.message}`];
  }
  result.frontMan = browser.findFrontMan(filtered);
  result.ok = ["runtime", "keywords", "params", "cycles", "profile"].every((k) => result[k].length === 0);
  return result;
}

// Negative fixtures (N1-N20) and checks against the SHIPPED bundle (R0 import graph, D2, D6-D8).
function selfTest(base, name) {
  const cases = [];
  const neg = (id, label, mutate) => {
    const n = copy(base);
    mutate(n);
    const v = validate(n, { name });
    cases.push({ id, label, ok: !v.ok, detail: [...v.runtime, ...v.keywords, ...v.params, ...v.cycles, ...v.profile][0] || "accepted" });
  };
  const second = () => base.tools.findIndex((t, i) => i > 0 && t.function?.parameters);
  neg("N1", "reference to a missing agent", (n) => n.tools[0].tools.push("ghost_agent"));
  neg("N2", "two front men", (n) => n.tools.push({ name: "rogue", function: { description: "x" }, instructions: "x", tools: [n.tools[1].name] }));
  neg("N3", "unreachable agent", (n) => n.tools.push({ name: "island", function: { description: "x" }, instructions: "x" }));
  neg("N4", "invalid agent name", (n) => { const old = n.tools[1].name; n.tools[1].name = "bad name"; n.tools[0].tools = n.tools[0].tools.map((t) => (t === old ? "bad name" : t)); });
  neg("N5", "empty function.description", (n) => { n.tools[1].function.description = " "; });
  neg("N6", "empty instructions", (n) => { n.tools[1].instructions = ""; });
  neg("N7", "tools is not a list", (n) => { n.tools[1].tools = "x"; });
  neg("N8", "unrecognised local path tool", (n) => { n.tools[1].tools = [...(n.tools[1].tools || []), "/etc/passwd"]; });
  if (second() > 0) {
    neg("N9", "required names an undefined property", (n) => n.tools[second()].function.parameters.required.push("nope"));
    neg("N10", "nested parameters key", (n) => { n.tools[second()].function.parameters.parameters = { type: "object", properties: {} }; });
    neg("N11", "parameters is null", (n) => { n.tools[second()].function.parameters = null; });
  }
  neg("N12", "internal agent cycle", (n) => { n.tools[1].tools = [...(n.tools[1].tools || []), n.tools[0].name]; });
  neg("N13", "object-form allow rule (F11)", (n) => { n.tools[0].allow = { to_downstream: { sly_data: { x: true } } }; });
  neg("N14", "upstream allow naming a field (K2)", (n) => { n.tools[0].allow = { to_upstream: { sly_data: ["x"] } }; });
  neg("N16", "from_downstream declared, even empty (K2, R1.4)", (n) => { n.tools[0].allow = { from_downstream: { sly_data: [] } }; });
  neg("N17", "non-front agent forwards a field (R1.2: calling agent's rule applies)", (n) => { n.tools[1].allow = { to_downstream: { sly_data: ["backend_token"] } }; });
  neg("N18", "allow.sly_data = true (forward everything)", (n) => { n.tools[1].allow = { sly_data: true }; });
  neg("N19", "allow.sly_data names a field", (n) => { n.tools[0].allow = { ...n.tools[0].allow, sly_data: ["http_headers"] }; });
  neg("N20", "boolean to_downstream", (n) => { n.tools[0].allow = { to_downstream: { sly_data: true } }; });
  neg("N15", "unresolved substitution", (n) => { n.tools[0].instructions += " ${ACTGRID_MCP_URL}"; });

  // Defect reproductions against the built browser runtime. ok=true means "defect reproduced".
  const d2 = copy(base);
  d2.tools[1].function.description = " ";
  d2.tools[1].instructions = "";
  const d2errors = browser.validateNetwork(browser.filterNetworkConfig(d2), name);
  cases.push({ id: "D2", label: "browser runtime accepts empty description and instructions", ok: d2errors.length === 0, detail: d2errors.length ? d2errors[0] : "accepted by generated/browser/neuro-san-network.mjs", defect: true });
  // R0: the shipped bundle's import graph (from runtime/index.js) must not reach the legacy
  // engine whose sly_data code (kernel.js filterSlyData, runner.js) the findings set aside.
  const bundleRuntime = path.join(path.dirname(path.resolve(networkPath)), "runtime");
  const graph = importGraph(bundleRuntime);
  const legacy = ["engine.js", "runner.js", "mcp.js", "llm.js"].filter((f) => graph.has(f));
  cases.push({ id: "R0", label: "shipped runtime loads ts-package/engine.js and not the legacy engine/runner", ok: graph.has("ts-package/engine.js") && legacy.length === 0,
               detail: graph.size ? `reachable=${graph.size}; legacy reached: ${legacy.join(",") || "none"}` : `no runtime at ${bundleRuntime}` });
  // D6 (fixed by patches/nsdeploy): the stock UI must not inject a demo credential into sly_data.
  const read = (rel) => (existsSync(path.join(bundleRuntime, rel)) ? readFileSync(path.join(bundleRuntime, rel), "utf8") : null);
  const ui = read("ui.js");
  const d6 = ui !== null && !ui.includes("demo-customer-token-123") && !/slyData:\s*\{\s*backend_token/.test(ui);
  cases.push({ id: "D6", label: "shipped ui.js injects no demo credential into sly_data (patch; finding R1.1)", ok: d6,
               detail: ui === null ? `no ui.js at ${bundleRuntime}` : d6 ? "absent from runtime/ui.js" : "demo token still present: runtime not patched" });
  // D7 and D8 (patches/nsdeploy): the shipped engine fails closed without a consent hook and
  // closes MCP sessions at turn end. Static presence only; the browser suite tests behaviour.
  const engine = read("ts-package/engine.js") || "";
  const session = read("ts-package/generated/browser/neuro-san-session.mjs") || "";
  const d7 = engine.includes("ACTGRID PATCH (D7)") && !/onConsent !== "function"\)\s*return "allow"/.test(engine) && !/decision \|\| "allow"/.test(engine);
  cases.push({ id: "D7", label: "shipped engine declines consent when no hook is attached (patch; finding R5)", ok: d7, detail: d7 ? "fail-closed code present" : "fail-open consent still present" });
  const d8 = engine.includes("closeMcpSessions") && /async function closeMcpSessions/.test(session) && /MultiServerMCPClient\.prototype\.getTools = /.test(session);
  cases.push({ id: "D8", label: "shipped runtime closes MCP sessions at turn end (patch; finding R4)", ok: d8, detail: d8 ? "session cleanup present" : "session cleanup missing" });
  return cases;
}

const raw = JSON.parse(readFileSync(networkPath, "utf8"));
const name = path.basename(networkPath).replace(/\.network\.json$|\.json$/, "");
const expectAgents = option("--agents", null);
const report = validate(raw, { name, frontMan: option("--front-man", null), agents: expectAgents == null ? null : Number(expectAgents) });
const cases = flag("--self-test") ? selfTest(raw, name) : [];
const allOk = report.ok && cases.every((c) => c.ok);

if (flag("--json")) {
  console.log(JSON.stringify({ network: networkPath, nsdeploy: nsRoot, ...report, selfTest: cases, allOk }, null, 2));
} else {
  console.log(`network   ${networkPath}\nfront man ${report.frontMan}`);
  for (const k of ["runtime", "keywords", "params", "cycles", "profile"]) {
    console.log(`${report[k].length ? "FAIL" : "PASS"}  ${k}${report[k].length ? "\n      " + report[k].join("\n      ") : ""}`);
  }
  for (const c of cases) console.log(`${c.ok ? "PASS" : "FAIL"}  ${c.id.padEnd(4)} ${c.defect ? "[defect reproduced] " : ""}${c.label}  -> ${c.detail}`);
  console.log(allOk ? "\nALL PASS" : "\nFAILED");
}
process.exit(allOk ? 0 : 1);
