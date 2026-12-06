"""Check a running ActGrid deployment over HTTP (implementation plan M5.4.4; WAW W1, W3, W4, W6).

  python scripts/validate_network.py --site URL --peer URL --api URL [--out FILE] [--origin URL]

The same checks run against the local rehearsal (http://127.0.0.1:...) and against the public
deployment (https://...). Standard library only; no model is called, nothing is written remotely.

Checks
  S1  site: / and /agents/ answer 200 with a Content-Security-Policy and nosniff; /favicon.ico is served
  S2  agents/agent-manifest.json, the resolved network JSON and links.json are valid JSON with
      Access-Control-Allow-Origin * for a foreign Origin
  S3  the network has three agents with front man cartographer_orchestrator, and no secret patterns
  S4  the peer site publishes actgrid_peer_probe the same way (second origin, W4)
  A1  API health answers; CORS * for a foreign Origin without credentials
  A2  a foreign Origin sending Authorization is refused (403)
  M1  each public role MCP endpoint named in the network accepts initialize and lists exactly its tools,
      from a foreign Origin, and none of them offers run_experiment
  P1  the default-model proxy reports its status (mode, model, caps); never a key
Exit code 0 only when every check passes.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_network import SECRET_PATTERNS  # noqa: E402

FOREIGN = "https://validator.example"
ROLE_TOOLS = {
    "status": {"get_experiment_status"},
    "propose": {"validate_experiment", "create_experiment"},
    "analysis": {"get_experiment_results", "inspect_execution_trace", "explore_boundary",
                 "compare_experiments", "generate_research_report"},
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
# A named client. Cloudflare's edge (including *.pages.dev, where it cannot be switched off) refuses
# urllib's default "Python-urllib/x.y" User-Agent with error 1010 (HTTP 403); see deployment.md §5.
USER_AGENT = "actgrid-validator/1.0 (+https://github.com/Disha-1610/ActGrid)"


class Http:
    def __init__(self, timeout: float = 20):
        self.timeout = timeout

    def request(self, url, method="GET", headers=None, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"User-Agent": USER_AGENT, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def mcp_json(body: bytes, ctype: str):
    if "text/event-stream" in ctype:
        for line in body.decode("utf-8", "replace").splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:])
        return None
    return json.loads(body)


def run(site: str, peer: str, api: str, origin: str = FOREIGN) -> list[dict]:
    http, out = Http(), []

    def check(cid, label, ok, detail=None):
        out.append({"id": cid, "label": label, "status": "PASS" if ok else "FAIL", "detail": detail})

    site, peer, api = site.rstrip("/"), peer.rstrip("/"), api.rstrip("/")
    # S1
    pages = {}
    for path in ("/", "/agents/"):
        st, h, _ = http.request(site + path)
        pages[path] = {"status": st, "csp": bool(h.get("content-security-policy")), "nosniff": h.get("x-content-type-options") == "nosniff"}
    st, h, ico = http.request(site + "/favicon.ico")
    ok = all(p["status"] == 200 and p["csp"] and p["nosniff"] for p in pages.values()) and st == 200 and len(ico) > 0
    check("S1", "site pages carry CSP and nosniff; favicon served", ok, {"pages": pages, "favicon": st})

    def published(base, name, cid, label, front, agents):
        docs, cors = {}, {}
        for f in ("agent-manifest.json", f"{name}.network.json", "links.json"):
            st, h, body = http.request(f"{base}/agents/{f}", headers={"Origin": origin})
            cors[f] = h.get("access-control-allow-origin")
            try:
                docs[f] = json.loads(body) if st == 200 else None
            except ValueError:
                docs[f] = None
        ok = all(d is not None for d in docs.values()) and all(v == "*" for v in cors.values())
        check(cid, label, ok, {"cors": cors, "parsed": {k: v is not None for k, v in docs.items()}})
        net = docs.get(f"{name}.network.json") or {}
        return net, docs

    net, docs = published(site, "actgrid", "S2", "public network files: JSON with CORS * for a foreign origin", None, None)
    tools = net.get("tools") or net.get("agents") or []
    names = [t.get("name") for t in tools if isinstance(t, dict)]
    text = json.dumps(docs)
    secrets = [p.pattern for p in SECRET_PATTERNS if p.search(text)]
    front = names[0] if names else None
    check("S3", "network: three agents, front man cartographer_orchestrator, no secrets",
          len(names) == 3 and front == "cartographer_orchestrator" and not secrets,
          {"agents": names, "secret_patterns": secrets})
    peer_net, _ = published(peer, "actgrid_peer_probe", "S4", "peer origin publishes actgrid_peer_probe (W4)", None, None)

    # A1, A2
    st, h, body = http.request(api + "/api/health", headers={"Origin": origin})
    check("A1", "API health; CORS * without credentials for a foreign origin",
          st == 200 and h.get("access-control-allow-origin") == "*" and "access-control-allow-credentials" not in h,
          {"status": st, "acao": h.get("access-control-allow-origin")})
    st, _, _ = http.request(api + "/api/experiments", headers={"Origin": origin, "Authorization": "Bearer x"})
    check("A2", "a foreign origin sending Authorization is refused", st == 403, {"status": st})

    # M1: MCP endpoints named in the network
    urls = sorted(set(re.findall(r"https?://[^\"' ]+/(?:status|propose|analysis)/mcp", json.dumps(net))))
    found = {}
    for url in urls:
        role = url.rsplit("/", 2)[-2]
        hdr = {**MCP_HEADERS, "Origin": origin}
        st, h, body = http.request(url, "POST", hdr, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "actgrid-validator", "version": "1"}}})
        sid = h.get("mcp-session-id")
        if sid:
            hdr["mcp-session-id"] = sid
        http.request(url, "POST", hdr, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        st2, h2, body2 = http.request(url, "POST", hdr, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        try:
            listed = {t["name"] for t in (mcp_json(body2, h2.get("content-type", "")) or {})["result"]["tools"]}
        except (KeyError, TypeError, ValueError):
            listed = set()
        if sid:
            http.request(url, "DELETE", hdr)
        found[role] = {"init": st, "cors": h.get("access-control-allow-origin"), "tools": sorted(listed)}
    ok = (set(found) == set(ROLE_TOOLS) and all(found[r]["init"] == 200 and found[r]["cors"] == "*"
                                                and set(found[r]["tools"]) == ROLE_TOOLS[r] for r in found)
          and not any("run_experiment" in f["tools"] for f in found.values()))
    check("M1", "role MCP endpoints initialise from a foreign origin and list exactly their tools", ok, found)

    # P1
    st, _, body = http.request(api + "/api/proxy/status", headers={"Origin": origin})
    status = json.loads(body) if st == 200 else {}
    check("P1", "default-model proxy reports its status and limits, never a key",
          st == 200 and "mode" in status and not any("key" in k.lower() and status[k] for k in status),
          status)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", required=True)
    ap.add_argument("--peer", required=True)
    ap.add_argument("--api", required=True)
    ap.add_argument("--origin", default=FOREIGN, help="foreign Origin used for the CORS checks")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    results = run(a.site, a.peer, a.api, a.origin)
    for r in results:
        print(f"{r['status']:<5} {r['id']:<3} {r['label']}  -> {json.dumps(r['detail'])[:240]}")
    fails = sum(r["status"] != "PASS" for r in results)
    print(f"\nPASS {len(results) - fails}  FAIL {fails}")
    if a.out:
        a.out.write_text(json.dumps({"site": a.site, "peer": a.peer, "api": a.api, "results": results}, indent=2), encoding="utf-8")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
