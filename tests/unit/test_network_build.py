"""M4a: network build and validation (docs/architecture/m4a-plan-2026-12-04.md).

Pure-Python checks always run. The end-to-end build needs the pinned nsDeploy clone, its virtual
environment and Node; it is skipped when they are absent. Nothing here contacts a remote host:
every URL is a loopback address and dependency resolution uses an empty local studio.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_network as bn  # noqa: E402

NS_ROOT = Path(os.environ.get("NSDEPLOY_ROOT", ROOT.parent / "nsdeploy"))
HAVE_NSDEPLOY = (NS_ROOT / "nsdeploy" / "__main__.py").exists() and bn.nsdeploy_python(NS_ROOT).exists()
HAVE_NODE = shutil.which("node") is not None
needs_toolchain = pytest.mark.skipif(not (HAVE_NSDEPLOY and HAVE_NODE), reason="nsDeploy clone or Node not available")


# --- pure-Python rules -------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["https://api.example.org", "http://127.0.0.1:9001", "http://localhost:8080/agents"])
def test_check_url_accepts_https_and_loopback(url):
    assert bn.check_url("x", url) == url


@pytest.mark.parametrize("url", ["http://api.example.org", "ftp://x/mcp", "https://x/mcp?a=1", "https://x/m\"cp", "/relative"])
def test_check_url_rejects_insecure_or_malformed(url):
    with pytest.raises(bn.BuildError):
        bn.check_url("x", url)


def test_check_url_suffix():
    with pytest.raises(bn.BuildError):
        bn.check_url("peer", "https://peer.example/agents/other", "/actgrid_peer_probe")


def test_substitute_requires_every_placeholder():
    assert bn.substitute('"${A}/x"', {"A": "https://h"}) == '"https://h/x"'
    with pytest.raises(bn.BuildError):
        bn.substitute('"${A}" "${B}"', {"A": "x"})


def test_sources_have_expected_placeholders_and_no_run_tool():
    actgrid = bn.NETWORKS["actgrid"]["source"].read_text(encoding="utf-8")
    probe = bn.NETWORKS["peer-probe"]["source"].read_text(encoding="utf-8")
    assert "${ACTGRID_MCP_BASE}/status/mcp" in actgrid
    assert "${ACTGRID_MCP_BASE}/propose/mcp" in actgrid
    assert "${ACTGRID_MCP_BASE}/analysis/mcp" in actgrid
    assert "${ACTGRID_PRIMARY_URL}" in probe
    # K1: the only mentions of run_experiment are comments.
    code_lines = [ln for ln in actgrid.splitlines() if not ln.lstrip().startswith("#")]
    assert not any("run_experiment" in ln for ln in code_lines)


def _write_network(tmp_path: Path, tools_refs: list, extra: str = "") -> Path:
    network = {"metadata": {"description": "d" + extra},
               "tools": [{"name": "front", "function": {"description": "f"}, "instructions": "i", "tools": tools_refs}]}
    path = tmp_path / "x.network.json"
    path.write_text(json.dumps(network), encoding="utf-8")
    return path


def test_k1_allows_only_role_endpoints(tmp_path):
    spec = bn.NETWORKS["actgrid"]
    base = "https://api.example.org"
    ok = _write_network(tmp_path, [f"{base}/status/mcp", f"{base}/propose/mcp", f"{base}/analysis/mcp"])
    assert bn.check_k1(ok, spec, {"ACTGRID_MCP_BASE": base}) == []
    full = _write_network(tmp_path, [f"{base}/mcp"])
    assert any("only role endpoints" in e for e in bn.check_k1(full, spec, {"ACTGRID_MCP_BASE": base}))
    named = _write_network(tmp_path, [f"{base}/status/mcp"], extra=" run_experiment")
    assert any("run_experiment" in e for e in bn.check_k1(named, spec, {"ACTGRID_MCP_BASE": base}))


def test_secret_scan(tmp_path, monkeypatch):
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime" / "lib.js").write_text('const example = "sk-' + "a" * 30 + '";', encoding="utf-8")
    (tmp_path / "agent-manifest.json").write_text("{}", encoding="utf-8")
    assert bn.scan_secrets(tmp_path) == []  # library strings under runtime/ are not flagged by pattern
    (tmp_path / "agent-manifest.json").write_text('{"k": "sk-' + "b" * 30 + '"}', encoding="utf-8")
    assert bn.scan_secrets(tmp_path)
    monkeypatch.setenv("ACTGRID_RESEARCHER_TOKEN", "tok-" + "c" * 32)
    (tmp_path / "agent-manifest.json").write_text("{}", encoding="utf-8")
    (tmp_path / "runtime" / "lib.js").write_text("tok-" + "c" * 32, encoding="utf-8")
    assert any("configured secret" in h for h in bn.scan_secrets(tmp_path))  # literal values are checked everywhere


# --- end-to-end build (offline) ------------------------------------------------------------------

@needs_toolchain
@pytest.mark.parametrize("target", ["actgrid", "peer-probe"])
def test_build_and_validate(target, tmp_path, monkeypatch):
    monkeypatch.delenv("ACTGRID_RESEARCHER_TOKEN", raising=False)
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    urls = {k: bn.LOCAL_DEFAULTS[k] for k in bn.LOCAL_DEFAULTS}
    port = "8080" if target == "actgrid" else "8081"
    report = bn.build(target, urls, f"http://127.0.0.1:{port}/agents", tmp_path / "dist", mock_llm=True)
    assert report["ok"], json.dumps(report, indent=2)
    manifest = json.loads((tmp_path / "dist" / "agent-manifest.json").read_text(encoding="utf-8"))
    assert manifest["agent_mcp"]["available"] is False  # Q3: no inbound whole-network facade


@needs_toolchain
def test_self_test_rejects_negative_fixtures_and_reproduces_defects(tmp_path):
    bn.build("actgrid", dict(bn.LOCAL_DEFAULTS), "http://127.0.0.1:8080/agents", tmp_path / "dist", mock_llm=True)
    done = subprocess.run(
        ["node", str(ROOT / "scripts" / "validate_network.mjs"), str(tmp_path / "dist" / "actgrid.network.json"),
         "--front-man", "cartographer_orchestrator", "--agents", "3", "--self-test", "--json"],
        cwd=ROOT, env={**os.environ, "NSDEPLOY_ROOT": str(NS_ROOT)}, capture_output=True, text=True, encoding="utf-8")
    result = json.loads(done.stdout)
    cases = {c["id"]: c for c in result["selfTest"]}
    assert result["allOk"], json.dumps(result["selfTest"], indent=2)
    assert {f"N{i}" for i in range(1, 21)} <= set(cases)
    # Checks run against the SHIPPED bundle (docs/architecture/m4a-runtime-findings-2026-12-04.md).
    assert cases["R0"]["ok"], cases["R0"]  # legacy engine/runner/kernel sly_data code is not loaded
    assert cases["D2"]["ok"]  # D2 is unpatched: still reproduced in the pinned runtime
    # D6, D7 and D8 are fixed by patches/nsdeploy; ok means the shipped bundle carries the fix.
    for fixed in ("D6", "D7", "D8"):
        assert cases[fixed]["ok"], cases[fixed]
    # Withdrawn: D3 and P1-P3/P6 exercised kernel.js, which the static bundle does not load (finding R0).
    assert not {"D3", "P1", "P2", "P3", "P6"} & set(cases)


# --- nsDeploy patch enforcement (patches/nsdeploy/README.md) --------------------------------------

def _bundle(tmp_path: Path, engine: str, session: str, ui: str) -> Path:
    for rel, text in (("runtime/ts-package/engine.js", engine),
                      ("runtime/ts-package/generated/browser/neuro-san-session.mjs", session),
                      ("runtime/ui.js", ui)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


PATCHED_ENGINE = "// ACTGRID PATCH (D7)\n// ACTGRID PATCH (D8)\n// ACTGRID PATCH (Q1)\n// ACTGRID PATCH (T1)\nfunction sanitizeToolResult() {}\n"
PATCHED_SESSION = "const openMcpClients = new Set();\nasync function closeMcpSessions() {}\n"


def test_bundle_patch_check_accepts_patched_bundle(tmp_path):
    assert bn.check_bundle_patch(_bundle(tmp_path, PATCHED_ENGINE, PATCHED_SESSION, "engine.streamTurn(text, { interaction });")) == []


@pytest.mark.parametrize("engine, session, ui, expected", [
    ("", PATCHED_SESSION, "", "ACTGRID PATCH (D7)"),                      # unpatched engine
    (PATCHED_ENGINE, "", "", "closeMcpSessions"),                          # runtime not rebuilt after patching
    (PATCHED_ENGINE, PATCHED_SESSION, 'slyData: { backend_token: "demo-customer-token-123" }', "demo-customer-token-123"),
])
def test_bundle_patch_check_rejects_unpatched_bundle(tmp_path, engine, session, ui, expected):
    errors = bn.check_bundle_patch(_bundle(tmp_path, engine, session, ui))
    assert any(expected in e for e in errors), errors


def test_patch_file_is_pinned_and_lf_only():
    patch = bn.NSDEPLOY_PATCH.read_bytes()
    assert b"\r\n" not in patch                                             # CRLF would break git apply
    assert b"ACTGRID PATCH (D7)" in patch and b"ACTGRID PATCH (D8)" in patch
    assert b"path.sep}node_modules" not in patch                           # local D1 Windows fix is excluded
    assert bn.NSDEPLOY_COMMIT == "1a3d3ba8241b01c308ca519c2594db7c04d9a6db"


@pytest.mark.skipif(not (NS_ROOT / ".git").exists(), reason="nsDeploy clone not available")
def test_nsdeploy_clone_is_pinned_and_patched():
    bn.check_nsdeploy(NS_ROOT)   # raises BuildError when the commit differs or the patch is not applied


# --- private-context policy (findings R1.2-R1.4) -------------------------------------------------

def _validate(tmp_path: Path, network: dict) -> dict:
    path = tmp_path / "net.network.json"
    path.write_text(json.dumps(network), encoding="utf-8")
    done = subprocess.run(["node", str(ROOT / "scripts" / "validate_network.mjs"), str(path), "--json"],
                          cwd=ROOT, env={**os.environ, "NSDEPLOY_ROOT": str(NS_ROOT)},
                          capture_output=True, text=True, encoding="utf-8")
    return json.loads(done.stdout)


def _two_agents(front_allow=None, second_allow=None) -> dict:
    front = {"name": "front", "function": {"description": "f"}, "instructions": "i", "tools": ["helper"]}
    helper = {"name": "helper", "function": {"description": "h"}, "instructions": "i"}
    if front_allow is not None:
        front["allow"] = front_allow
    if second_allow is not None:
        helper["allow"] = second_allow
    return {"metadata": {"description": "d"}, "tools": [front, helper]}


needs_validator = pytest.mark.skipif(not (NS_ROOT / "runtime-build" / "node_modules").exists() or not HAVE_NODE,
                                     reason="nsDeploy runtime-build or Node not available")


@needs_validator
@pytest.mark.parametrize("front_allow, second_allow", [
    (None, None),
    ({"to_downstream": {"sly_data": []}, "to_upstream": {"sly_data": []}}, None),
])
def test_private_context_policy_accepts_empty_rules(tmp_path, front_allow, second_allow):
    assert _validate(tmp_path, _two_agents(front_allow, second_allow))["allOk"]


@needs_validator
@pytest.mark.parametrize("front_allow, second_allow, expected", [
    ({"from_downstream": {"sly_data": []}}, None, "from_downstream"),             # R1.4: merge path, even empty
    ({"from_downstream": {"sly_data": ["http_headers"]}}, None, "from_downstream"),
    (None, {"to_downstream": {"sly_data": ["backend_token"]}}, "names"),        # R1.2: any calling agent
    (None, {"sly_data": True}, "must be a list"),                               # forward everything
    ({"sly_data": ["http_headers"]}, None, "names"),                            # allow.sly_data also forwards
    ({"to_upstream": {"sly_data": ["x"]}}, None, "names"),                      # R1.3: returned to callers
    ({"to_downstream": {"sly_data": {"x": True}}}, None, "must be a list"),
    ({"to_downstream": True}, None, "must be an object"),
])
def test_private_context_policy_rejects_forwarding_and_merging(tmp_path, front_allow, second_allow, expected):
    result = _validate(tmp_path, _two_agents(front_allow, second_allow))
    assert not result["allOk"]
    assert any(expected in e for e in result["profile"]), result["profile"]
