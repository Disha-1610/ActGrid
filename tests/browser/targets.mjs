// Test targets for the browser suites (drive.mjs, drive_w2.mjs, drive_web.mjs).
//
// Default: the loopback rehearsal, byte-for-byte the values the suites used before this module.
// Public acceptance (docs/deployment.md §4, step A4): set the origins below. No assertion changes;
// only where the suites point and which hosts the browser may resolve.
//
//   ACTGRID_TEST_SITE        primary site origin           (default http://127.0.0.1:8080)
//   ACTGRID_TEST_PEER        peer site origin              (default http://127.0.0.1:8081)
//   ACTGRID_TEST_API         API / MCP / proxy origin      (default http://127.0.0.1:9001)
//   ACTGRID_TEST_PROXY_SITE  site whose network uses the default-model proxy
//                            (default http://127.0.0.1:8082 on loopback; the primary site when public)
//   ACTGRID_TEST_AGENTS_PATH path of the ActGrid bundle drive.mjs drives on the primary site
//                            (default /agents/; drive.mjs expects the keyless mock-router build)
//   ACTGRID_TEST_EXPERIMENT  experiment the agents are asked about
//                            (default ref-grid-1, seeded locally; public: a published experiment id)
//
// Isolation is kept in both modes: Chrome resolves ONLY the hosts of these origins (plus 127.0.0.1 for
// its own DevTools port); every other host maps to NOTFOUND. Public origins must use HTTPS (WAW §3.3).
const env = process.env;
const origin = (name, fallback) => {
  const raw = env[name] || fallback;
  const u = new URL(raw);
  if (u.origin !== raw.replace(/\/+$/, "")) throw new Error(`${name} must be a bare origin, got ${raw}`);
  return u.origin;
};
const isLoopback = (o) => new URL(o).hostname === "127.0.0.1";

export const SITE = origin("ACTGRID_TEST_SITE", "http://127.0.0.1:8080");
export const PEER = origin("ACTGRID_TEST_PEER", "http://127.0.0.1:8081");
export const API = origin("ACTGRID_TEST_API", "http://127.0.0.1:9001");
export const PUBLIC = ![SITE, PEER, API].every(isLoopback);
export const PROXY_SITE = origin("ACTGRID_TEST_PROXY_SITE", PUBLIC ? SITE : "http://127.0.0.1:8082");
export const AGENTS_PATH = env.ACTGRID_TEST_AGENTS_PATH || "/agents/";
if (!/^\/[A-Za-z0-9._\/-]*\/$/.test(AGENTS_PATH)) throw new Error(`ACTGRID_TEST_AGENTS_PATH must look like /agents/: ${AGENTS_PATH}`);
export const EXPERIMENT = env.ACTGRID_TEST_EXPERIMENT || "ref-grid-1";
if (!/^[A-Za-z0-9._-]+$/.test(EXPERIMENT)) throw new Error(`ACTGRID_TEST_EXPERIMENT is not an id: ${EXPERIMENT}`);

for (const o of [SITE, PEER, API, PROXY_SITE]) {
  if (!isLoopback(o) && new URL(o).protocol !== "https:") throw new Error(`public origin must use https: ${o}`);
}
if (PUBLIC && new Set([SITE, PEER, API].map((o) => new URL(o).origin)).size !== 3) {
  throw new Error("site, peer and API must be three distinct origins");
}

export const HOSTS = [...new Set(["127.0.0.1", ...[SITE, PEER, API, PROXY_SITE].map((o) => new URL(o).hostname)])];
export const RESOLVER_RULES = "--host-resolver-rules=MAP * ~NOTFOUND , " + HOSTS.map((h) => `EXCLUDE ${h}`).join(" , ");

// URL helpers. `under(o)` matches URLs on origin o; `hostOf(o)` is what peerOrigin strings contain.
export const under = (o) => (url) => typeof url === "string" && url.startsWith(o + "/");
export const hostOf = (o) => new URL(o).host;
export const allowedUrl = (url) => {
  try {
    const u = new URL(url);
    return ["data:", "blob:", "about:", "chrome:", "chrome-extension:", "devtools:"].includes(u.protocol) || HOSTS.includes(u.hostname);
  } catch { return false; }
};
export const describeTargets = () => ({ SITE, PEER, API, PROXY_SITE, AGENTS_PATH, EXPERIMENT, PUBLIC, HOSTS });
