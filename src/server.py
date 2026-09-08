"""
Servidor MCP de Inklusport (transporte HTTP / SSE / stdio).

Misma estructura que el ejemplo de clase (MCPServer + @server.tool).
Las tools de dominio NO tocan la BD: consultan ink-ms-users e ink-ms-sports
por HTTP. AGENT_ROLE filtra las tools de cada agente (usuario, entrenador,
organizador, admin). Con AGENT_ROLE=all se registran todas.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Optional

from dotenv import load_dotenv
from mcp.server import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

import admin_tools
from auth_ctx import AuthCaptureMiddleware, get_authorization
from ms_client import delete_json, get_json, patch_json, post_json, put_json

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

load_dotenv()

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
TRANSPORT = os.getenv("TRANSPORT", "sse").lower().strip()
AGENT_ROLE = os.getenv("AGENT_ROLE", "all").lower().strip()
USERS_SERVICE_URL = os.getenv("USERS_SERVICE_URL", "http://localhost:3002")
SPORTS_SERVICE_URL = os.getenv("SPORTS_SERVICE_URL", "http://localhost:3003")
REPORTS_SERVICE_URL = os.getenv("REPORTS_SERVICE_URL", "http://localhost:3006")

ROLES_VALIDOS = {"usuario", "entrenador", "organizador", "admin", "all"}

TOOLS_GESTION_USUARIOS = [
    "bloquear_usuario",
    "desactivar_usuario",
    "activar_usuario",
    "eliminar_usuario",
    "asignar_rol",
    "reemplazar_roles",
    "listar_roles",
    "consultar_auditoria",
    "contar_usuarios",
    "exportar_pdf_auditoria",
]
TOOLS_REPORTES = [
    "consultar_dashboard",
    "exportar_pdf_dashboard",
]
TOOLS_DEPORTES_ESCRITURA = [
    "editar_deporte",
    "eliminar_deporte",
]
TOOLS_ADAPTACIONES_ESCRITURA = [
    "registrar_adaptacion",
    "editar_adaptacion",
    "eliminar_adaptacion",
]

# Catálogo: qué tools ve cada rol (all = unión).
TOOLS_POR_ROL: dict[str, list[str]] = {
    "usuario": [
        "listar_eventos",
        "listar_eventos_disponibles",
        "consultar_evento",
        "consultar_calendario_eventos",
        "listar_deportes",
        "consultar_usuario",
        "consultar_inscripciones",
        "inscribirse_evento",
        "cancelar_inscripcion",
        "listar_adaptaciones_deporte",
    ],
    "entrenador": [
        "listar_eventos",
        "listar_eventos_disponibles",
        "consultar_evento",
        "consultar_calendario_eventos",
        "listar_deportes",
        "consultar_usuario",
        "consultar_inscripciones",
        "inscribirse_evento",
        "cancelar_inscripcion",
        "listar_rutinas_publicadas",
        "listar_adaptaciones_deporte",
        "listar_rutinas_entrenador",
        "crear_deporte",
        "crear_rutina",
        "publicar_rutina",
        "listar_discapacidades",
        "consultar_discapacidad",
        "registrar_discapacidad",
        "editar_discapacidad",
        "desactivar_discapacidad",
        "reactivar_discapacidad",
        *TOOLS_DEPORTES_ESCRITURA,
        *TOOLS_ADAPTACIONES_ESCRITURA,
    ],
    "organizador": [
        "listar_eventos",
        "listar_eventos_disponibles",
        "consultar_evento",
        "crear_evento",
        "editar_evento",
        "cancelar_evento",
        "consultar_calendario_eventos",
        "listar_deportes",
        "listar_discapacidades",
        "consultar_discapacidad",
        "consultar_inscripciones",
        "inscribirse_evento",
        "cancelar_inscripcion",
        "listar_adaptaciones_deporte",
        *TOOLS_ADAPTACIONES_ESCRITURA,
        *TOOLS_REPORTES,
    ],
    "admin": [
        "listar_eventos",
        "listar_eventos_disponibles",
        "consultar_evento",
        "crear_evento",
        "editar_evento",
        "cancelar_evento",
        "consultar_calendario_eventos",
        "inscribirse_evento",
        "cancelar_inscripcion",
        "listar_deportes",
        "consultar_usuario",
        "consultar_roles_por_email",
        "listar_usuarios",
        "buscar_usuarios",
        "listar_discapacidades",
        "consultar_discapacidad",
        "registrar_discapacidad",
        "editar_discapacidad",
        "desactivar_discapacidad",
        "reactivar_discapacidad",
        "listar_rutinas_publicadas",
        "listar_adaptaciones_deporte",
        "listar_rutinas_entrenador",
        "crear_deporte",
        "crear_rutina",
        "publicar_rutina",
        "consultar_inscripciones",
        *TOOLS_GESTION_USUARIOS,
        *TOOLS_REPORTES,
        *TOOLS_DEPORTES_ESCRITURA,
        *TOOLS_ADAPTACIONES_ESCRITURA,
    ],
    "all": [
        "listar_eventos",
        "listar_eventos_disponibles",
        "consultar_evento",
        "crear_evento",
        "editar_evento",
        "cancelar_evento",
        "consultar_calendario_eventos",
        "inscribirse_evento",
        "cancelar_inscripcion",
        "listar_deportes",
        "consultar_usuario",
        "consultar_inscripciones",
        "consultar_roles_por_email",
        "listar_usuarios",
        "buscar_usuarios",
        "listar_rutinas_publicadas",
        "listar_adaptaciones_deporte",
        "listar_rutinas_entrenador",
        "crear_deporte",
        "crear_rutina",
        "publicar_rutina",
        "listar_discapacidades",
        "consultar_discapacidad",
        "registrar_discapacidad",
        "editar_discapacidad",
        "desactivar_discapacidad",
        "reactivar_discapacidad",
        *TOOLS_GESTION_USUARIOS,
        *TOOLS_REPORTES,
        *TOOLS_DEPORTES_ESCRITURA,
        *TOOLS_ADAPTACIONES_ESCRITURA,
    ],
}


def _activa(nombre: str) -> bool:
    """Indica si la tool `nombre` debe registrarse según AGENT_ROLE.

    Un rol desconocido se trata como 'all' para no dejar el servidor vacío.
    """
    rol = AGENT_ROLE if AGENT_ROLE in ROLES_VALIDOS else "all"
    return nombre in TOOLS_POR_ROL[rol]


def _texto(valor: Optional[str]) -> str:
    """Quita espacios; None o vacío quedan como cadena vacía."""
    return (valor or "").strip()


def _dificultad_deporte(valor: Optional[str]) -> str:
    """Normaliza a bajo | medio | alto (enum de ink-ms-sports)."""
    n = _texto(valor).lower()
    if n in {"bajo", "baja", "principiante", "beginner", "easy", "low"}:
        return "bajo"
    if n in {"alto", "alta", "avanzado", "advanced", "hard", "high"}:
        return "alto"
    return "medio"


def create_server() -> MCPServer:
    """Crea el servidor MCP y registra solo las tools permitidas por AGENT_ROLE.

    También monta el recurso system://status y el GET / informativo.
    """
    rol = AGENT_ROLE if AGENT_ROLE in ROLES_VALIDOS else "all"
    server = MCPServer(
        name="InklusportMcpServer",
        version="1.0.0",
        description=(
            "Servidor MCP de Inklusport: consultas y gestión de Users y Sports, "
            f"filtradas por rol de agente ({rol})."
        ),
        instructions=(
            "Usa las herramientas para consultar o gestionar datos reales de "
            "Inklusport (usuarios, roles, reportes PDF, discapacidades, "
            "adaptaciones, deportes, eventos y calendario). Un admin SÍ puede "
            "bloquear, activar, eliminar usuarios, asignar roles y exportar PDF "
            "(dashboard o logs de auditoría): usa esas tools, no redirijas al "
            "panel ni a soporte. Si piden usuarios inactivos, listar_usuarios "
            "con solo_inactivos=true. No inventes usuarios, eventos, fechas ni "
            "cupos. Si una tool devuelve success=false, explica el error."
        ),
    )
    admin_tools.configure(USERS_SERVICE_URL, SPORTS_SERVICE_URL, REPORTS_SERVICE_URL)
    admin_tools.register(server, _activa)

    # Tools Inklusport → HTTP a microservicios
    if _activa("listar_eventos"):

        @server.tool(
            name="listar_eventos",
            description=(
                "Lista todos los eventos deportivos de Inklusport "
                "(gestión: nombre, fecha, lugar, estado, cupo). "
                "Úsala para acceder al listado de gestión de eventos."
            ),
        )
        def listar_eventos() -> dict[str, Any]:
            """Lista todos los eventos de gestión (GET /api/events en Sports)."""
            print(" [MCP Tool] Ejecutando listar_eventos")
            return get_json(SPORTS_SERVICE_URL, "/api/events")

    if _activa("listar_eventos_disponibles"):

        @server.tool(
            name="listar_eventos_disponibles",
            description=(
                "Lista eventos vigentes para inscripción: draft (recién creados) "
                "y active. No incluye cancelados, finalizados ni pasados."
            ),
        )
        def listar_eventos_disponibles() -> dict[str, Any]:
            """Lista eventos draft y active vigentes para inscribirse."""
            print(" [MCP Tool] Ejecutando listar_eventos_disponibles")
            return get_json(SPORTS_SERVICE_URL, "/api/events/available")

    if _activa("consultar_evento"):

        @server.tool(
            name="consultar_evento",
            description=(
                "Consulta un evento por su id. Si el id no existe, "
                "devuelve success=false (evento inexistente)."
            ),
        )
        def consultar_evento(event_id: str) -> dict[str, Any]:
            """Devuelve un evento por id; error si el id está vacío o no existe."""
            clave = _texto(event_id)
            print(f" [MCP Tool] Ejecutando consultar_evento: {clave}")
            if not clave:
                return {"success": False, "via": "mcp", "error": "Indica un event_id."}
            return get_json(SPORTS_SERVICE_URL, f"/api/events/{clave}")

    if _activa("crear_evento"):

        @server.tool(
            name="crear_evento",
            description=(
                "Crea un evento deportivo. Requiere sport_id, name, "
                "event_date (YYYY-MM-DD), event_time (HH:MM:SS) y "
                "max_capacity (1-500). Falla con datos inválidos o cupo excedido."
            ),
        )
        def crear_evento(
            sport_id: int,
            name: str,
            event_date: str,
            event_time: str,
            max_capacity: int,
            description: str = "",
            location: str = "",
            created_by: str = "",
        ) -> dict[str, Any]:
            """Crea un evento deportivo (POST /api/events) con fecha, hora y cupo."""
            print(f" [MCP Tool] Ejecutando crear_evento: {name}")
            cuerpo: dict[str, Any] = {
                "sportId": sport_id,
                "name": _texto(name),
                "description": description,
                "eventDate": _texto(event_date),
                "eventTime": _texto(event_time),
                "location": location,
                "maxCapacity": max_capacity,
            }
            if _texto(created_by):
                cuerpo["createdBy"] = _texto(created_by)
            return post_json(SPORTS_SERVICE_URL, "/api/events", cuerpo)

    if _activa("editar_evento"):

        @server.tool(
            name="editar_evento",
            description=(
                "Edita un evento existente (nombre, fecha, lugar, cupo, etc.). "
                "Falla si el cupo nuevo es menor que los inscritos confirmados."
            ),
        )
        def editar_evento(
            event_id: str,
            name: Optional[str] = None,
            description: Optional[str] = None,
            event_date: Optional[str] = None,
            event_time: Optional[str] = None,
            location: Optional[str] = None,
            max_capacity: Optional[int] = None,
            sport_id: Optional[int] = None,
        ) -> dict[str, Any]:
            """Actualiza campos de un evento existente (PUT); omite los no enviados."""
            clave = _texto(event_id)
            print(f" [MCP Tool] Ejecutando editar_evento: {clave}")
            if not clave:
                return {"success": False, "via": "mcp", "error": "Indica un event_id."}
            cuerpo: dict[str, Any] = {}
            if name is not None:
                cuerpo["name"] = name
            if description is not None:
                cuerpo["description"] = description
            if event_date is not None:
                cuerpo["eventDate"] = event_date
            if event_time is not None:
                cuerpo["eventTime"] = event_time
            if location is not None:
                cuerpo["location"] = location
            if max_capacity is not None:
                cuerpo["maxCapacity"] = max_capacity
            if sport_id is not None:
                cuerpo["sportId"] = sport_id
            return put_json(SPORTS_SERVICE_URL, f"/api/events/{clave}", cuerpo)

    if _activa("cancelar_evento"):

        @server.tool(
            name="cancelar_evento",
            description=(
                "Cancela un evento activo o en borrador. Falla si el evento "
                "ya está cancelado o no existe."
            ),
        )
        def cancelar_evento(event_id: str) -> dict[str, Any]:
            """Cancela un evento activo o en borrador (POST /cancel)."""
            clave = _texto(event_id)
            print(f" [MCP Tool] Ejecutando cancelar_evento: {clave}")
            if not clave:
                return {"success": False, "via": "mcp", "error": "Indica un event_id."}
            return post_json(SPORTS_SERVICE_URL, f"/api/events/{clave}/cancel", {})

    if _activa("consultar_calendario_eventos"):

        @server.tool(
            name="consultar_calendario_eventos",
            description=(
                "Calendario de eventos draft y active. from_date y to_date son "
                "opcionales (YYYY-MM-DD). Si el rango no tiene eventos, "
                "devuelve lista vacía."
            ),
        )
        def consultar_calendario_eventos(
            from_date: str = "",
            to_date: str = "",
        ) -> dict[str, Any]:
            """Calendario de eventos visibles; from_date/to_date filtran el rango."""
            print(" [MCP Tool] Ejecutando consultar_calendario_eventos")
            params: dict[str, Any] = {}
            if _texto(from_date):
                params["from"] = _texto(from_date)
            if _texto(to_date):
                params["to"] = _texto(to_date)
            return get_json(SPORTS_SERVICE_URL, "/api/events/calendar", params=params or None)

    if _activa("inscribirse_evento"):

        @server.tool(
            name="inscribirse_evento",
            description=(
                "Inscribe a un usuario en un evento. Si el cupo está lleno, "
                "lo agrega a la lista de espera. Falla si ya estaba inscrito."
            ),
        )
        def inscribirse_evento(user_id: str, event_id: str) -> dict[str, Any]:
            """Inscribe al usuario; si el cupo está lleno, lo manda a lista de espera."""
            print(f" [MCP Tool] Ejecutando inscribirse_evento: {user_id} -> {event_id}")
            if not _texto(user_id) or not _texto(event_id):
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "Indica user_id y event_id.",
                }
            return post_json(
                SPORTS_SERVICE_URL,
                "/api/registrations",
                {"userId": _texto(user_id), "eventId": _texto(event_id)},
            )

    if _activa("cancelar_inscripcion"):

        @server.tool(
            name="cancelar_inscripcion",
            description=(
                "Cancela la inscripción de un usuario a un evento. "
                "Pasa registration_id, o event_id más user_id para resolverla."
            ),
        )
        def cancelar_inscripcion(
            registration_id: str = "",
            event_id: str = "",
            user_id: str = "",
            event_name: str = "",
        ) -> dict[str, Any]:
            """DELETE /api/registrations/{id}. event_name solo sirve de contexto."""
            rid = _texto(registration_id)
            eid = _texto(event_id)
            uid = _texto(user_id)
            print(
                f" [MCP Tool] Ejecutando cancelar_inscripcion: "
                f"reg={rid or '-'} event={eid or _texto(event_name) or '-'} user={uid or '-'}"
            )
            if not rid and eid and uid:
                consulta = get_json(
                    SPORTS_SERVICE_URL,
                    f"/api/registrations/user/{uid}",
                )
                if not consulta.get("success"):
                    return consulta
                datos = consulta.get("data")
                lista = datos if isinstance(datos, list) else []
                for reg in lista:
                    if not isinstance(reg, dict):
                        continue
                    if str(reg.get("eventId") or "") == eid:
                        rid = str(reg.get("id") or "").strip()
                        break
            if not rid:
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "Indica registration_id, o event_id y user_id.",
                }
            return delete_json(SPORTS_SERVICE_URL, f"/api/registrations/{rid}")

    if _activa("listar_deportes"):

        @server.tool(
            name="listar_deportes",
            description=(
                "Catálogo de deportes activos en Inklusport (nombre, "
                "dificultad, material). Úsala para recomendar o listar deportes."
            ),
        )
        def listar_deportes() -> dict[str, Any]:
            """Catálogo de deportes activos (nombre, dificultad, material)."""
            print(" [MCP Tool] Ejecutando listar_deportes")
            return get_json(SPORTS_SERVICE_URL, "/api/sports/active")

    if _activa("consultar_usuario"):

        @server.tool(
            name="consultar_usuario",
            description=(
                "Consulta el perfil de un usuario. Para el usuario autenticado "
                "pasa 'me' (nunca pidas email ni ID). Un admin puede buscar a "
                "otra persona por nombre con buscar_usuarios y luego usar el id "
                "devuelto. Solo lectura."
            ),
        )
        def consultar_usuario(user_id_o_email: str = "me") -> dict[str, Any]:
            """Perfil del usuario: 'me' usa la sesión; email se resuelve a id primero."""
            clave = _texto(user_id_o_email) or "me"
            print(f" [MCP Tool] Ejecutando consultar_usuario: {clave}")
            if clave.lower() in ("me", "yo") and get_authorization():
                return get_json(USERS_SERVICE_URL, "/api/users/perfil")
            if "@" in clave:
                busqueda = get_json(
                    USERS_SERVICE_URL,
                    "/api/internal/users/id-by-email",
                    params={"email": clave},
                )
                if not busqueda.get("success"):
                    return busqueda
                datos = busqueda.get("data") or {}
                user_id = datos.get("id") if isinstance(datos, dict) else None
                if not user_id:
                    return {
                        "success": False,
                        "via": "mcp",
                        "error": f"No se encontró id para {clave}.",
                    }
                clave = str(user_id)
            if get_authorization():
                autenticado = get_json(USERS_SERVICE_URL, f"/api/users/{clave}")
                if autenticado.get("success"):
                    return autenticado
                propio = get_json(USERS_SERVICE_URL, "/api/users/perfil")
                if propio.get("success"):
                    datos = propio.get("data") if isinstance(propio.get("data"), dict) else {}
                    if str(datos.get("id") or "") == clave or str(datos.get("email") or "").lower() == clave.lower():
                        return propio
            return get_json(USERS_SERVICE_URL, f"/api/internal/users/{clave}")

    if _activa("consultar_inscripciones"):

        @server.tool(
            name="consultar_inscripciones",
            description=(
                "Lista las inscripciones a eventos de un usuario. "
                "Si user_id queda vacío, el sistema usa al usuario de la sesión. "
                "No pidas el ID al deportista."
            ),
        )
        def consultar_inscripciones(user_id: str = "") -> dict[str, Any]:
            """Inscripciones a eventos; si user_id va vacío, usa el perfil de la sesión."""
            clave = _texto(user_id)
            if not clave or clave.lower() in ("me", "yo"):
                propio = get_json(USERS_SERVICE_URL, "/api/users/perfil")
                datos = propio.get("data") if isinstance(propio.get("data"), dict) else propio
                if isinstance(datos, dict) and datos.get("id"):
                    clave = str(datos["id"])
                elif not propio.get("success"):
                    return {
                        "success": False,
                        "via": "mcp",
                        "error": "No pude resolver el perfil de la sesión.",
                    }
            print(f" [MCP Tool] Ejecutando consultar_inscripciones: {clave}")
            if not clave:
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "No hay usuario de sesión para listar inscripciones.",
                }
            return get_json(
                SPORTS_SERVICE_URL,
                f"/api/registrations/user/{clave}",
            )

    if _activa("consultar_roles_por_email"):

        @server.tool(
            name="consultar_roles_por_email",
            description=(
                "Devuelve los roles de un usuario (USER, TRAINER, ORGANIZER, "
                "ADMIN, …) a partir de su email. Herramienta de administración."
            ),
        )
        def consultar_roles_por_email(email: str) -> dict[str, Any]:
            """Devuelve los roles (USER, TRAINER, …) asociados a un email."""
            print(f" [MCP Tool] Ejecutando consultar_roles_por_email: {email}")
            if not _texto(email):
                return {"success": False, "via": "mcp", "error": "Indica un email."}
            return get_json(
                USERS_SERVICE_URL,
                "/api/internal/users/roles-by-email",
                params={"email": email.strip()},
            )

    if _activa("listar_usuarios"):

        @server.tool(
            name="listar_usuarios",
            description=(
                "Lista usuarios de la plataforma (admin). Devuelve nombre, "
                "roles, discapacidad y si está activo. "
                "Si piden INACTIVOS o desactivados, pasa solo_inactivos=true. "
                "Si piden ACTIVOS, pasa solo_activos=true. "
                "Sin flags = todos. Nunca mezcles activos cuando pidan inactivos. "
                "No recites emails ni IDs al usuario final."
            ),
        )
        def listar_usuarios(
            solo_activos: bool = False,
            solo_inactivos: bool = False,
        ) -> dict[str, Any]:
            """Lista usuarios admin; solo_activos/solo_inactivos filtran el listado."""
            print(
                " [MCP Tool] Ejecutando listar_usuarios "
                f"activos={solo_activos} inactivos={solo_inactivos}"
            )
            return admin_tools.listar_usuarios_filtrados(
                solo_activos=solo_activos,
                solo_inactivos=solo_inactivos,
            )

    if _activa("buscar_usuarios"):

        @server.tool(
            name="buscar_usuarios",
            description=(
                "Busca usuarios por nombre o discapacidad (admin). "
                "Prefiere el nombre visible, nunca pidas el ID al administrador. "
                "Úsala antes de consultar estadísticas de otra persona."
            ),
        )
        def buscar_usuarios(nombre: str = "", discapacidad: str = "") -> dict[str, Any]:
            """Busca usuarios por nombre visible o discapacidad (admin)."""
            print(f" [MCP Tool] Ejecutando buscar_usuarios: {nombre}")
            params: dict[str, Any] = {}
            if _texto(nombre):
                params["name"] = _texto(nombre)
            if _texto(discapacidad):
                params["disability"] = _texto(discapacidad)
            if not params:
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "Indica un nombre o una discapacidad para buscar.",
                }
            return get_json(USERS_SERVICE_URL, "/api/admin/users/search", params=params)

    if _activa("listar_rutinas_publicadas"):

        @server.tool(
            name="listar_rutinas_publicadas",
            description=(
                "Lista rutinas de entrenamiento publicadas por entrenadores. "
                "Úsala cuando pidan planes o rutinas disponibles en la plataforma."
            ),
        )
        def listar_rutinas_publicadas() -> dict[str, Any]:
            """Lista rutinas publicadas por entrenadores (GET /api/routines)."""
            print(" [MCP Tool] Ejecutando listar_rutinas_publicadas")
            return get_json(SPORTS_SERVICE_URL, "/api/routines")

    if _activa("listar_adaptaciones_deporte"):

        @server.tool(
            name="listar_adaptaciones_deporte",
            description=(
                "Adaptaciones deporte-discapacidad de un deporte (sportId numérico). "
                "Si el deporte existe pero no tiene adaptaciones, devuelve lista vacía. "
                "Si el deporte no existe, success=false."
            ),
        )
        def listar_adaptaciones_deporte(sport_id: int) -> dict[str, Any]:
            """Adaptaciones deporte-discapacidad de un deporte (sport_id numérico)."""
            print(f" [MCP Tool] Ejecutando listar_adaptaciones_deporte: {sport_id}")
            return get_json(
                SPORTS_SERVICE_URL,
                f"/api/sport-disabilities/sport/{sport_id}",
            )

    if _activa("listar_rutinas_entrenador"):

        @server.tool(
            name="listar_rutinas_entrenador",
            description=(
                "Rutinas creadas por un entrenador (trainerId). "
                "Úsala en el agente de entrenador para revisar su catálogo."
            ),
        )
        def listar_rutinas_entrenador(trainer_id: str = "") -> dict[str, Any]:
            """Rutinas de un entrenador; si trainer_id es 'me', usa la sesión."""
            clave = _texto(trainer_id)
            if not clave or clave.lower() in ("me", "yo"):
                propio = get_json(USERS_SERVICE_URL, "/api/users/perfil")
                datos = propio.get("data") if isinstance(propio.get("data"), dict) else propio
                if isinstance(datos, dict) and datos.get("id"):
                    clave = str(datos["id"])
            print(f" [MCP Tool] Ejecutando listar_rutinas_entrenador: {clave}")
            if not clave:
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "No pude resolver el entrenador de la sesión.",
                }
            return get_json(
                SPORTS_SERVICE_URL,
                f"/api/routines/trainer/{clave}",
            )

    if _activa("crear_deporte"):

        @server.tool(
            name="crear_deporte",
            description=(
                "Crea un deporte en el catálogo. Requiere name (mínimo 3 caracteres). "
                "Opcional: description, difficulty (bajo|medio|alto), required_materials. "
                "Para entrenador o admin. Pide confirmación antes de ejecutar."
            ),
        )
        def crear_deporte(
            name: str,
            description: str = "",
            difficulty: str = "",
            required_materials: str = "",
            is_active: bool = True,
        ) -> dict[str, Any]:
            """Da de alta un deporte en el catálogo (POST /api/sports)."""
            print(f" [MCP Tool] Ejecutando crear_deporte: {name}")
            return post_json(
                SPORTS_SERVICE_URL,
                "/api/sports",
                {
                    "name": _texto(name),
                    "description": description,
                    "difficulty": _dificultad_deporte(difficulty),
                    "requiredMaterials": required_materials,
                    "isActive": is_active,
                },
            )

    if _activa("crear_rutina"):

        @server.tool(
            name="crear_rutina",
            description=(
                "Crea una rutina de entrenador en borrador. Requiere name. "
                "Opcional: sport_id, description, disability_focus, level, "
                "duration_minutes, exercises_json, max_capacity. "
                "El trainer_id se toma de la sesión si se omite. "
                "Después puedes publicarla con publicar_rutina."
            ),
        )
        def crear_rutina(
            name: str,
            sport_id: int = 0,
            description: str = "",
            disability_focus: str = "",
            level: str = "beginner",
            duration_minutes: int = 35,
            exercises_json: str = "",
            max_capacity: int = 20,
            trainer_id: str = "",
        ) -> dict[str, Any]:
            """Crea una rutina en borrador; trainer_id opcional (sesión si se omite)."""
            print(f" [MCP Tool] Ejecutando crear_rutina: {name}")
            cuerpo: dict[str, Any] = {
                "name": _texto(name),
                "description": description,
                "disabilityFocus": disability_focus,
                "level": level or "beginner",
                "durationMinutes": duration_minutes or 35,
                "maxCapacity": max_capacity or 20,
            }
            if sport_id:
                cuerpo["sportId"] = sport_id
            if _texto(exercises_json):
                cuerpo["exercisesJson"] = _texto(exercises_json)
            if _texto(trainer_id):
                cuerpo["trainerId"] = _texto(trainer_id)
            return post_json(SPORTS_SERVICE_URL, "/api/routines", cuerpo)

    if _activa("publicar_rutina"):

        @server.tool(
            name="publicar_rutina",
            description=(
                "Publica una rutina en borrador (exige quiz de entrenador aprobado). "
                "Pasa el routine_id devuelto por crear_rutina."
            ),
        )
        def publicar_rutina(routine_id: str) -> dict[str, Any]:
            """Publica una rutina en borrador (exige quiz de entrenador aprobado)."""
            clave = _texto(routine_id)
            print(f" [MCP Tool] Ejecutando publicar_rutina: {clave}")
            if not clave:
                return {"success": False, "via": "mcp", "error": "Indica un routine_id."}
            return post_json(SPORTS_SERVICE_URL, f"/api/routines/{clave}/publish", {})

    if _activa("listar_discapacidades"):

        @server.tool(
            name="listar_discapacidades",
            description=(
                "Catálogo de tipos de discapacidad. Por defecto lista todas "
                "(activas e inactivas). Pasa solo_activas=true para filtrar."
            ),
        )
        def listar_discapacidades(solo_activas: bool = False) -> dict[str, Any]:
            """Catálogo de discapacidades; solo_activas=true omite las desactivadas."""
            print(" [MCP Tool] Ejecutando listar_discapacidades")
            ruta = "/api/disabilities/active" if solo_activas else "/api/disabilities"
            return get_json(SPORTS_SERVICE_URL, ruta)

    if _activa("consultar_discapacidad"):

        @server.tool(
            name="consultar_discapacidad",
            description=(
                "Consulta un tipo de discapacidad por id. Si el id no existe, "
                "devuelve success=false."
            ),
        )
        def consultar_discapacidad(disability_id: int) -> dict[str, Any]:
            """Detalle de un tipo de discapacidad por id."""
            print(f" [MCP Tool] Ejecutando consultar_discapacidad: {disability_id}")
            return get_json(SPORTS_SERVICE_URL, f"/api/disabilities/{disability_id}")

    if _activa("registrar_discapacidad"):

        @server.tool(
            name="registrar_discapacidad",
            description=(
                "Registra un tipo de discapacidad. Falla si el nombre ya existe "
                "(duplicado) o si los datos no son válidos."
            ),
        )
        def registrar_discapacidad(
            name: str,
            description: str = "",
            category: str = "",
            is_active: bool = True,
        ) -> dict[str, Any]:
            """Registra un tipo de discapacidad; falla si el nombre ya existe."""
            print(f" [MCP Tool] Ejecutando registrar_discapacidad: {name}")
            return post_json(
                SPORTS_SERVICE_URL,
                "/api/disabilities",
                {
                    "name": _texto(name),
                    "description": description,
                    "category": category,
                    "isActive": is_active,
                },
            )

    if _activa("editar_discapacidad"):

        @server.tool(
            name="editar_discapacidad",
            description=(
                "Edita el nombre/descripcion/categoría de una discapacidad. "
                "Falla si el nuevo nombre está duplicado."
            ),
        )
        def editar_discapacidad(
            disability_id: int,
            name: str,
            description: str = "",
            category: str = "",
            is_active: Optional[bool] = None,
        ) -> dict[str, Any]:
            """Edita nombre/descripción/categoría de una discapacidad existente."""
            print(f" [MCP Tool] Ejecutando editar_discapacidad: {disability_id}")
            cuerpo: dict[str, Any] = {
                "name": _texto(name),
                "description": description,
                "category": category,
            }
            if is_active is not None:
                cuerpo["isActive"] = is_active
            return put_json(
                SPORTS_SERVICE_URL,
                f"/api/disabilities/{disability_id}",
                cuerpo,
            )

    if _activa("desactivar_discapacidad"):

        @server.tool(
            name="desactivar_discapacidad",
            description=(
                "Desactiva una discapacidad. Falla si ya está desactivada "
                "o si el id no existe."
            ),
        )
        def desactivar_discapacidad(disability_id: int) -> dict[str, Any]:
            """Desactiva una discapacidad (PATCH /deactivate); falla si ya lo está."""
            print(f" [MCP Tool] Ejecutando desactivar_discapacidad: {disability_id}")
            return patch_json(
                SPORTS_SERVICE_URL,
                f"/api/disabilities/{disability_id}/deactivate",
            )

    if _activa("reactivar_discapacidad"):

        @server.tool(
            name="reactivar_discapacidad",
            description="Reactiva una discapacidad previamente desactivada.",
        )
        def reactivar_discapacidad(disability_id: int) -> dict[str, Any]:
            """Vuelve a activar una discapacidad previamente desactivada."""
            print(f" [MCP Tool] Ejecutando reactivar_discapacidad: {disability_id}")
            return patch_json(
                SPORTS_SERVICE_URL,
                f"/api/disabilities/{disability_id}/activate",
            )

    tools_activas = [n for n in TOOLS_POR_ROL[rol] if _activa(n)]

    @server.resource(
        "system://status",
        name="server_status",
        description="Estado, rol del agente y tools disponibles en el servidor MCP",
        mime_type="application/json",
    )
    def server_status() -> str:
        """Recurso JSON con salud, rol del agente y tools registradas."""
        return json.dumps(
            {
                "status": "healthy",
                "server": "InklusportMcpServer",
                "version": "1.0.0",
                "transport": TRANSPORT,
                "agent_role": rol,
                "users_service": USERS_SERVICE_URL,
                "sports_service": SPORTS_SERVICE_URL,
                "reports_service": REPORTS_SERVICE_URL,
                "tools": tools_activas,
            },
            indent=2,
        )

    @server.custom_route("/", methods=["GET"])
    async def root_handler(request: Request) -> JSONResponse:
        """GET /: estado del servidor, endpoints MCP y microservicios conectados."""
        return JSONResponse(
            {
                "name": "InklusportMcpServer",
                "version": "1.0.0",
                "protocol": "Model Context Protocol (MCP)",
                "status": "online",
                "transport": TRANSPORT,
                "agent_role": rol,
                "endpoints": {
                    "sse": "/sse",
                    "messages": "/messages/",
                    "streamable_http": "/mcp",
                },
                "microservicios": {
                    "users": USERS_SERVICE_URL,
                    "sports": SPORTS_SERVICE_URL,
                    "reports": REPORTS_SERVICE_URL,
                },
                "available_tools": tools_activas,
            }
        )

    return server


def main() -> None:
    """Arranca el MCP por stdio, SSE o Streamable HTTP según TRANSPORT.

    Valida AGENT_ROLE y envuelve la app HTTP con AuthCaptureMiddleware
    para reenviar el JWT a Users/Sports.
    """
    if AGENT_ROLE not in ROLES_VALIDOS:
        print(f" AGENT_ROLE '{AGENT_ROLE}' no válido. Opciones: {sorted(ROLES_VALIDOS)}")
        sys.exit(1)

    server = create_server()
    print(
        f" Iniciando servidor MCP '{server.name}' v{server.version} "
        f"en http://{HOST}:{PORT} (transporte: {TRANSPORT}, rol: {AGENT_ROLE})..."
    )

    if TRANSPORT == "stdio":
        server.run(transport="stdio")
        return

    import uvicorn

    try:
        if TRANSPORT == "sse":
            app = server.sse_app()
        elif TRANSPORT == "streamable-http":
            try:
                app = server.streamable_http_app(host=HOST)
            except TypeError:
                app = server.streamable_http_app()
        else:
            print(f" Transporte '{TRANSPORT}' no válido. Opciones: sse, streamable-http, stdio")
            sys.exit(1)
    except AttributeError as exc:
        print(f" Este SDK MCP no expone el transporte '{TRANSPORT}': {exc}")
        sys.exit(1)

    app = AuthCaptureMiddleware(app)
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
