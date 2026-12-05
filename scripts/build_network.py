"""Build and validate an ActGrid agent-network static bundle (M4a).

Steps (docs/architecture/m4a-plan-2026-12-04.md §4, step 5):
  1. Substitute the quoted ${...} placeholders in the network HOCON with checked URLs.
  2. Run the pinned nsDeploy:  python -m nsdeploy <hocon> --static-bundle --out <dir> --site-url <base>
  3. Run scripts/validate_network.mjs on the resolved <network>.network.json.
  4. Check the generated agent-manifest.json fields (WAW §3.3; plan §1.4).
  5. Scan the published files for secrets.

Offline by default: the default URLs are loopback addresses, nothing is deployed, and no model is
called. --mock-llm makes nsDeploy's keyless deterministic mock the default router; it is for local
builds and the peer probe only.

Usage:
  python scripts/build_network.py actgrid    [--mcp-base URL] [--peer-url URL] [--site-url URL] [--out DIR]
                                             (--mock-llm | --proxy-url URL --agent-model NAME)
  python scripts/build_network.py peer-probe [--primary-url URL] [--site-url URL] [--out DIR] [--mock-llm]
Environment:
  NSDEPLOY_ROOT       pinned nsDeploy clone (default: ../nsdeploy beside this repository)
  NSDEPLOY_PYTHON     interpreter with nsDeploy's dependencies (default: <NSDEPLOY_ROOT>/.venv)
  ACTGRID_RESEARCHER_TOKEN, MODEL_API_KEY  if set, their values must not appear in the bundle
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
NETWORKS = {
    "actgrid": {
        "source": ROOT / "network" / "actgrid.hocon",
        "name": "actgrid",
        "front_man": "cartographer_orchestrator",
        "agents": 3,
        "placeholders": {"ACTGRID_MCP_BASE": "mcp_base", "ACTGRID_PEER_URL": "peer_url"},
        "mcp_roles": ("status", "propose", "analysis"),
    },
    "peer-probe": {
        "source": ROOT / "network" / "peer-probe" / "actgrid_peer_probe.hocon",
        "name": "actgrid_peer_probe",
        "front_man": "probe_front",
        "agents": 2,
        "placeholders": {"ACTGRID_PRIMARY_URL": "primary_url"},
    },
}
# nsDeploy is pinned to one commit and carries ActGrid's runtime patch (D6, D7, D8, error
# hygiene): patches/nsdeploy/README.md. The build refuses to run against anything else.
NSDEPLOY_COMMIT = "1a3d3ba8241b01c308ca519c2594db7c04d9a6db"
NSDEPLOY_PATCH = ROOT / "patches" / "nsdeploy" / "0001-actgrid-runtime-fixes.patch"
# Markers the built bundle must contain (patched runtime) and must not contain (defects).
BUNDLE_MUST_CONTAIN = {
    "runtime/ts-package/engine.js": ["ACTGRID PATCH (D7)", "ACTGRID PATCH (D8)", "ACTGRID PATCH (Q1)", "ACTGRID PATCH (T1)", "sanitizeToolResult"],
    "runtime/ts-package/generated/browser/neuro-san-session.mjs": ["closeMcpSessions", "openMcpClients"],
}
BUNDLE_MUST_NOT_CONTAIN = {
    "runtime/ui.js": ["demo-customer-token-123"],
}

LOCAL_DEFAULTS = {
    "mcp_base": "http://127.0.0.1:9001",
    "peer_url": "http://127.0.0.1:8081/agents/actgrid_peer_probe",
    "primary_url": "http://127.0.0.1:8080/agents/actgrid",
}
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    re.compile(r"sk-or-v1-[A-Za-z0-9]{10,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
]
REQUIRED_MANIFEST_KEYS = ("networks", "llm_router", "peer_policy")


class BuildError(RuntimeError):
    pass


def check_url(label: str, url: str, path_suffix: str | None = None) -> str:
    """https is required unless the host is loopback (WAW §3.2, §3.3)."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise BuildError(f"{label} must be an absolute http(s) URL: {url!r}")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise BuildError(f"{label} must use https unless it is a loopback address: {url!r}")
    if parts.query or parts.fragment or '"' in url or "\\" in url:
        raise BuildError(f"{label} must not contain a query, fragment, quote or backslash: {url!r}")
    if path_suffix and not parts.path.rstrip("/").endswith(path_suffix):
        raise BuildError(f"{label} must end with {path_suffix!r}: {url!r}")
    return url


