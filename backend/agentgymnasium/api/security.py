"""Keep the local API local.

The server has no sign-in, so a web page the user happens to visit must not be able to use it:
a page can point its own hostname at 127.0.0.1 (DNS rebinding), or send requests to localhost.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from agentgymnasium.core.env import env

_LOCAL = frozenset({"localhost", "127.0.0.1", "::1"})
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def allowed_hosts() -> frozenset[str]:
    """Loopback names, plus ``AGENTGYMNASIUM_ALLOWED_HOSTS`` (comma separated, ``*`` for any)."""
    extra = env("ALLOWED_HOSTS", "") or ""
    return _LOCAL | {name.strip().lower() for name in extra.split(",") if name.strip()}


def _refusal(scope: Scope) -> str | None:
    allowed = allowed_hosts()
    if "*" in allowed:
        return None
    headers = {key.lower(): value.decode("latin-1") for key, value in scope["headers"]}
    try:
        host = urlsplit(f"//{headers.get(b'host', '')}").hostname or ""
        if host not in allowed:
            return f"unknown host '{host}'"
        origin = headers.get(b"origin")
        changes_state = scope["type"] == "websocket" or scope["method"] not in _SAFE_METHODS
        if origin and changes_state and (urlsplit(origin).hostname or "") not in allowed:
            return "cross-origin request"
    except ValueError:
        return "malformed host or origin"
    return None


class LocalOnly:
    """Refuse requests addressed to another host name, or sent by another site."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        reason = _refusal(scope) if scope["type"] in ("http", "websocket") else None
        if reason is None:
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            response = PlainTextResponse(
                f"Refused: {reason}. To serve other names, set AGENTGYMNASIUM_ALLOWED_HOSTS.\n",
                status_code=403,
            )
            await response(scope, receive, send)
