"""Authorization del request MCP (contextvar) para reenviarlo a Users/Sports.

Se usa un ASGI puro: BaseHTTPMiddleware de Starlette rompe el streaming
de Streamable HTTP y puede no copiar el contextvar a las tools.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Optional

_authorization: ContextVar[Optional[str]] = ContextVar("mcp_authorization", default=None)


def set_authorization(value: Optional[str]) -> Token:
    header = (value or "").strip() or None
    if header and not header.lower().startswith("bearer "):
        header = f"Bearer {header}"
    return _authorization.set(header)


def reset_authorization(token: Token) -> None:
    _authorization.reset(token)


def get_authorization() -> Optional[str]:
    return _authorization.get()


class AuthCaptureMiddleware:
    """Copia el header Authorization del MCP hacia las tools HTTP."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        auth = None
        for key, value in scope.get("headers") or []:
            if key == b"authorization":
                auth = value.decode("latin-1")
                break
        token = set_authorization(auth)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_authorization(token)
