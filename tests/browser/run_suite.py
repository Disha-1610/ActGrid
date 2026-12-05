"""Run the M4a browser acceptance suite (drive.mjs) against the built bundles in network/dist.

Loopback only. No model, no deployment, no external network. Steps:
  1. Assemble two site roots the way M5 site assembly will (docs/architecture/m4a-runtime-findings
     R3): <root>/agents/ = the built bundle; <root>/_headers = the bundle's _headers moved to the
     webroot (Cloudflare Pages reads it only there) plus test-fixture rules; <root>/favicon.ico.
     The peer root also carries the deliberately invalid network at /bad/ (B11).
  2. Start the stub MCP service (127.0.0.1:9001, stateful sessions, NO 405 workaround) and the two
     static servers (8080 primary, 8081 peer).
  3. Run drive.mjs in a fresh headless Chrome profile.
  4. Stop every process and confirm the ports are closed.

Usage: python tests/browser/run_suite.py --out DIR [--chrome PATH]
Environment: STUB_PYTHON  interpreter with mcp and uvicorn (default: NSDEPLOY_PYTHON, then
             ../nsdeploy/.venv beside this repository, then this interpreter)
Exit code: drive.mjs's (0 only when no check FAILS).
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DIST = ROOT / "network" / "dist"
PORTS = {"stub": 9001, "primary": 8080, "peer": 8081, "proxysite": 8082}
TOKEN = "browser-suite-researcher-token-0123456789"
def stub_python() -> str:
    for cand in (os.environ.get("STUB_PYTHON"), os.environ.get("NSDEPLOY_PYTHON"),
                 str(ROOT.parent / "nsdeploy" / ".venv" / "Scripts" / "python.exe"),
                 str(ROOT.parent / "nsdeploy" / ".venv" / "bin" / "python")):
        if cand and Path(cand).exists():
            return cand
    return sys.executable


DEFAULT_CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_port(port: int, seconds: float = 20) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if port_open(port):
            return
        time.sleep(0.2)
    raise RuntimeError(f"nothing is listening on 127.0.0.1:{port}")


def assemble(bundle: str, root: Path, extra_headers: str = "", bad: bool = False) -> None:
    assemble_from(DIST / bundle, root, extra_headers, bad)


def assemble_from(src: Path, root: Path, extra_headers: str = "", bad: bool = False) -> None:
    if not (src / "agent-manifest.json").exists():
        raise SystemExit(f"{src} is not built: run scripts/build_network.py first")
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(src, root / "agents")
    headers = (src / "_headers").read_text(encoding="utf-8").rstrip() + "\n" + extra_headers
    (root / "_headers").write_text(headers, encoding="utf-8", newline="\n")
    shutil.copy2(HERE / "fixtures" / "favicon.ico", root / "favicon.ico")
    if bad:
        shutil.copytree(HERE / "fixtures" / "bad", root / "bad")


def seed(runs_root: Path) -> None:
    """A completed, published SCRIPTED experiment "ref-grid-1" (no model, no cost)."""
    sys.path.insert(0, str(ROOT))
    from api.schemas.experiments import ApproveRequest, ExperimentProposal
    from api.services.registry import Services
    from api.settings import Settings
    from engine.experiments.runner import environment
    from engine.experiments.schemas import ApprovalState, ExperimentRecord
    sv = Services.build(Settings.from_env({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(runs_root)}))
    p = ExperimentProposal.model_validate({
        "title": "Reference grid (scripted dry run)", "points": [[2, 3], [3, 3], [0, 2]], "repetitions": 2,
        "sampling": {"strategy": "grid", "threshold": 0.5, "seed": 1}, "ambiguous_policy": "exclude",
        "max_cost_usd": 1.0, "max_steps_per_run": 8})
    sv.store.save_record(ExperimentRecord(experiment_id="ref-grid-1", version=1, config=sv.experiments.to_config(p),
                                          approval=ApprovalState.PROPOSED, software=environment()))
    sv.experiments.approve("ref-grid-1", ApproveRequest(approved_by="browser-suite"))
    sv.worker.execute("ref-grid-1")
    sv.experiments.publish("ref-grid-1")


def real_sites(sites: Path) -> None:
    """The sites exactly as deployed (assemble_site.py: React + bundle + root _headers with CSP). The React
    site is rebuilt first with VITE_API_BASE pointing at the rehearsal API, as the deployment build does."""
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("npm is required to build the website")
    if subprocess.call([npm, "run", "build"], cwd=ROOT / "web", stdout=subprocess.DEVNULL,
                       env={**os.environ, "VITE_API_BASE": "http://127.0.0.1:9001"}):
        raise SystemExit("website build failed (cd web && npm run build)")
    rc = subprocess.call([sys.executable, str(ROOT / "scripts" / "assemble_site.py"), "--api-origin", "http://127.0.0.1:9001",
                          "--primary-origin", "http://127.0.0.1:8080", "--peer-origin", "http://127.0.0.1:8081",
                          "--out", str(sites)], stdout=subprocess.DEVNULL)
    if rc:
        raise SystemExit(f"site assembly failed; see {sites / 'assembly-report.json'}")
    for a, b in (("primary", "8080"), ("peer", "8081")):
        if (sites / b).exists():
            shutil.rmtree(sites / b)
        (sites / a).rename(sites / b)
    shutil.copytree(HERE / "fixtures" / "bad", sites / "8081" / "bad")
    with open(sites / "8081" / "_headers", "a", encoding="utf-8", newline="\n") as f:
        f.write("/bad/*\n  Access-Control-Allow-Origin: *\n")
    proxy_bundle = ROOT / "network" / "dist-proxy" / "actgrid"
    if not (proxy_bundle / "agent-manifest.json").exists():
        raise SystemExit("proxy-router bundle missing: python scripts/build_network.py actgrid --proxy-url "
                         "http://127.0.0.1:9001/llm/v1 --agent-model actgrid-rehearsal "
                         "--site-url http://127.0.0.1:8082/agents --out network/dist-proxy/actgrid")
    assemble_from(proxy_bundle, sites / "8082")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--chrome", default=os.environ.get("CHROME_PATH", DEFAULT_CHROME))
    ap.add_argument("--api", choices=["real", "stub"], default="real",
                    help="real: api.main (scripted execution, proxy mock) seeded with ref-grid-1; stub: stub_mcp.py")
    ap.add_argument("--stub-mode", choices=["stateful", "stateless", "get405"], default="stateful",
                    help="stateful is the ONLY acceptance mode; the others are negative controls that B18c/B18 must reject")
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    busy = [p for p in PORTS.values() if port_open(p)]
    if busy:
        raise SystemExit(f"ports already in use: {busy}")

    sites = out / "sites"
    if sites.exists():
        shutil.rmtree(sites)
    if args.api == "real":
        real_sites(sites)
    else:
        assemble("actgrid", sites / "8080")
        assemble("actgrid_peer_probe", sites / "8081", "/bad/*\n  Access-Control-Allow-Origin: *\n", bad=True)

    call_log = out / "calls.jsonl"
    env = {**os.environ, "STUB_LOG": str(call_log)}
    env.pop("STUB_GET_405", None)
    env.pop("STUB_STATELESS", None)
    if args.stub_mode == "stateless":
        env["STUB_STATELESS"] = "1"
    elif args.stub_mode == "get405":
        env["STUB_GET_405"] = "1"
    call_log.write_text("", encoding="utf-8")
    if args.api == "real":
        runs = out / "runs"
        if runs.exists():
            shutil.rmtree(runs)
        seed(runs)
        env = {k: v for k, v in env.items() if not k.startswith(("ACTGRID_", "OPENAI_", "ANTHROPIC_"))}
        env.update({"ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(runs),
                    "ACTGRID_ALLOWED_ORIGINS": "http://127.0.0.1:8080,http://127.0.0.1:8082", "ACTGRID_EXECUTION_MODE": "scripted",
                    "ACTGRID_CALL_LOG": str(call_log), "ACTGRID_PROXY_MODE": "mock",
                    "ACTGRID_PROXY_MODEL": "actgrid-rehearsal"})
        api_cmd = [sys.executable, "-m", "uvicorn", "api.main:create_app", "--factory",
                   "--host", "127.0.0.1", "--port", str(PORTS["stub"]), "--log-level", "warning"]
        print("api: real (scripted execution, proxy mock)")
    else:
        api_cmd = [stub_python(), str(HERE / "stub_mcp.py"), str(PORTS["stub"])]
    print(f"stub mode: {args.stub_mode}{'' if args.stub_mode == 'stateful' else ' (NEGATIVE CONTROL, not acceptance evidence)'}")
    procs: list[subprocess.Popen] = []
    logs = []
    try:
        for name, cmd in [
            ("stub", api_cmd),
            ("primary", [sys.executable, str(HERE / "serve.py"), str(PORTS["primary"]), str(sites / "8080")]),
            ("peer", [sys.executable, str(HERE / "serve.py"), str(PORTS["peer"]), str(sites / "8081")]),
        ] + ([("proxysite", [sys.executable, str(HERE / "serve.py"), str(PORTS["proxysite"]), str(sites / "8082")])]
             if args.api == "real" else []):
            log = open(out / f"{name}.log", "w", encoding="utf-8")
            logs.append(log)
            procs.append(subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=ROOT))
            wait_port(PORTS[name])
        rc = 0
        if args.api == "real":
            print("--- HTTP deployment checks (scripts/validate_network.py) ---", flush=True)
            rc = subprocess.call([sys.executable, str(ROOT / "scripts" / "validate_network.py"), "--site", "http://127.0.0.1:8080",
                                  "--peer", "http://127.0.0.1:8081", "--api", "http://127.0.0.1:9001",
                                  "--out", str(out / "validate-network.json")], timeout=5 * 60)
            call_log.write_text("", encoding="utf-8")   # B3/B4 count only the browser's own MCP calls
        rc = max(rc, subprocess.call(["node", str(HERE / "drive.mjs"), args.chrome, str(out), str(call_log)], timeout=30 * 60))
        if args.api == "real":
            print("--- W2/W5 suite (proxy-router site 8082, proxy MOCK mode) ---", flush=True)
            rc = max(rc, subprocess.call(["node", str(HERE / "drive_w2.mjs"), args.chrome, str(out / "w2")], timeout=15 * 60))
            print("--- researcher website suite (React site 8080, real API) ---", flush=True)
            rc = max(rc, subprocess.call(["node", str(HERE / "drive_web.mjs"), args.chrome, str(out / "web"), TOKEN], timeout=15 * 60))
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        for log in logs:
            log.close()
        time.sleep(1)
        still = [p for p in PORTS.values() if port_open(p)]
        print(f"servers stopped; ports still open: {still or 'none'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
