"""Cliente HTTP hacia los microservicios de Inklusport.

Las tools MCP no tocan bases de datos: llaman endpoints REST.
Si hay Authorization en el request MCP, se reenvía (JWT del usuario).
"""

from __future__ import annotations

import sys
from typing import Any, Optional

import httpx

from auth_ctx import get_authorization

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

TIMEOUT_SEGUNDOS = 15.0


def _headers() -> Optional[dict[str, str]]:
    """Arma el header Authorization si el request MCP trajo un JWT.

    Sin token devuelve None para no enviar Authorization vacío a Users/Sports.
    """
    auth = get_authorization()
    if not auth:
        return None
    return {"Authorization": auth}


def request_json(
    method: str,
    base_url: str,
    path: str,
    params: Optional[dict[str, Any]] = None,
    json_body: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Llama un microservicio REST y siempre devuelve un dict con success/via.

    Nunca lanza: si el servicio está caído, el HTTP no es 2xx o el cuerpo no
    es JSON, encapsula el fallo para que la tool MCP pueda explicarlo al usuario.
    """
    url = f"{base_url.rstrip('/')}{path}"
    verbo = method.upper()
    headers = _headers()
    print(f" [HTTP] {verbo} {url} params={params or {}} body={json_body or {}} auth={bool(headers)}")
    try:
        with httpx.Client(timeout=TIMEOUT_SEGUNDOS) as client:
            respuesta = client.request(
                verbo,
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
    except httpx.ConnectError as exc:
        return {
            "success": False,
            "via": "mcp",
            "url": url,
            "error": (
                "Microservicio no alcanzable. ¿Está levantado Users (3002) "
                f"o Sports (3003)? Detalle: {exc}"
            ),
        }
    except Exception as exc:
        return {
            "success": False,
            "via": "mcp",
            "url": url,
            "error": f"{type(exc).__name__}: {exc}",
        }

    if respuesta.status_code >= 300:
        detalle: Any
        try:
            detalle = respuesta.json()
        except Exception:
            detalle = (respuesta.text or "")[:400]
        return {
            "success": False,
            "via": "mcp",
            "url": url,
            "http": respuesta.status_code,
            "error": detalle,
        }

    if respuesta.status_code == 204 or not (respuesta.text or "").strip():
        datos: Any = None
    else:
        try:
            datos = respuesta.json()
        except Exception:
            datos = {"raw": respuesta.text[:400]}

    return {
        "success": True,
        "via": "mcp",
        "url": url,
        "http": respuesta.status_code,
        "data": datos,
    }


def get_json(
    base_url: str,
    path: str,
    params: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Consulta un recurso (GET) y devuelve el JSON envuelto en success/via."""
    return request_json("GET", base_url, path, params=params)


def post_json(base_url: str, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
    """Crea o dispara una acción (POST) en el microservicio indicado."""
    return request_json("POST", base_url, path, json_body=json_body)


def put_json(base_url: str, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
    """Reemplaza un recurso (PUT) y normaliza la respuesta."""
    return request_json("PUT", base_url, path, json_body=json_body)


def patch_json(base_url: str, path: str, json_body: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Aplica un cambio parcial (PATCH), por ejemplo activar o desactivar."""
    return request_json("PATCH", base_url, path, json_body=json_body)


def delete_json(base_url: str, path: str) -> dict[str, Any]:
    """Elimina un recurso (DELETE) y devuelve success/via aunque el cuerpo esté vacío."""
    return request_json("DELETE", base_url, path)
