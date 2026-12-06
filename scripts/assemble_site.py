"""Assemble the two static webroots for Cloudflare Pages (M5; findings R3) and check them.

  primary   web/dist (the React site) at /, the actgrid bundle at /agents/ (--production-bundle);
            optionally the SAME agent graph built with the keyless mock router at /agents-rehearsal/
            (--rehearsal-bundle), used only by the public A4 browser suite (docs/deployment.md §4, issue 1)
  peer      the actgrid_peer_probe bundle at /agents/, a small landing page at /, and the deliberately
            invalid network fixture at /bad/ (B11, W7; issue 2)

For each webroot:
  - _headers is written at the WEBROOT (Pages reads it only there): the bundle's own rules (CORS * on
    the public network files) merged with the site's security headers and a CSP;
  - favicon.ico is placed at the webroot;
  - checks: _headers and favicon at the root; CORS * on manifest, network JSON and links.json; a CSP on
    every HTML route; no external <script src>; no secret patterns; every inline script is hash-allowed.

Usage:
  python scripts/assemble_site.py --api-origin URL [--peer-origin URL] [--out DIR] [--extra-connect URL ...]
The bundles and web/dist must already be built (scripts/build_network.py; npm run build in web/).
Writes <out>/primary, <out>/peer and <out>/assembly-report.json. Exit code 1 if any check fails.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_network import SECRET_PATTERNS, check_url  # noqa: E402

DIST = ROOT / "network" / "dist"
WEB = ROOT / "web"
INLINE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S)
EXTERNAL_SCRIPT = re.compile(r"<script[^>]*\bsrc=[\"'](https?:)?//", re.I)
PUBLIC_JSON = ("agent-manifest.json", "links.json")
BAD_FIXTURE = ROOT / "tests" / "browser" / "fixtures" / "bad"
NOINDEX = "X-Robots-Tag: noindex, nofollow"

SECURITY = ["X-Content-Type-Options: nosniff", "Referrer-Policy: strict-origin-when-cross-origin",
            "Permissions-Policy: camera=(), microphone=(), geolocation=()"]


def origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def inline_hashes(html_files: list[Path]) -> list[str]:
    out = []
    for f in html_files:
        for body in INLINE.findall(f.read_text(encoding="utf-8")):
            out.append("'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'")
    return sorted(set(out))


def csp(script_hashes: list[str], connect: list[str], frame_ancestors: str, frame_src: str = "'none'",
        byok: bool = False) -> str:
    # BYOK lets the visitor choose any https provider, so the agents page allows https: for fetches.
    conn = " ".join(dict.fromkeys(["'self'", *connect, *(["https:"] if byok else [])]))
    return "; ".join([
        "default-src 'self'", f"script-src 'self' {' '.join(script_hashes)}".strip(), "worker-src 'self' blob:",
        "style-src 'self' 'unsafe-inline'", "img-src 'self' data:", "font-src 'self'", f"connect-src {conn}",
        f"frame-src {frame_src}", f"frame-ancestors {frame_ancestors}", "object-src 'none'", "base-uri 'self'",
        "form-action 'self'"])


def headers_file(bundle_headers: str, rules: dict[str, list[str]]) -> str:
    blocks = [bundle_headers.rstrip()]
    for path, lines in rules.items():
        blocks.append(path + "\n" + "\n".join("  " + line for line in lines))
    return "\n".join(blocks) + "\n"


def parse_headers(text: str) -> list[tuple[str, list[str]]]:
    rules, cur = [], None
    for raw in text.splitlines():
        if not raw.strip():
            continue
        if not raw[0].isspace():
            cur = (raw.strip(), [])
            rules.append(cur)
        elif cur:
            cur[1].append(raw.strip())
    return rules


def headers_for(rules, url_path: str) -> list[str]:
    out = []
    for pattern, lines in rules:
        rx = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
        if re.match(rx, url_path):
            out += lines
    return out


def check(root: Path, bundle_name: str, prefixes: tuple[str, ...] = ("agents",)) -> list[str]:
    errors = []
    for f in ("_headers", "favicon.ico"):
        if not (root / f).is_file():
            errors.append(f"{f} is not at the webroot")
    rules = parse_headers((root / "_headers").read_text(encoding="utf-8")) if (root / "_headers").exists() else []
    for prefix in prefixes:
        if (root / prefix / "_headers").exists():
            errors.append(f"{prefix}/_headers left in the bundle folder: Pages ignores it there")
        for f in (*PUBLIC_JSON, f"{bundle_name}.network.json"):
            if "Access-Control-Allow-Origin: *" not in headers_for(rules, f"/{prefix}/{f}"):
                errors.append(f"/{prefix}/{f} lacks Access-Control-Allow-Origin: *")
    for html in root.rglob("*.html"):
        rel = "/" + html.relative_to(root).as_posix()
        route = rel[: -len("index.html")] if rel.endswith("index.html") else rel
        hs = headers_for(rules, route)
        if not any(h.startswith("Content-Security-Policy:") for h in hs):
            errors.append(f"{route} has no Content-Security-Policy")
        text = html.read_text(encoding="utf-8")
        if EXTERNAL_SCRIPT.search(text):
            errors.append(f"{rel} loads a third-party script")
        policy = " ".join(h for h in hs if h.startswith("Content-Security-Policy:"))
        for h in inline_hashes([html]):
            if h not in policy:
                errors.append(f"{rel}: inline script {h} is not allowed by its CSP")
    for f in root.rglob("*"):
        if f.is_file() and f.suffix in (".js", ".mjs", ".json", ".html", ".css", ".txt", ".md"):
            text = f.read_text(encoding="utf-8", errors="ignore")
            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    errors.append(f"{f.relative_to(root)}: matches secret pattern {pat.pattern}")
    return errors


def manifest_of(bundle: Path) -> dict:
    return json.loads((bundle / "agent-manifest.json").read_text(encoding="utf-8"))


def is_mock(bundle: Path) -> bool:
    return (manifest_of(bundle).get("llm_router") or {}).get("base_url") == "browser://mock"


MODEL_KEYS = ("llm_config",)   # model-specific configuration: the only part allowed to differ


def graph_of(bundle: Path):
    """The complete resolved network definition with model-specific configuration removed, at every level."""
    def strip(node):
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k not in MODEL_KEYS}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node
    return strip(json.loads((bundle / "actgrid.network.json").read_text(encoding="utf-8")))


def graph_diff(a, b, path: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in graph_diff(a.get(k), b.get(k), f"{path}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in graph_diff(x, y, f"{path}[{i}]")]
    return [] if a == b else [path or "/"]


def rehearsal_errors(production: Path, rehearsal: Path) -> list[str]:
    """The rehearsal bundle must be the same agent graph with the mock router; production must not be mock."""
    errors = []
    if is_mock(production):
        errors.append("production /agents/ bundle uses the mock router; build it with --proxy-url")
    if not is_mock(rehearsal):
        errors.append("rehearsal bundle does not use the mock router; build it with --mock-llm")
    diff = graph_diff(graph_of(production), graph_of(rehearsal))
    if diff:
        errors.append(f"rehearsal agent graph differs from production beyond model configuration at: {', '.join(diff[:10])}")
    return errors


def copy_bundle(bundle: Path, dest: Path, prefix: str) -> str:
    """Copies a bundle to <root>/<prefix>/ and returns its _headers rules rewritten for that prefix."""
    shutil.copytree(bundle, dest)
    text = (dest / "_headers").read_text(encoding="utf-8")
    (dest / "_headers").unlink()
    return text if prefix == "agents" else re.sub(r"(?m)^/agents/", f"/{prefix}/", text)


def assemble_primary(out: Path, api_origin: str, extra_connect: list[str],
                     production: Path | None = None, rehearsal: Path | None = None, public: bool = False) -> list[str]:
    web_dist = WEB / "dist"
    bundle = production or DIST / "actgrid"
    if not (web_dist / "index.html").exists():
        raise SystemExit("web/dist is not built: run `npm run build` in web/")
    root = out / "primary"
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(web_dist, root)
    bundle_headers = copy_bundle(bundle, root / "agents", "agents")
    if not (root / "favicon.ico").exists():
        shutil.copy2(WEB / "public" / "favicon.ico", root / "favicon.ico")
    (root / "404.html").write_text(NOT_FOUND, encoding="utf-8", newline="\n")
    connect = [api_origin, *extra_connect]
    agents_html = [root / "agents" / "index.html"]
    site_csp = "Content-Security-Policy: " + csp(inline_hashes([root / "index.html"]), connect, "'none'", frame_src="'self'")
    agents_csp = "Content-Security-Policy: " + csp(inline_hashes(agents_html), connect, "'self'", byok=True)
    rules = {"/*": SECURITY, "/": [site_csp], "/index.html": [site_csp],
             "/agents/": [agents_csp], "/agents/index.html": [agents_csp],
             "/404.html": [f"Content-Security-Policy: {NOT_FOUND_CSP}"]}
    errors = []
    if public and production is None:
        errors.append("--public requires an explicit --production-bundle (the default network/dist/actgrid is the local mock build)")
    if public and is_mock(bundle):
        errors.append("--public: the production /agents/ bundle uses the mock router; build it with --proxy-url")
    prefixes: tuple[str, ...] = ("agents",)
    if rehearsal is not None:
        errors += [e for e in rehearsal_errors(bundle, rehearsal) if not (public and "production /agents/" in e)]
        bundle_headers = bundle_headers.rstrip() + "\n" + copy_bundle(rehearsal, root / "agents-rehearsal", "agents-rehearsal")
        r_csp = "Content-Security-Policy: " + csp(inline_hashes([root / "agents-rehearsal" / "index.html"]), connect, "'self'", byok=True)
        rules.update({"/agents-rehearsal/*": [NOINDEX], "/agents-rehearsal/": [r_csp], "/agents-rehearsal/index.html": [r_csp]})
        prefixes = ("agents", "agents-rehearsal")
    (root / "_headers").write_text(headers_file(bundle_headers, rules), encoding="utf-8", newline="\n")
    return errors + check(root, "actgrid", prefixes)


# Primary 404 page. With a top-level 404.html, Cloudflare Pages answers unknown paths with HTTP 404 instead of
# its single-page fallback (index.html with 200), so removed paths such as /agents-rehearsal/ do not appear to
# exist. Pages applies _headers by the requested path, not by the file served, so an arbitrary missing path
# gets only the /* rules: the page therefore carries its own CSP in a <meta> element. No script, no external
# resource. The site's own routes use the #/ fragment, which never reaches the server.
NOT_FOUND_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; base-uri 'none'; form-action 'none'"
NOT_FOUND = f"""<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{NOT_FOUND_CSP}">
<meta name="robots" content="noindex"><link rel="icon" href="/favicon.ico"><title>Not found - ActGrid</title></head>
<body style="font-family:system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem;line-height:1.5">
<h1>Not found</h1>
<p>There is nothing at this address. <a href="/">ActGrid home</a> &middot; <a href="/agents/">agents</a></p>
</body></html>
"""


PEER_LANDING = """<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/favicon.ico"><title>ActGrid peer probe</title></head>
<body style="font-family:system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem;line-height:1.5">
<h1>ActGrid peer probe</h1>
<p>A second, independent agent site used to show that ActGrid's agent network can be loaded and run from
another origin, and that ActGrid can call another site's network (WAW &sect;3.2).</p>
<p><a href="/agents/">Open the peer-probe agents</a> &middot; <a href="/agents/agent-manifest.json">manifest</a></p>
</body></html>
"""


def assemble_peer(out: Path, connect: list[str]) -> list[str]:
    root = out / "peer"
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(DIST / "actgrid_peer_probe", root / "agents")
    bundle_headers = (root / "agents" / "_headers").read_text(encoding="utf-8")
    (root / "agents" / "_headers").unlink()
    (root / "index.html").write_text(PEER_LANDING, encoding="utf-8")
    shutil.copy2(WEB / "public" / "favicon.ico", root / "favicon.ico")
    agents_html = [root / "agents" / "index.html"]
    landing = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    agents_csp = "Content-Security-Policy: " + csp(inline_hashes(agents_html), connect, "'self'", byok=True)
    rules = {"/*": SECURITY, "/": ["Content-Security-Policy: " + landing], "/index.html": ["Content-Security-Policy: " + landing],
             "/agents/": [agents_csp], "/agents/index.html": [agents_csp]}
    shutil.copytree(BAD_FIXTURE, root / "bad")   # deliberately invalid network for B11 (W7)
    rules["/bad/*"] = ["Access-Control-Allow-Origin: *", NOINDEX]
    (root / "_headers").write_text(headers_file(bundle_headers, rules), encoding="utf-8", newline="\n")
    errors = check(root, "actgrid_peer_probe")
    hs = headers_for(parse_headers((root / "_headers").read_text(encoding="utf-8")), "/bad/bad_net.network.json")
    if not (root / "bad" / "bad_net.network.json").is_file() or "Access-Control-Allow-Origin: *" not in hs:
        errors.append("/bad/ fixture missing or lacks Access-Control-Allow-Origin: *")
    return errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api-origin", required=True, help="origin of the API and MCP service")
    ap.add_argument("--primary-origin", required=True, help="origin of the primary site (the peer's agents call it)")
    ap.add_argument("--peer-origin", required=True, help="origin of the peer-probe site")
    ap.add_argument("--extra-connect", nargs="*", default=[], help="further connect-src origins (e.g. loopback test servers)")
    ap.add_argument("--out", type=Path, default=ROOT / "site")
    ap.add_argument("--production-bundle", type=Path, default=None,
                    help="actgrid bundle for /agents/ (default network/dist/actgrid)")
    ap.add_argument("--public", action="store_true",
                    help="deployment mode: refuse a mock-router production bundle and require --production-bundle")
    ap.add_argument("--rehearsal-bundle", type=Path, default=None,
                    help="mock-router build of the same graph for /agents-rehearsal/ (public A4 only)")
    a = ap.parse_args(argv)
    api_o = origin(check_url("--api-origin", a.api_origin))
    primary_o = origin(check_url("--primary-origin", a.primary_origin))
    peer_o = origin(check_url("--peer-origin", a.peer_origin))
    extra = [origin(check_url("--extra-connect", u)) for u in a.extra_connect]
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    report = {"public": a.public, "api_origin": api_o, "primary_origin": primary_o, "peer_origin": peer_o,
              "rehearsal": bool(a.rehearsal_bundle),
              "primary_errors": assemble_primary(out, api_o, [peer_o, *extra], a.production_bundle, a.rehearsal_bundle, a.public),
              "peer_errors": assemble_peer(out, [api_o, primary_o, *extra])}
    report["ok"] = not report["primary_errors"] and not report["peer_errors"]
    (out / "assembly-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
