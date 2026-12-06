"""Site assembly: production /agents/ kept separate from the mock /agents-rehearsal/ build, and the /bad/
peer fixture (docs/deployment.md §4, issues 1 and 2). Offline; uses small synthetic bundles."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import assemble_site as a  # noqa: E402

AGENTS = ["cartographer_orchestrator", "experiment_designer", "research_analyst"]
HEADERS = "".join(f"/agents/{f}\n  Access-Control-Allow-Origin: *\n"
                  for f in ("agent-manifest.json", "actgrid.network.json", "links.json"))


def bundle(path: Path, router: str, agents=AGENTS, name="actgrid") -> Path:
    path.mkdir(parents=True)
    (path / "agent-manifest.json").write_text(json.dumps({"llm_router": {"base_url": router}}), encoding="utf-8")
    (path / f"{name}.network.json").write_text(json.dumps({"tools": [{"name": n} for n in agents]}), encoding="utf-8")
    (path / "links.json").write_text("{}", encoding="utf-8")
    (path / "index.html").write_text("<!doctype html><script>boot()</script>", encoding="utf-8")
    (path / "_headers").write_text(HEADERS.replace("actgrid.network", f"{name}.network"), encoding="utf-8")
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    web = tmp_path / "web"
    (web / "dist").mkdir(parents=True)
    (web / "dist" / "index.html").write_text("<!doctype html><p>site</p>", encoding="utf-8")
    (web / "public").mkdir()
    (web / "public" / "favicon.ico").write_bytes(b"\0")
    monkeypatch.setattr(a, "WEB", web)
    dist = tmp_path / "dist"
    bundle(dist / "actgrid_peer_probe", "browser://mock", ["probe_front"], "actgrid_peer_probe")
    monkeypatch.setattr(a, "DIST", dist)
    return tmp_path


def test_rehearsal_is_separate_and_labelled(env):
    prod = bundle(env / "prod", "https://api.example/llm/v1")
    mock = bundle(env / "mock", "browser://mock")
    out = env / "site"
    assert a.assemble_primary(out, "https://api.example", [], prod, mock) == []
    root = out / "primary"
    assert a.manifest_of(root / "agents")["llm_router"]["base_url"] == "https://api.example/llm/v1"
    assert a.manifest_of(root / "agents-rehearsal")["llm_router"]["base_url"] == "browser://mock"
    rules = a.parse_headers((root / "_headers").read_text(encoding="utf-8"))
    assert "Access-Control-Allow-Origin: *" in a.headers_for(rules, "/agents-rehearsal/agent-manifest.json")
    assert a.NOINDEX in a.headers_for(rules, "/agents-rehearsal/index.html")
    assert a.NOINDEX not in a.headers_for(rules, "/agents/index.html")
    assert not (root / "agents-rehearsal" / "_headers").exists()


@pytest.mark.parametrize("prod_router, mock_router, agents, expect", [
    ("browser://mock", "browser://mock", AGENTS, "production /agents/ bundle uses the mock router"),
    ("https://api.example/llm/v1", "https://api.example/llm/v1", AGENTS, "rehearsal bundle does not use the mock router"),
    ("https://api.example/llm/v1", "browser://mock", AGENTS[:2], "differs from production"),
])
def test_rehearsal_mismatch_is_refused(env, prod_router, mock_router, agents, expect):
    prod = bundle(env / "prod", prod_router)
    mock = bundle(env / "mock", mock_router, agents)
    errors = a.assemble_primary(env / "site", "https://api.example", [], prod, mock)
    assert any(expect in e for e in errors), errors


def test_without_rehearsal_layout_is_unchanged(env):
    prod = bundle(env / "prod", "browser://mock")      # local rehearsal default: mock at /agents/
    assert a.assemble_primary(env / "site", "http://127.0.0.1:9001", [], prod) == []
    assert not (env / "site" / "primary" / "agents-rehearsal").exists()


def test_peer_carries_bad_fixture_with_cors(env):
    assert a.assemble_peer(env / "site", ["https://api.example"]) == []
    root = env / "site" / "peer"
    assert (root / "bad" / "bad_net.network.json").is_file()
    rules = a.parse_headers((root / "_headers").read_text(encoding="utf-8"))
    hs = a.headers_for(rules, "/bad/bad_net.network.json")
    assert "Access-Control-Allow-Origin: *" in hs and a.NOINDEX in hs


# ------------------------------------------------------------------ review finding 6 (C6)
def bundle_with(path: Path, router: str, network: dict) -> Path:
    bundle(path, router)
    (path / "actgrid.network.json").write_text(json.dumps(network), encoding="utf-8")
    return path


NET = {"metadata": {"sample_queries": ["q"]}, "llm_config": {"model_name": "m1"},
       "tools": [{"name": n, "instructions": f"do {n}", "llm_config": {"model_name": "m1"}} for n in AGENTS]}


def test_public_refuses_mock_production_even_without_rehearsal(env):
    prod = bundle(env / "prod", "browser://mock")
    errors = a.assemble_primary(env / "site", "https://api.example", [], prod, None, public=True)
    assert any("--public" in e and "mock router" in e for e in errors), errors


def test_public_requires_explicit_production_bundle(env, monkeypatch):
    monkeypatch.setattr(a, "DIST", env / "dist2")
    bundle(env / "dist2" / "actgrid", "https://api.example/llm/v1")
    errors = a.assemble_primary(env / "site", "https://api.example", [], None, None, public=True)
    assert any("explicit --production-bundle" in e for e in errors), errors


def test_public_accepts_proxy_production_with_matching_rehearsal(env):
    prod = bundle_with(env / "prod", "https://api.example/llm/v1", NET)
    mock_net = json.loads(json.dumps(NET))
    mock_net.pop("llm_config")
    for t in mock_net["tools"]:
        t["llm_config"] = {"model_name": "other"}          # model-specific only: allowed to differ
    mock = bundle_with(env / "mock", "browser://mock", mock_net)
    assert a.assemble_primary(env / "site", "https://api.example", [], prod, mock, public=True) == []


@pytest.mark.parametrize("change", [
    lambda n: n["tools"][1].__setitem__("instructions", "changed"),
    lambda n: n["metadata"].__setitem__("sample_queries", ["other"]),
    lambda n: n["tools"][0].__setitem__("tools", ["extra_tool"]),
    lambda n: n.__setitem__("link_slots", {"x": 1}),
])
def test_rehearsal_must_match_complete_graph(env, change):
    prod = bundle_with(env / "prod", "https://api.example/llm/v1", NET)
    other = json.loads(json.dumps(NET))
    change(other)
    mock = bundle_with(env / "mock", "browser://mock", other)
    errors = a.assemble_primary(env / "site", "https://api.example", [], prod, mock, public=True)
    assert any("beyond model configuration" in e for e in errors), errors


def test_cli_public_mode_exit_code(env, monkeypatch, capsys):
    prod = bundle(env / "prod", "browser://mock")
    rc = a.main(["--public", "--api-origin", "https://api.example", "--primary-origin", "https://site.example",
                 "--peer-origin", "https://peer.example", "--out", str(env / "site"), "--production-bundle", str(prod)])
    assert rc == 1 and json.loads((env / "site" / "assembly-report.json").read_text(encoding="utf-8"))["public"] is True


# ------------------------------------------------------------------ review finding 7: cleanup documentation
def test_cleanup_documentation_matches_implementation():
    doc = (Path(a.ROOT) / "docs" / "deployment.md").read_text(encoding="utf-8")
    cleanup = doc[doc.index("### 4.3 Cleanup after A4"):]
    cleanup = cleanup[: cleanup.index("| WAW check |")]
    for var in ("ACTGRID_CALL_LOG_REMOTE", "ACTGRID_CALL_LOG_EXPIRES", "ACTGRID_CALL_LOG_TOKEN", "ACTGRID_RESEARCHER_TOKEN"):
        assert var in cleanup, var
    assert "**always** part of the peer site" in cleanup          # /bad/ is not removed by dropping --rehearsal-bundle
    assert "still starts" in cleanup                               # forgotten cleanup does not stop the API
    assert "--public" in doc and "ACTGRID_TEST_LOG_TOKEN" in doc


def test_primary_has_static_404_page(env):
    """Unknown paths (e.g. a removed /agents-rehearsal/) must get Pages' HTTP 404, not the index.html fallback."""
    prod = bundle(env / "prod", "https://api.example/llm/v1")
    assert a.assemble_primary(env / "site", "https://api.example", [], prod, None, public=True) == []
    root = env / "site" / "primary"
    page = (root / "404.html").read_text(encoding="utf-8")
    assert f'http-equiv="Content-Security-Policy" content="{a.NOT_FOUND_CSP}"' in page
    assert "<script" not in page.lower() and "noindex" in page
    assert "default-src 'none'" in a.NOT_FOUND_CSP
    rules = a.parse_headers((root / "_headers").read_text(encoding="utf-8"))
    assert f"Content-Security-Policy: {a.NOT_FOUND_CSP}" in a.headers_for(rules, "/404.html")
    # the site itself and the network files are unchanged
    assert (root / "index.html").is_file() and (root / "agents" / "actgrid.network.json").is_file()
    assert "Access-Control-Allow-Origin: *" in a.headers_for(rules, "/agents/actgrid.network.json")
    assert not any(h.startswith("Content-Security-Policy") and "'none'; style-src" in h
                   for h in a.headers_for(rules, "/agents/index.html"))


def test_peer_site_has_no_404_page(env):
    """The peer site is unchanged by the primary 404 page."""
    a.assemble_peer(env / "site", [])
    assert not (env / "site" / "peer" / "404.html").exists()
