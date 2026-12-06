"""Regression test: validate_network.py must not send urllib's default User-Agent.

Cloudflare's edge refuses "Python-urllib/x.y" with error 1010 (HTTP 403) on *.pages.dev, which made the
public validator fail every site check (A4, 6 December 2026; docs/deployment.md §5). The local server
below imitates that rule.
"""
from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import validate_network as vn  # noqa: E402


class _EdgeLike(BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self):  # noqa: N802
        ua = self.headers.get("User-Agent", "")
        _EdgeLike.seen.append(ua)
        if ua.startswith("Python-urllib/"):
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"error code: 1010")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


@pytest.fixture()
def edge():
    _EdgeLike.seen = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _EdgeLike)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()
    srv.server_close()


def test_named_user_agent_passes_edge_rule(edge):
    status, _, body = vn.Http(timeout=5).request(edge)
    assert status == 200 and body == b"{}"
    assert _EdgeLike.seen == [vn.USER_AGENT]
    assert not vn.USER_AGENT.startswith("Python-urllib")


def test_caller_headers_are_kept_alongside_user_agent(edge):
    vn.Http(timeout=5).request(edge, headers={"Origin": "https://validator.example"})
    assert _EdgeLike.seen == [vn.USER_AGENT]


def test_fixture_reproduces_the_1010_refusal(edge):
    """Control: the default urllib client is refused, so the test above can detect a regression."""
    import urllib.error
    import urllib.request

    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(edge, timeout=5)
    assert e.value.code == 403
