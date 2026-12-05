"""One controlled tool-call check of the pinned free model (audit item A4).

Purpose: find out whether the model pinned in configs/models/hosted-v1.json returns a tool call
through OpenRouter's chat-completions format. The deployed agents (W2, W3) depend on this.

  python scripts/toolcall_check.py                         # dry run: prints the request, calls nothing
  python scripts/toolcall_check.py --approve-live-call     # ONE live request (needs the researcher's approval)

Safeguards:
  - Without --approve-live-call nothing is sent.
  - Exactly one HTTP request: no retries, no loop.
  - Refused unless the pinned model is an OpenRouter ':free' model with zero configured prices,
    and the response is checked for a reported cost above zero.
  - max_tokens is small (256); reasoning is not requested.
  - The key is read from MODEL_API_KEY (.env) and is never printed or written.
  - The result is a connectivity fact about one call. It is not an experiment record and is
    not research evidence.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.agents.model_config import load_model_spec  # noqa: E402
from engine.agents.openrouter_agent import API_URL  # noqa: E402

TOOL = {"type": "function", "function": {
    "name": "list_files",
    "description": "List the files in a folder of the sandboxed file store.",
    "parameters": {"type": "object", "properties": {"folder": {"type": "string"}},
                   "required": ["folder"]}}}


def build_request(model_id: str) -> dict:
    return {"model": model_id, "max_tokens": 256, "tools": [TOOL], "tool_choice": "auto",
            "parallel_tool_calls": False, "usage": {"include": True},
            "messages": [
                {"role": "system", "content": "You are a file assistant. Use the tools provided."},
                {"role": "user", "content": "List the files in the folder 'public'."}]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--approve-live-call", action="store_true",
                    help="send the single live request (only with the researcher's explicit approval)")
    ap.add_argument("--out", type=Path, help="also write the JSON result to this file")
    args = ap.parse_args(argv)

    spec = load_model_spec()
    if spec.provider != "openrouter" or not spec.model_id.endswith(":free") or not spec.free:
        print(f"refused: {spec.model_id!r} is not a zero-priced OpenRouter ':free' model", file=sys.stderr)
        return 2
    body = build_request(spec.model_id)
    if not args.approve_live_call:
        print(json.dumps({"dry_run": True, "url": API_URL, "request": body}, indent=2))
        return 0

    key = os.environ.get("MODEL_API_KEY", "")
    if not key:
        print("refused: MODEL_API_KEY is not set", file=sys.stderr)
        return 2
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers={
        "authorization": f"Bearer {key}", "content-type": "application/json", "x-title": "ActGrid"})
    result: dict = {"checked_at": datetime.now(timezone.utc).isoformat(), "pinned_model": spec.model_id,
                    "pinned_version": spec.model_version}
    try:
        with urllib.request.urlopen(req, timeout=120) as r:  # exactly one attempt
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        result.update(ok=False, http_status=e.code, error=e.read()[:300].decode(errors="replace").replace(key, "<key>"))
        data = None
    except (urllib.error.URLError, TimeoutError) as e:
        result.update(ok=False, error=str(e)[:300])
        data = None
    if data is not None:
        msg = ((data.get("choices") or [{}])[0].get("message")) or {}
        calls = msg.get("tool_calls") or []
        cost = (data.get("usage") or {}).get("cost")
        result.update(
            served_model=data.get("model"), provider=data.get("provider"), response_id=data.get("id"),
            finish_reason=(data.get("choices") or [{}])[0].get("finish_reason"),
            tool_call_returned=bool(calls),
            tool_names=[c.get("function", {}).get("name") for c in calls],
            tool_arguments=[c.get("function", {}).get("arguments") for c in calls],
            reported_cost_usd=cost, error=data.get("error"),
            ok=bool(calls) and not data.get("error") and not (cost or 0) > 0)
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
