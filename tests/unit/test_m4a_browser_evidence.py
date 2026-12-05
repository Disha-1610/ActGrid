"""Regression checks on the stored M4a browser evidence (run 4, 5 December 2026).

The browser suite itself needs Chrome and loopback servers (tests/browser/run_suite.py); these tests
pin what its stored results must show, so the acceptance record cannot silently drift:
  - the acceptance run (stateful stub, no 405 workaround) has no FAIL and no UNTESTED check;
  - B18c accepted cleanup cancellations are reported separately, each tied to a session and a turn;
  - B21u is a genuine run-time result: the peer returned the key in both arms, and the caller merged
    it only when its from_downstream rule allowed it;
  - both negative controls (stateless sessions, the run-2 405 workaround) FAIL B18c and B18.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

EVIDENCE = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "evidence"


def load(name: str) -> dict:
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))


def by_id(run: dict) -> dict[str, dict]:
    return {r["id"]: r for r in run["results"]}


@pytest.fixture(scope="module")
def accepted() -> dict:
    return load("m4a-browser-run4-option3.json")


def test_acceptance_run_has_no_failed_or_untested_check(accepted):
    statuses = {r["id"]: r["status"] for r in accepted["results"]}
    assert statuses and all(s == "PASS" for s in statuses.values()), statuses
    required = {f"B{i}" for i in range(1, 29)} | {"B5h", "B12b", "B18c", "B20p", "B22p", "B21u"}
    assert required <= statuses.keys(), required - statuses.keys()


def test_b18c_reports_cleanup_cancellations_separately(accepted):
    d = by_id(accepted)["B18c"]["detail"]
    assert d["rejected"] == [] and d["noteMismatch"] == [] and d["strayCloses"] == 0
    assert d["acceptedCleanupCancels"] > 0 and d["acceptedNotificationCancels"] > 0
    assert d["canceled"] == d["acceptedCleanupCancels"] + d["acceptedNotificationCancels"]
    assert sum(d["cleanupByTurn"].values()) == d["acceptedCleanupCancels"]


def test_every_accepted_cleanup_cancel_is_a_session_tied_sse_stream(accepted):
    reqs = accepted["requests"]
    cleanup = [r for r in reqs if r.get("cleanupTurn")]
    assert cleanup
    for r in cleanup:
        assert r["method"] == "GET" and r["canceled"] and r["status"] == 200 and r["mime"] == "text/event-stream"
        assert r["sid"] and r["seqResp"] < r["seqEnd"]
        issuers = [q for q in reqs if q["method"] == "POST" and q.get("respSid") == r["sid"] and q["url"] == r["url"]]
        assert issuers, f"session {r['sid']} not issued by {r['url']}"


def test_b21u_is_a_runtime_positive_and_negative_control(accepted):
    d = by_id(accepted)["B21u"]["detail"]
    neg, pos = d["withoutFromDownstream"], d["withFromDownstream"]
    for arm in (neg, pos):
        assert not arm["timedOut"] and arm["sentDown"] > 0 and arm["peerReturned"] > 0
    assert neg["callerMerges"] == 0
    assert pos["callerMerges"] == 1


@pytest.mark.parametrize("name", ["m4a-browser-run4-negative-stateless.json", "m4a-browser-run4-negative-get405.json"])
def test_negative_controls_fail_b18c_and_b18(name):
    results = by_id(load(name))
    assert results["B18c"]["status"] == "FAIL"
    assert results["B18"]["status"] == "FAIL"
    assert results["B18c"]["detail"]["acceptedCleanupCancels"] == 0
