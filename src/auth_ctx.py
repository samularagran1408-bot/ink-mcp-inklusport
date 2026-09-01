"""Authorization del request MCP (contextvar) para reenviarlo a Users/Sports.

Se usa un ASGI puro: BaseHTTPMiddleware de Starlette rompe el streaming
de Streamable HTTP y puede no copiar el contextvar a las tools.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Optional

_authorization: ContextVar[Optional[str]] = ContextVar("mcp_authorization", default=None)


def set_authorization(value: Optional[str]) -> Token:
    """Guarda el JWT del request actual y lo normaliza a 'Bearer …'.

    Devuelve un Token de contextvar para restaurar el valor anterior al terminar.
    """
    header = (value or "").strip() or None
    if header and not header.lower().startswith("bearer "):
        header = f"Bearer {header}"
    return _authorization.set(header)


def reset_authorization(token: Token) -> None:
    """Restaura el Authorization previo (o lo limpia) al salir del request."""
    _authorization.reset(token)


def get_authorization() -> Optional[str]:
    """Lee el JWT capturado en este request MCP, o None si no hubo header."""
    return _authorization.get()


class AuthCaptureMiddleware:
    """Copia el header Authorization del MCP hacia las tools HTTP."""

    def __init__(self, app):
        """Envuelve la app ASGI (SSE o Streamable HTTP) para interceptar headers."""
        self.app = app

    async def __call__(self, scope, receive, send):
        """Captura Authorization, ejecuta la app y limpia el contextvar al final."""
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
