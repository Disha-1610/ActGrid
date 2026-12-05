"""Researcher authentication (implementation plan M4.4.2).

One bearer token, compared in constant time. The token authorises approval, execution, control,
publication and report generation. No agent tool can approve, and the public role MCP endpoints
never accept the token at all (api/mcp_server.py).
"""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request


def is_researcher(authorization: str | None, token: str) -> bool:
    if not authorization or not authorization.startswith("Bearer "):
        return False
    supplied = authorization[len("Bearer "):].strip()
    return hmac.compare_digest(supplied.encode(), token.encode())


def require_researcher(request: Request, authorization: str | None = Header(default=None)) -> str:
    if not is_researcher(authorization, request.app.state.services.settings.researcher_token):
        raise HTTPException(status_code=401, detail="researcher token required",
                            headers={"WWW-Authenticate": "Bearer"})
    return "researcher"


def optional_researcher(request: Request, authorization: str | None = Header(default=None)) -> bool:
    return is_researcher(authorization, request.app.state.services.settings.researcher_token)
