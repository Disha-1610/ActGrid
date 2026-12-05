// Reads the temporary A4 call log (api/test_call_log.py) and prints {"instance", "entries"} as JSON.
// Usage (drive.mjs runs it synchronously): node call_log_client.mjs <api-origin> [<expected-instance>]
// The read-only log token is read from ACTGRID_TEST_LOG_TOKEN (environment, never argv) and never printed.
// It is a separate token from the researcher token and grants nothing else.
// Exits non-zero on ANY doubt, so the caller stops instead of reading a reset or partial log as "no calls":
//   2 usage, 3 HTTP status other than 200 (401, 404 expired/off, 409 overflow), 4 malformed response,
//   5 network error, 6 the API process changed since the first read (restart, redeploy, crash).
// Attribution happens in drive.mjs: it keeps only entries whose session hash matches a session ID its own
// browser received from the server (see the trust boundary in api/test_call_log.py).
const [, , api, expected] = process.argv;
const token = process.env.ACTGRID_TEST_LOG_TOKEN || "";
if (!api || token.length < 32) { console.error("call_log_client: API origin and ACTGRID_TEST_LOG_TOKEN (32+ characters) are required"); process.exit(2); }
try {
  const r = await fetch(new URL("/api/test/call-log", api), { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  if (r.status !== 200) { console.error(`call_log_client: HTTP ${r.status}`); process.exit(3); }
  const body = await r.json();
  if (typeof body.instance !== "string" || !/^[0-9a-f]{32}$/.test(body.instance) || !Array.isArray(body.entries)) {
    console.error("call_log_client: malformed response"); process.exit(4);
  }
  if (expected && body.instance !== expected) {
    console.error("call_log_client: API process instance changed during the run; the log was reset. Aborting."); process.exit(6);
  }
  process.stdout.write(JSON.stringify({ instance: body.instance, entries: body.entries }));
} catch (e) {
  console.error(`call_log_client: ${e.message}`);
  process.exit(5);
}
