"""
Cliente de prueba del servidor MCP de Inklusport (Streamable HTTP).
Lee HOST/PORT desde .env. Llama las tools de dominio que el servidor
haya registrado (según AGENT_ROLE). Si Users/Sports no están arriba,
las tools responden success=false.
"""

from __future__ import annotations

import asyncio
import os
import sys

from dotenv import load_dotenv
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

load_dotenv()

DEFAULT_HOST = os.getenv("HOST", "127.0.0.1")
DEFAULT_PORT = os.getenv("PORT", "8000")
DEFAULT_URL = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}"

# Llamadas de ejemplo: solo se ejecutan si el servidor expone esa tool.
PRUEBAS = [
    ("listar_eventos", {}),
    ("listar_eventos_disponibles", {}),
    ("consultar_evento", {"event_id": "evento-inexistente"}),
    ("consultar_calendario_eventos", {"from_date": "2099-01-01", "to_date": "2099-01-31"}),
    ("listar_deportes", {}),
    ("listar_discapacidades", {}),
    ("consultar_discapacidad", {"disability_id": 99999}),
    ("listar_rutinas_publicadas", {}),
    ("consultar_roles_por_email", {"email": "admin@inklusport.local"}),
    ("consultar_usuario", {"user_id_o_email": "admin@inklusport.local"}),
    ("consultar_inscripciones", {"user_id": "demo-user"}),
    ("listar_adaptaciones_deporte", {"sport_id": 1}),
    ("listar_rutinas_entrenador", {"trainer_id": "demo-trainer"}),
]


def _texto(resultado) -> str:
    """Extrae el texto de la respuesta de una tool MCP para imprimirlo."""
    if resultado.content:
        return resultado.content[0].text
    return str(resultado)


async def run_client_tests(base_url: str = DEFAULT_URL) -> bool:
    """Handshake, listado de tools y llamadas de prueba."""
    mcp_endpoint = f"{base_url.rstrip('/')}/mcp"
    print(f"\n Conectando al servidor MCP en {mcp_endpoint}...")

    try:
        async with streamable_http_client(mcp_endpoint) as streams:
            read_stream, write_stream = streams[0], streams[1]
            async with ClientSession(read_stream, write_stream) as session:
                print(" Realizando handshake de inicialización...")
                init_result = await session.initialize()
                print(
                    " Inicializado: "
                    f"Servidor={init_result.server_info.name} "
                    f"(v{init_result.server_info.version})"
                )

                print("\n Listando herramientas disponibles...")
                tools_response = await session.list_tools()
                nombres = [t.name for t in tools_response.tools]
                print(f" Total de herramientas: {len(tools_response.tools)}")
                for tool in tools_response.tools:
                    print(f"  - 🔧 {tool.name}: {tool.description}")

                print("\n  Probando tools Inklusport (HTTP a Users/Sports)...")
                numero = 0
                for nombre, args in PRUEBAS:
                    if nombre not in nombres:
                        continue
                    numero += 1
                    print(f"\n{numero}️⃣  Probando '{nombre}' {args or ''}...")
                    resultado = await session.call_tool(nombre, args)
                    print(f"   Resultado: {_texto(resultado)[:800]}")

                print("\n Pruebas del cliente MCP finalizadas.")
                print(
                    "   Si muestran 'no alcanzable', levanta users-service (3002) "
                    "y sports-service (3003)."
                )
                return True

    except Exception as exc:
        print(f"\n Error durante las pruebas: {exc}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        return False


def main() -> None:
    """Arranca las pruebas contra la URL del .env o la pasada por argumento."""
    server_url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    success = asyncio.run(run_client_tests(server_url))
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
