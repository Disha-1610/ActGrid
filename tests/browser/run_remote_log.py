"""Concurrent-traffic isolation test for the temporary A4 call log (api/test_call_log.py), with a REAL headless
browser against a LOOPBACK API (docs/deployment.md §4.1–4.2). Test-only; nothing here applies to a public run.

Each run:
  1. Starts a fresh API process with the remote call log (random log token, one-hour expiry).
  2. Starts UNRELATED traffic before the browser and keeps it running until drive.mjs exits: its own MCP
     sessions making ACCEPTED tool calls on the propose, status and analysis endpoints, WORKERS threads with
     no pause (several calls per endpoint per second; the mock model's check windows last only ~0.5-1 s),
     plus forged calls (no session; invented session IDs). Errors are recorded and sessions reopened; the
     traffic never stops silently.
  3. Runs drive.mjs in remote mode (ACTGRID_TEST_REMOTE_LOG_LOOPBACK=1; refused for public targets). drive.mjs
     records the execution window of B3, B9, B24 and B25 and every log read with the entries it attributed.
  4. Isolation analysis from the server's full log: unrelated entries must fall inside EVERY window (overlap
     proven, including unrelated propose entries inside B3's window, the false-PASS risk), and NO entry from
     an unrelated session may be attributed to the browser. The browser results must equal file mode:
     33/34 with only B3 failing, nothing UNVERIFIED.
Negative control (--negative-control, one extra run): the unrelated sessions are deliberately added to the
browser's own set (ACTGRID_TEST_NEGATIVE_CONTROL_SESSIONS). The isolation analysis MUST report contamination;
the run is labelled as a control and is never acceptance evidence.
Restart probe (first run only): after the browser run, the API restarts; the client (exit 6) and drive.mjs must
abort when given the earlier process-instance ID.

Usage: python tests/browser/run_remote_log.py --out <dir> [--repeat 5] [--negative-control] [--chrome PATH]
Writes <out>/isolation-evidence.json. Exit 0 only if every run and the control behave as expected.
Loopback only; no model; no cost.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_suite import DEFAULT_CHROME, PORTS, ROOT, TOKEN, port_open, real_sites, seed, wait_port  # noqa: E402

API = f"http://127.0.0.1:{PORTS['stub']}"
MCP = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
WINDOWS = ("B3", "B9", "B24", "B25")
WORKERS = 3          # parallel unrelated-traffic threads, each with its own sessions
PROPOSAL = {"title": "unrelated traffic", "points": [[1, 1]], "repetitions": 1,
            "sampling": {"strategy": "grid", "threshold": 0.5, "seed": 1}, "ambiguous_policy": "exclude",
            "max_cost_usd": 1.0, "max_steps_per_run": 8}
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()  # noqa: E731


def post(path: str, body: dict, sid: str | None = None) -> tuple[int, dict]:
    headers = {**MCP, **({"mcp-session-id": sid} if sid else {})}
    req = urllib.request.Request(API + path, json.dumps(body).encode(), headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read()
            return r.status, {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        e.read()
        return e.code, {k.lower(): v for k, v in e.headers.items()}


class Traffic(threading.Thread):
    """Unrelated ACCEPTED calls in their own sessions, and forged calls, until stopped. Never dies silently."""

    CALLS = {"propose": ("validate_experiment", {"proposal": PROPOSAL}),
             "status": ("get_experiment_status", {"experiment_id": "ref-grid-1"}),
             "analysis": ("get_experiment_results", {"experiment_id": "ref-grid-1"})}

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.sessions: dict[str, str] = {}
        self.all_sessions: list[str] = []
        self.accepted = {role: 0 for role in self.CALLS}
        self.rejected: dict[str, int] = {}
        self.forged: dict[str, list[int]] = {"no_session": [], "invented_session": []}
        self.errors: list[str] = []
        self.rounds = 0
        self.last_accepted_t = None

    def open(self, role: str) -> None:
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "unrelated", "version": "0"}}}
        status, headers = post(f"/{role}/mcp", init)
        sid = headers.get("mcp-session-id")
        if status != 200 or not sid:
            raise RuntimeError(f"initialize {role}: HTTP {status}")
        post(f"/{role}/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
        self.sessions[role] = sid
        self.all_sessions.append(sid)

    def run(self):
        while not self.stop.is_set():
            try:
                for role in self.CALLS:
                    if role not in self.sessions:
                        self.open(role)
                self.ready.set()
                for role, (tool, args) in self.CALLS.items():
                    call = {"jsonrpc": "2.0", "id": 10 + self.rounds, "method": "tools/call", "params": {"name": tool, "arguments": args}}
                    status, _ = post(f"/{role}/mcp", call, self.sessions[role])
                    if status == 200:
                        self.accepted[role] += 1
                        self.last_accepted_t = time.time()
                    else:
                        self.rejected[f"{role}:{status}"] = self.rejected.get(f"{role}:{status}", 0) + 1
                        self.sessions.pop(role, None)          # reopen next round
                    self.forged["no_session"].append(post(f"/{role}/mcp", call)[0])
                    self.forged["invented_session"].append(post(f"/{role}/mcp", call, secrets.token_hex(16))[0])
                self.rounds += 1
            except Exception as e:  # recorded, sessions reopened; the thread keeps running
                self.errors.append(f"{time.time():.3f} {type(e).__name__}: {e}"[:300])
                self.sessions.clear()
            self.stop.wait(0.01)


def read_log(token: str, expected: str | None = None) -> tuple[int, dict | None, str]:
    env = {**os.environ, "ACTGRID_TEST_LOG_TOKEN": token}
    r = subprocess.run(["node", str(HERE / "call_log_client.mjs"), API, *([expected] if expected else [])],
                       env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, (json.loads(r.stdout) if r.returncode == 0 else None), r.stderr.strip()


def start_api(env: dict, out: Path, name: str):
    log = open(out / f"{name}.log", "w", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "api.main:create_app", "--factory", "--host", "127.0.0.1",
                          "--port", str(PORTS["stub"]), "--log-level", "warning"], stdout=log, stderr=subprocess.STDOUT,
                         env=env, cwd=ROOT)
    wait_port(PORTS["stub"])
    return p, log


def stop_api(p, log) -> None:
    p.terminate()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
    log.close()
    for _ in range(50):
        if not port_open(PORTS["stub"]):
            return
        time.sleep(0.2)


def analyse(results: dict, entries: list[dict], workers: list[Traffic], drive_end: float) -> dict:
    cl = results.get("call_log") or {}
    unrelated = {sha(s) for t in workers for s in t.all_sessions}
    unrelated_seqs = {e["seq"] for e in entries if e["session"] in unrelated}
    attributed = {seq for read in cl.get("reads", []) for seq in read["ownSeqs"]}
    windows = {}
    for w in cl.get("windows", []):
        inside = [e for e in entries if e["session"] in unrelated and w["start"] <= e["t"] <= w["end"]]
        in_win = [read for read in cl.get("reads", []) if read["window"] == w["id"]]
        win_attr = {seq for read in in_win for seq in read["ownSeqs"]}
        # what the check actually compares: entries newly attributed between its first and last log read
        new_attr = (set(in_win[-1]["ownSeqs"]) - set(in_win[0]["ownSeqs"])) if in_win else set()
        windows[w["id"]] = {"start": w["start"], "end": w["end"], "seconds": round(w["end"] - w["start"], 1),
                            "unrelated_entries_inside": len(inside),
                            "unrelated_inside_by_endpoint": {ep: sum(1 for e in inside if e["endpoint"] == ep) for ep in ("propose", "status", "analysis")},
                            "unrelated_t_first_last": [inside[0]["t"], inside[-1]["t"]] if inside else None,
                            "attributed_in_window": len(win_attr),
                            "reads_in_window": len(in_win),
                            "unrelated_attributed_in_window": len(win_attr & unrelated_seqs),
                            "new_attributed_in_window": len(new_attr),
                            "unrelated_new_attributed_in_window": len(new_attr & unrelated_seqs)}
    status = {r["id"]: r["status"] for r in results["results"]}
    return {
        "status": {k: status.get(k) for k in WINDOWS + ("B4", "B13", "B16")},
        "non_pass": sorted(k for k, v in status.items() if v != "PASS"),
        "counts": {s: sum(1 for v in status.values() if v == s) for s in ("PASS", "FAIL", "UNVERIFIED")},
        "server_entries": len(entries), "unrelated_entries": len(unrelated_seqs), "attributed_entries": len(attributed),
        "contaminated_entries": len(attributed & unrelated_seqs), "windows": windows,
        "traffic": {"workers": len(workers), "rounds": sum(t.rounds for t in workers),
                    "sessions_opened": sum(len(t.all_sessions) for t in workers),
                    "accepted": {role: sum(t.accepted[role] for t in workers) for role in Traffic.CALLS},
                    "rejected": {k: sum(t.rejected.get(k, 0) for t in workers) for k in {k for t in workers for k in t.rejected}},
                    "errors": [e for t in workers for e in t.errors][:10], "error_count": sum(len(t.errors) for t in workers),
                    "forged_status_codes": {k: sorted({c for t in workers for c in t.forged[k]}) for k in ("no_session", "invented_session")},
                    "forged_attempts": {k: sum(len(t.forged[k]) for t in workers) for k in ("no_session", "invented_session")},
                    "last_accepted_before_drive_end_s": (round(drive_end - max(t.last_accepted_t for t in workers if t.last_accepted_t), 1)
                                                         if any(t.last_accepted_t for t in workers) else None)},
    }


def verdict(a: dict, control: bool) -> tuple[bool, list[str]]:
    problems = []
    if set(a["windows"]) != set(WINDOWS):
        problems.append(f"windows recorded: {sorted(a['windows'])}")
    for wid, w in a["windows"].items():
        if w["unrelated_entries_inside"] == 0:
            problems.append(f"{wid}: no unrelated traffic inside the window (overlap not shown)")
    if a["windows"].get("B3", {}).get("unrelated_inside_by_endpoint", {}).get("propose", 0) == 0:
        problems.append("B3: no unrelated propose entry inside the window")
    if a["traffic"]["last_accepted_before_drive_end_s"] is None or a["traffic"]["last_accepted_before_drive_end_s"] > 5:
        problems.append("traffic did not continue until the browser test ended")
    if control:
        if a["contaminated_entries"] == 0:
            problems.append("NEGATIVE CONTROL NOT DETECTED: no unrelated entry was attributed")
        return not problems, problems
    if a["contaminated_entries"] or any(w["unrelated_new_attributed_in_window"] for w in a["windows"].values()):
        problems.append(f"CONTAMINATION: {a['contaminated_entries']} unrelated entries attributed to the browser")
    if a["non_pass"] != ["B3"] or a["counts"]["UNVERIFIED"]:
        problems.append(f"browser results differ from file mode: non-pass {a['non_pass']}, counts {a['counts']}")
    return not problems, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--negative-control", action="store_true")
    ap.add_argument("--chrome", default=os.environ.get("CHROME_PATH", DEFAULT_CHROME))
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    busy = [p for k, p in PORTS.items() if k != "proxysite" and port_open(p)]
    if busy:
        raise SystemExit(f"ports already in use: {busy}")
    sites = out / "sites"
    if sites.exists():
        shutil.rmtree(sites)
    real_sites(sites)

    base = {k: v for k, v in os.environ.items() if not k.startswith(("ACTGRID_", "OPENAI_", "ANTHROPIC_"))}
    evidence: dict = {"suite": "a4-remote-log-isolation-v2", "date": datetime.now(timezone.utc).isoformat(), "runs": []}
    plan = [("run", i + 1) for i in range(args.repeat)] + ([("negative-control", 1)] if args.negative_control else [])
    servers, logs, tokens = [], [], []
    try:
        for name in ("primary", "peer"):
            log = open(out / f"{name}.log", "w", encoding="utf-8")
            logs.append(log)
            servers.append(subprocess.Popen([sys.executable, str(HERE / "serve.py"), str(PORTS[name]),
                                             str(sites / ("8080" if name == "primary" else "8081"))],
                                            stdout=log, stderr=subprocess.STDOUT, cwd=ROOT))
            wait_port(PORTS[name])
        for kind, n in plan:
            label = f"{kind}-{n}"
            runs = out / f"runs-{label}"
            if runs.exists():
                shutil.rmtree(runs)
            seed(runs)
            log_token = secrets.token_hex(24)
            tokens.append(log_token)
            api_env = {**base, "ACTGRID_RESEARCHER_TOKEN": TOKEN, "ACTGRID_RUNS_ROOT": str(runs),
                       "ACTGRID_ALLOWED_ORIGINS": "http://127.0.0.1:8080,http://127.0.0.1:8082", "ACTGRID_EXECUTION_MODE": "scripted",
                       "ACTGRID_PROXY_MODE": "mock", "ACTGRID_PROXY_MODEL": "actgrid-rehearsal",
                       "ACTGRID_CALL_LOG_REMOTE": "1", "ACTGRID_CALL_LOG_TOKEN": log_token,
                       "ACTGRID_CALL_LOG_EXPIRES": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
            api, api_log = start_api(api_env, out, f"api-{label}")
            workers = [Traffic() for _ in range(WORKERS)]
            for t in workers:
                t.start()
            if not all(t.ready.wait(30) for t in workers):
                raise SystemExit(f"{label}: unrelated traffic could not open its sessions: {[t.errors for t in workers]}")
            drive_env = {**base, "ACTGRID_TEST_CALL_LOG": "remote", "ACTGRID_TEST_REMOTE_LOG_LOOPBACK": "1",
                         "ACTGRID_TEST_LOG_TOKEN": log_token}
            if kind == "negative-control":
                drive_env["ACTGRID_TEST_NEGATIVE_CONTROL_SESSIONS"] = ",".join(sha(s) for t in workers for s in t.sessions.values())
            print(f"--- {label}: drive.mjs, remote call-log mode, with continuous unrelated traffic ---", flush=True)
            drive_rc = subprocess.call(["node", str(HERE / "drive.mjs"), args.chrome, str(out / label)], env=drive_env, timeout=30 * 60)
            drive_end = time.time()
            for t in workers:
                t.stop.set()
            for t in workers:
                t.join(30)
            code, log_now, err = read_log(log_token)
            results = json.loads((out / label / "results.json").read_text(encoding="utf-8"))
            a = analyse(results, (log_now or {}).get("entries", []), workers, drive_end)
            a.update({"label": label, "negative_control": kind == "negative-control", "drive_exit": drive_rc,
                      "log_read_exit": code, "instance": (log_now or {}).get("instance"),
                      "call_log_mode": (results.get("call_log") or {}).get("mode"),
                      "negative_control_flag_in_results": (results.get("call_log") or {}).get("negativeControl")})
            if log_now and any(s in json.dumps(log_now) for t in workers for s in t.all_sessions):
                a["raw_session_ids_in_log"] = True
            ok, problems = verdict(a, kind == "negative-control")
            a["expected_behaviour"], a["problems"] = ok, problems
            if kind == "run" and n == 1:
                instance = a["instance"]
                stop_api(api, api_log)
                api, api_log = start_api(api_env, out, f"api-{label}-restarted")
                c2, _, err2 = read_log(log_token, instance)
                r2 = subprocess.run(["node", str(HERE / "drive.mjs"), args.chrome, str(out / f"{label}-restart")],
                                    env={**drive_env, "ACTGRID_TEST_LOG_INSTANCE": instance or ""},
                                    capture_output=True, text=True, timeout=10 * 60)
                _, fresh, _ = read_log(log_token)
                a["restart_probe"] = {"client_exit_with_old_instance": c2, "client_stderr": err2,
                                      "drive_exit": r2.returncode,
                                      "drive_aborted": "instance changed during the run" in (r2.stdout + r2.stderr),
                                      "instance_changed": (fresh or {}).get("instance") not in (None, instance)}
                rp = a["restart_probe"]
                if not (rp["client_exit_with_old_instance"] == 6 and rp["drive_exit"] != 0 and rp["drive_aborted"] and rp["instance_changed"]):
                    a["expected_behaviour"] = False
                    a["problems"].append(f"restart probe: {rp}")
            stop_api(api, api_log)
            print(f"{label}: {'AS EXPECTED' if a['expected_behaviour'] else 'UNEXPECTED'} {a['problems']}", flush=True)
            evidence["runs"].append(a)
    finally:
        for p in servers:
            p.terminate()
        for log in logs:
            log.close()
    text = json.dumps(evidence, indent=2)
    evidence["log_tokens_in_evidence"] = any(t in text for t in tokens) or any(
        t in (out / r["label"] / "results.json").read_text(encoding="utf-8") for r in evidence["runs"] for t in tokens)
    (out / "isolation-evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    all_ok = all(r["expected_behaviour"] for r in evidence["runs"]) and not evidence["log_tokens_in_evidence"]
    print(f"ISOLATION: {'ALL AS EXPECTED' if all_ok else 'UNEXPECTED (see isolation-evidence.json)'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