def substitute(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("${" + key + "}", value)
    leftover = re.findall(r"\$\{[A-Z_]+\}", text)
    if leftover:
        raise BuildError(f"unsubstituted placeholders: {sorted(set(leftover))}")
    return text


def nsdeploy_python(ns_root: Path) -> Path:
    explicit = os.environ.get("NSDEPLOY_PYTHON")
    if explicit:
        return Path(explicit)
    for candidate in (ns_root / ".venv" / "Scripts" / "python.exe", ns_root / ".venv" / "bin" / "python"):
        if candidate.exists():
            return candidate
    return Path(sys.executable)


def check_manifest(out: Path, spec: dict) -> list[str]:
    errors: list[str] = []
    manifest_path = out / "agent-manifest.json"
    if not manifest_path.exists():
        return ["agent-manifest.json was not generated"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for key in REQUIRED_MANIFEST_KEYS:
        if key not in manifest:
            errors.append(f"manifest lacks {key!r}")
    entries = [n for n in manifest.get("networks", []) if n.get("name") == spec["name"]]
    if len(entries) != 1:
        errors.append(f"manifest must list network {spec['name']!r} exactly once")
    else:
        entry = entries[0]
        if entry.get("front_man") != spec["front_man"]:
            errors.append(f"manifest front_man is {entry.get('front_man')!r}, expected {spec['front_man']!r}")
        hocon = entry.get("hocon")
        if not isinstance(hocon, str) or not (out / hocon).resolve().is_file():
            errors.append(f"manifest hocon {hocon!r} does not resolve to a file in the bundle")
    router = manifest.get("llm_router", {})
    if not isinstance(router, dict) or not router.get("base_url"):
        errors.append("manifest llm_router.base_url is missing")
    if manifest.get("agent_mcp", {}).get("available") not in (False, None):
        errors.append("agent_mcp.available must be false: there is no inbound whole-network facade (Q3)")
    return errors


def check_k1(network_json: Path, spec: dict, values: dict[str, str]) -> list[str]:
    """K1: public agents reach MCP only through role endpoints, never the full /mcp endpoint with run_experiment."""
    roles = spec.get("mcp_roles")
    if not roles:
        return []
    base = values["ACTGRID_MCP_BASE"].rstrip("/")
    allowed = {f"{base}/{role}/mcp" for role in roles}
    errors: list[str] = []
    network = json.loads(network_json.read_text(encoding="utf-8"))
    text = json.dumps(network)
    if "run_experiment" in text:
        errors.append("K1: the public network mentions run_experiment")
    for agent in network.get("tools", []):
        for ref in agent.get("tools", []) or []:
            url = ref.get("url") if isinstance(ref, dict) else ref
            if isinstance(url, str) and url.startswith(base) and url not in allowed:
                errors.append(f"K1: {agent.get('name')} uses MCP endpoint {url!r}; only role endpoints are allowed")
    return errors


def scan_secrets(out: Path) -> list[str]:
    """Scan published data and pages. runtime/ holds library code whose strings are not secrets (M0 check 6)."""
    literal = [v for v in (os.environ.get("ACTGRID_RESEARCHER_TOKEN"), os.environ.get("MODEL_API_KEY")) if v and len(v) >= 8]
    hits: list[str] = []
    for path in out.rglob("*"):
        if not path.is_file() or path.suffix not in {".json", ".html", ".js", ".css", ".txt", ".md", ".htaccess"} and path.name != "_headers":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(out).as_posix()
        for value in literal:
            if value in text:
                hits.append(f"{rel}: contains a configured secret value")
        if rel.startswith("runtime/"):
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                hits.append(f"{rel}: matches {pattern.pattern}")
    return hits


def check_nsdeploy(ns_root: Path) -> None:
    """The clone must be at NSDEPLOY_COMMIT with NSDEPLOY_PATCH applied (reverse-applies cleanly)."""
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ns_root, capture_output=True, text=True)
    if head.returncode != 0 or head.stdout.strip() != NSDEPLOY_COMMIT:
        raise BuildError(f"nsDeploy at {ns_root} is at {head.stdout.strip() or '?'}, expected {NSDEPLOY_COMMIT}")
    applied = subprocess.run(["git", "apply", "--reverse", "--check", str(NSDEPLOY_PATCH)], cwd=ns_root,
                             capture_output=True, text=True)
    if applied.returncode != 0:
        raise BuildError(f"ActGrid nsDeploy patch is not applied in {ns_root}. Run:\n"
                         f"  git -C {ns_root} apply {NSDEPLOY_PATCH}\n"
                         f"then rebuild the runtime (cd runtime-build && npm run build).\n"
                         f"{applied.stderr.strip()}")


def check_bundle_patch(out: Path) -> list[str]:
    """The built bundle carries the patched runtime (and the regenerated browser files)."""
    errors: list[str] = []
    for rel, markers in BUNDLE_MUST_CONTAIN.items():
        path = out / rel
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        errors += [f"{rel}: missing patch marker {m!r} (runtime not rebuilt after patching?)" for m in markers if m not in text]
    for rel, markers in BUNDLE_MUST_NOT_CONTAIN.items():
        path = out / rel
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        errors += [f"{rel}: still contains {m!r}" for m in markers if m in text]
    return errors


MODEL_NAME = re.compile(r"^[A-Za-z0-9._:/-]{1,100}$")


def with_model(hocon: str, model: str) -> str:
    """Network-level llm_config (Neuro SAN data model): the model every agent asks the router for."""
    if not MODEL_NAME.match(model):
        raise BuildError(f"--agent-model {model!r} is not a plain model name")
    m = re.search(r"^\{", hocon, re.M)          # the top-level opening brace, not one inside a comment
    if not m:
        raise BuildError("network HOCON has no top-level '{' line")
    i = m.start()
    return hocon[:i + 1] + f'\n  llm_config = {{ model_name = "{model}" }}\n' + hocon[i + 1:]


def declare_proxy(out: Path, proxy_url: str) -> dict:
    """Q1: the publisher-funded proxy is the default router; BYOK keys still go to byok_router.
    The runtime treats it as keyless only because llm_router.proxy is true (ACTGRID PATCH Q1)."""
    path = out / "agent-manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    router = manifest.get("llm_router", {})
    manifest["llm_router"] = {"base_url": proxy_url, "mock": False, "proxy": True,
                              "byok_router": router.get("byok_router") or "https://api.openai.com/v1"}
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest["llm_router"]


def build(target: str, urls: dict[str, str], site_url: str, out: Path, mock_llm: bool,
          proxy_url: str | None = None, agent_model: str | None = None) -> dict:
    spec = NETWORKS[target]
    ns_root = Path(os.environ.get("NSDEPLOY_ROOT", ROOT.parent / "nsdeploy")).resolve()
    if not (ns_root / "nsdeploy" / "__main__.py").exists():
        raise BuildError(f"nsDeploy not found at {ns_root}; set NSDEPLOY_ROOT")
    check_nsdeploy(ns_root)

    values = {key: urls[arg] for key, arg in spec["placeholders"].items()}
    work = ROOT / "network" / "build"
    work.mkdir(parents=True, exist_ok=True)
    resolved_hocon = work / f"{spec['name']}.hocon"  # nsDeploy names the network after the file stem
    hocon_text = substitute(spec["source"].read_text(encoding="utf-8"), values)
    if agent_model:
        hocon_text = with_model(hocon_text, agent_model)
    resolved_hocon.write_text(hocon_text, encoding="utf-8")

    if out.exists():
        shutil.rmtree(out)
    # An empty local "studio" keeps dependency resolution offline (the default source is GitHub).
    empty_studio = work / "empty-studio"
    empty_studio.mkdir(exist_ok=True)
    command = [str(nsdeploy_python(ns_root)), "-m", "nsdeploy", str(resolved_hocon), "--static-bundle",
               "--out", str(out), "--site-url", site_url, "--studio", str(empty_studio)]
    if mock_llm:
        command.append("--mock-llm")
    env = {**os.environ, "PYTHONUTF8": "1"}
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MODEL_API_KEY"):
        env.pop(key, None)  # nsDeploy reads OPENAI_API_KEY only for --theme; never pass keys to the build
    done = subprocess.run(command, cwd=ns_root, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise BuildError(f"nsDeploy failed ({done.returncode}):\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")

    # Apache-2.0 §4(a): the redistributed nsDeploy runtime ships with its licence and ActGrid's
    # notice of modification (audit P3). The patched files carry "ACTGRID PATCH" markers (§4(b)).
    licence = ns_root / "LICENSE.txt"
    if not licence.is_file():
        raise BuildError(f"nsDeploy licence not found at {licence}")
    (out / "runtime").mkdir(exist_ok=True)
    shutil.copy2(licence, out / "runtime" / "LICENSE.txt")
    shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", out / "runtime" / "NOTICE.md")

    router = declare_proxy(out, proxy_url) if proxy_url else None
    network_json = out / f"{spec['name']}.network.json"
    if not network_json.exists():
        raise BuildError(f"nsDeploy did not write {network_json.name}")
    validator = subprocess.run(
        ["node", str(ROOT / "scripts" / "validate_network.mjs"), str(network_json),
         "--front-man", spec["front_man"], "--agents", str(spec["agents"]), "--json"],
        cwd=ROOT, env={**env, "NSDEPLOY_ROOT": str(ns_root)}, capture_output=True, text=True, encoding="utf-8")
    try:
        validation = json.loads(validator.stdout)
    except json.JSONDecodeError as exc:
        raise BuildError(f"validator did not return JSON:\n{validator.stdout}\n{validator.stderr}") from exc

    report = {
        "network": spec["name"],
        "out": str(out),
        "site_url": site_url,
        "mock_llm": mock_llm,
        "llm_router": router or json.loads((out / "agent-manifest.json").read_text(encoding="utf-8")).get("llm_router"),
        "agent_model": agent_model,
        "urls": values,
        "validation_ok": validation.get("allOk", False),
        "validation": {k: validation.get(k) for k in ("runtime", "keywords", "params", "cycles", "profile", "frontMan")},
        "manifest_errors": check_manifest(out, spec),
        "secret_hits": scan_secrets(out),
        "k1_errors": check_k1(network_json, spec, values),
        "patch_errors": check_bundle_patch(out),
    }
    report["ok"] = (not report["patch_errors"] and report["validation_ok"] and not report["manifest_errors"] and not report["secret_hits"]
                    and not report["k1_errors"])
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", choices=sorted(NETWORKS))
    parser.add_argument("--mcp-base", default=LOCAL_DEFAULTS["mcp_base"], help="base URL of the MCP service (role endpoints are appended)")
    parser.add_argument("--peer-url", default=LOCAL_DEFAULTS["peer_url"])
    parser.add_argument("--primary-url", default=LOCAL_DEFAULTS["primary_url"])
    parser.add_argument("--site-url", help="public base of the bundle, e.g. https://<host>/agents")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--mock-llm", action="store_true", help="keyless deterministic default router (local builds and peer probe)")
    parser.add_argument("--proxy-url", help="publisher-funded default router, e.g. https://<api>/llm/v1 (decision Q1)")
    parser.add_argument("--agent-model", help="model name the agents request; must match the proxy's ACTGRID_PROXY_MODEL")
    args = parser.parse_args(argv)
    if args.mock_llm and args.proxy_url:
        parser.error("--mock-llm and --proxy-url are alternatives")
    if bool(args.proxy_url) != bool(args.agent_model):
        parser.error("--proxy-url and --agent-model go together")

    spec = NETWORKS[args.target]
    try:
        urls = {
            "mcp_base": check_url("--mcp-base", args.mcp_base.rstrip("/")),
            "peer_url": check_url("--peer-url", args.peer_url, "/actgrid_peer_probe"),
            "primary_url": check_url("--primary-url", args.primary_url, "/actgrid"),
        }
        default_port = "8080" if args.target == "actgrid" else "8081"
        site_url = check_url("--site-url", (args.site_url or f"http://127.0.0.1:{default_port}/agents").rstrip("/"))
        out = (args.out or ROOT / "network" / "dist" / spec["name"]).resolve()
        proxy_url = check_url("--proxy-url", args.proxy_url.rstrip("/"), "/llm/v1") if args.proxy_url else None
        report = build(args.target, urls, site_url, out, args.mock_llm, proxy_url, args.agent_model)
    except BuildError as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
