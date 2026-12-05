"""A4 harness safety (docs/deployment.md §4.2): the call-log client aborts on any doubt (review finding 2),
and the public R3 write guard in drive_web.mjs (finding 3). Loopback only; needs Node."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BROWSER = ROOT / "tests" / "browser"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="Node not available")
LOG_TOKEN = "L" * 40
INSTANCE = "a" * 32


class Fake(BaseHTTPRequestHandler):
    reply: tuple[int, object] = (200, {})
    seen: list[dict] = []

    def do_GET(self):  # noqa: N802
        Fake.seen.append({"path": self.path, "auth": self.headers.get("Authorization")})
        status, body = Fake.reply
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    Fake.seen = []
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def client(api, *extra, token=LOG_TOKEN):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACTGRID_TEST_")}
    if token is not None:
        env["ACTGRID_TEST_LOG_TOKEN"] = token
    return subprocess.run([NODE, str(BROWSER / "call_log_client.mjs"), api, *extra], env=env,
                          capture_output=True, text=True, timeout=60)


GOOD = {"instance": INSTANCE, "expires": 0, "count": 1,
        "entries": [{"seq": 0, "t": 0, "endpoint": "status", "tool": "get_experiment_status", "session": "f" * 64}]}


def test_reads_log_with_token_from_environment_only(fake):
    Fake.reply = (200, GOOD)
    r = client(fake, INSTANCE)
    assert r.returncode == 0 and json.loads(r.stdout) == {"instance": INSTANCE, "entries": GOOD["entries"]}
    assert Fake.seen[-1]["auth"] == f"Bearer {LOG_TOKEN}" and LOG_TOKEN not in r.stdout + r.stderr


@pytest.mark.parametrize("reply, extra, code", [
    ((401, {"detail": "x"}), (), 3),                     # wrong token
    ((404, {"detail": "x"}), (), 3),                     # expired or off
    ((409, {"detail": "x"}), (), 3),                     # overflow
    ((200, b"not json"), (), 5),                         # unparsable body
    ((200, {"entries": []}), (), 4),                     # no instance
    ((200, {**GOOD, "instance": "b" * 32}), (INSTANCE,), 6),   # restart: instance changed mid-run
])
def test_client_aborts_instead_of_reporting_no_calls(fake, reply, extra, code):
    Fake.reply = reply
    r = client(fake, *extra)
    assert r.returncode == code, (r.returncode, r.stderr)
    assert r.stdout == ""


def test_client_refuses_short_or_missing_token(fake):
    assert client(fake, token=None).returncode == 2
    assert client(fake, token="short").returncode == 2
    assert Fake.seen == []


def test_client_network_failure_aborts():
    assert client("http://127.0.0.1:9").returncode == 5


PUBLIC = {"ACTGRID_TEST_SITE": "https://site.example", "ACTGRID_TEST_PEER": "https://peer.example",
          "ACTGRID_TEST_API": "https://api.example"}


@pytest.mark.parametrize("extra", [{}, {"ACTGRID_TEST_ALLOW_WRITES": "1"},
                                   {"ACTGRID_TEST_ALLOW_WRITES": "1", "ACTGRID_TEST_TOKEN": "short"},
                                   {"ACTGRID_TEST_TOKEN": "t" * 40}])
def test_public_r3_refuses_without_explicit_opt_in_and_token(tmp_path, extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACTGRID_TEST_")}
    env.update(PUBLIC, **extra)
    r = subprocess.run([NODE, str(BROWSER / "drive_web.mjs"), "no-chrome-needed", str(tmp_path / "out")],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "ACTGRID_TEST_ALLOW_WRITES=1" in r.stderr
    assert not (tmp_path / "out").exists()          # refused before Chrome or any request


def test_public_targets_must_be_https():
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACTGRID_TEST_")}
    env.update(PUBLIC, ACTGRID_TEST_API="http://api.example")
    r = subprocess.run([NODE, "--input-type=module", "-e", 'await import("./tests/browser/targets.mjs")'],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "must use https" in r.stderr


# ------------------------------------------------------------------ loopback remote-log override (test-only)
@pytest.mark.parametrize("extra, why", [
    ({**PUBLIC, "ACTGRID_TEST_CALL_LOG": "remote"}, "public targets"),
    ({}, "override without remote mode"),
])
def test_loopback_override_is_refused_outside_loopback_remote_mode(tmp_path, extra, why):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACTGRID_TEST_")}
    env.update(extra, ACTGRID_TEST_REMOTE_LOG_LOOPBACK="1")
    r = subprocess.run([NODE, str(BROWSER / "drive.mjs"), "no-chrome-needed", str(tmp_path / "out")],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "only for loopback targets" in r.stderr, why
    assert not (tmp_path / "out").exists()


def test_expected_instance_must_be_well_formed(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACTGRID_TEST_")}
    env.update(ACTGRID_TEST_LOG_INSTANCE="not-an-id")
    r = subprocess.run([NODE, str(BROWSER / "drive.mjs"), "no-chrome-needed", str(tmp_path / "out")],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "not an instance ID" in r.stderr
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("extra", [
    {**PUBLIC, "ACTGRID_TEST_CALL_LOG": "remote", "ACTGRID_TEST_NEGATIVE_CONTROL_SESSIONS": "a" * 64},   # public
    {"ACTGRID_TEST_NEGATIVE_CONTROL_SESSIONS": "a" * 64},                                                  # no loopback override
    {"ACTGRID_TEST_CALL_LOG": "remote", "ACTGRID_TEST_REMOTE_LOG_LOOPBACK": "1",
     "ACTGRID_TEST_NEGATIVE_CONTROL_SESSIONS": "not-a-hash"},                                             # malformed
])
def test_negative_control_is_loopback_only_and_validated(tmp_path, extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACTGRID_TEST_")}
    env.update(extra)
    r = subprocess.run([NODE, str(BROWSER / "drive.mjs"), "no-chrome-needed", str(tmp_path / "out")],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and ("negative control" in r.stderr or "only for loopback targets" in r.stderr)
    assert not (tmp_path / "out").exists()
