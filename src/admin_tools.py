"""Tools de administración: usuarios, roles, reportes, deportes y adaptaciones."""

from __future__ import annotations

from datetime import date
from typing import Any, Callable, Optional
from urllib.parse import quote

from ms_client import delete_json, get_json, post_json, put_json

USERS_SERVICE_URL = ""
SPORTS_SERVICE_URL = ""
REPORTS_SERVICE_URL = ""


def configure(users_url: str, sports_url: str, reports_url: str) -> None:
    """Fija las URLs de Users, Sports y Reports que usarán las tools de admin."""
    global USERS_SERVICE_URL, SPORTS_SERVICE_URL, REPORTS_SERVICE_URL
    USERS_SERVICE_URL = users_url
    SPORTS_SERVICE_URL = sports_url
    REPORTS_SERVICE_URL = reports_url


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
    if not n:
        return ""
    return "medio"


def _email_seg(email: str) -> str:
    """Codifica el email para usarlo en la ruta HTTP sin romper caracteres especiales."""
    return quote(_texto(email), safe="")


def _como_lista(datos: Any) -> list:
    """Normaliza respuestas paginadas o envueltas a una lista de elementos."""
    if isinstance(datos, list):
        return datos
    if isinstance(datos, dict):
        for clave in ("content", "items", "users", "data"):
            valor = datos.get(clave)
            if isinstance(valor, list):
                return valor
    return []


def _es_verdadero(valor: Any) -> bool:
    """Interpreta bools, números y textos tipo 'true'/'sí' como verdadero."""
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return valor != 0
    if isinstance(valor, str):
        return valor.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}
    return False


def _usuario_activo(usuario: dict) -> bool:
    """True si el usuario no está marcado inactivo (isActive falso o 'false')."""
    valor = usuario.get("isActive")
    if valor is False or valor in (0, "0", "false", "False", "FALSE"):
        return False
    return True


def listar_usuarios_filtrados(
    solo_activos: bool = False,
    solo_inactivos: bool = False,
) -> dict[str, Any]:
    """GET /api/admin/users, /active o /inactive, y refiltra en cliente por isActive.

    El backend a veces mezcla estados; el filtro extra evita listar activos
    cuando pidieron inactivos (y viceversa).
    """
    if _es_verdadero(solo_inactivos):
        ruta = "/api/admin/users/inactive"
        filtro = "inactivos"
    elif _es_verdadero(solo_activos):
        ruta = "/api/admin/users/active"
        filtro = "activos"
    else:
        ruta = "/api/admin/users"
        filtro = "todos"
    resultado = get_json(USERS_SERVICE_URL, ruta)
    if not resultado.get("success"):
        return resultado
    lista = [u for u in _como_lista(resultado.get("data")) if isinstance(u, dict)]
    if filtro == "inactivos":
        lista = [u for u in lista if not _usuario_activo(u)]
        if not lista:
            lista = [u for u in _como_lista(resultado.get("data")) if isinstance(u, dict)]
    elif filtro == "activos":
        lista = [u for u in lista if _usuario_activo(u)]
    return {
        "success": True,
        "via": "mcp",
        "filtro": filtro,
        "total": len(lista),
        "data": lista,
    }


def resolver_email_admin(nombre_o_email: str) -> dict[str, Any]:
    """Convierte nombre visible o email a un único email de admin.

    Si hay varios homónimos, devuelve candidatos para que el llamador elija.
    """
    clave = _texto(nombre_o_email)
    if not clave:
        return {
            "success": False,
            "via": "mcp",
            "error": "Indica el nombre o el email del usuario.",
        }
    if "@" in clave:
        return {"success": True, "email": clave}

    busqueda = get_json(
        USERS_SERVICE_URL,
        "/api/admin/users/search",
        params={"name": clave},
    )
    if not busqueda.get("success"):
        return busqueda
    lista = [u for u in _como_lista(busqueda.get("data")) if isinstance(u, dict)]
    if not lista:
        return {
            "success": False,
            "via": "mcp",
            "error": f"No encontré usuarios llamados «{clave}».",
        }
    if len(lista) > 1:
        candidatos = [
            {
                "nombre": u.get("fullName"),
                "email": u.get("email"),
                "roles": u.get("roles"),
                "activo": u.get("isActive"),
            }
            for u in lista[:8]
        ]
        return {
            "success": False,
            "via": "mcp",
            "error": (
                "Hay varios usuarios con ese nombre. Elige uno más específico "
                "o usa el email que aparece en candidatos."
            ),
            "candidatos": candidatos,
        }
    email = _texto(str(lista[0].get("email") or ""))
    if not email:
        return {
            "success": False,
            "via": "mcp",
            "error": "El usuario encontrado no tiene email.",
        }
    return {"success": True, "email": email, "usuario": lista[0]}


def _params_dashboard(start_date: str, end_date: str, module: str) -> dict[str, Any]:
    """Arma query params opcionales (fechas y módulo) para el dashboard de Reports."""
    params: dict[str, Any] = {}
    if _texto(start_date):
        params["startDate"] = _texto(start_date)
    if _texto(end_date):
        params["endDate"] = _texto(end_date)
    if _texto(module):
        params["module"] = _texto(module)
    return params


def register(server: Any, activa: Callable[[str], bool]) -> None:
    """Registra en el servidor MCP las tools de admin que `activa(nombre)` permita."""

    if activa("bloquear_usuario"):

        @server.tool(
            name="bloquear_usuario",
            description=(
                "Bloquea a un usuario de la plataforma (admin). "
                "Pasa el nombre visible o el email en nombre_o_email; "
                "no pidas el ID. Motivo opcional. permanent=true deja el "
                "bloqueo sin fecha de fin. Requiere confirmación."
            ),
        )
        def bloquear_usuario(
            nombre_o_email: str,
            reason: str = "Bloqueo administrativo",
            permanent: bool = True,
        ) -> dict[str, Any]:
            """Resuelve el usuario por nombre/email y POST /block en ink-ms-users."""
            print(f" [MCP Tool] Ejecutando bloquear_usuario: {nombre_o_email}")
            resuelto = resolver_email_admin(nombre_o_email)
            if not resuelto.get("success"):
                return resuelto
            email = str(resuelto["email"])
            return post_json(
                USERS_SERVICE_URL,
                f"/api/admin/users/{_email_seg(email)}/block",
                {
                    "reason": _texto(reason) or "Bloqueo administrativo",
                    "permanent": bool(permanent),
                },
            )

    if activa("desactivar_usuario"):

        @server.tool(
            name="desactivar_usuario",
            description=(
                "Desactiva la cuenta de un usuario (admin) sin borrarla. "
                "Pasa nombre o email. Requiere confirmación."
            ),
        )
        def desactivar_usuario(
            nombre_o_email: str,
            reason: str = "Desactivación administrativa",
        ) -> dict[str, Any]:
            """Desactiva la cuenta (POST /deactivate) sin borrarla."""
            print(f" [MCP Tool] Ejecutando desactivar_usuario: {nombre_o_email}")
            resuelto = resolver_email_admin(nombre_o_email)
            if not resuelto.get("success"):
                return resuelto
            email = str(resuelto["email"])
            return post_json(
                USERS_SERVICE_URL,
                f"/api/admin/users/{_email_seg(email)}/deactivate",
                {"reason": _texto(reason) or "Desactivación administrativa"},
            )

    if activa("activar_usuario"):

        @server.tool(
            name="activar_usuario",
            description=(
                "Activa o desbloquea a un usuario (admin). "
                "Pasa nombre o email. Requiere confirmación."
            ),
        )
        def activar_usuario(nombre_o_email: str) -> dict[str, Any]:
            """Activa o desbloquea al usuario (POST /activate) tras resolver nombre/email."""
            print(f" [MCP Tool] Ejecutando activar_usuario: {nombre_o_email}")
            resuelto = resolver_email_admin(nombre_o_email)
            if not resuelto.get("success"):
                return resuelto
            email = str(resuelto["email"])
            return post_json(
                USERS_SERVICE_URL,
                f"/api/admin/users/{_email_seg(email)}/activate",
                {},
            )

    if activa("eliminar_usuario"):

        @server.tool(
            name="eliminar_usuario",
            description=(
                "Elimina lógicamente a un usuario (admin). Deja de aparecer "
                "en el panel. Pasa nombre o email. Requiere confirmación."
            ),
        )
        def eliminar_usuario(nombre_o_email: str) -> dict[str, Any]:
            """Baja lógica del usuario (DELETE admin) para que deje de listarse."""
            print(f" [MCP Tool] Ejecutando eliminar_usuario: {nombre_o_email}")
            resuelto = resolver_email_admin(nombre_o_email)
            if not resuelto.get("success"):
                return resuelto
            email = str(resuelto["email"])
            return delete_json(
                USERS_SERVICE_URL,
                f"/api/admin/users/{_email_seg(email)}",
            )

    if activa("asignar_rol"):

        @server.tool(
            name="asignar_rol",
            description=(
                "Asigna un rol extra a un usuario (admin). "
                "role_name: ADMIN, USUARIO, ORGANIZADOR, ENTRENADOR. "
                "Pasa nombre o email. Requiere confirmación."
            ),
        )
        def asignar_rol(nombre_o_email: str, role_name: str) -> dict[str, Any]:
            """Añade un rol extra (POST /roles) sin quitar los que ya tenía."""
            print(f" [MCP Tool] Ejecutando asignar_rol: {nombre_o_email} -> {role_name}")
            resuelto = resolver_email_admin(nombre_o_email)
            if not resuelto.get("success"):
                return resuelto
            if not _texto(role_name):
                return {"success": False, "via": "mcp", "error": "Indica un role_name."}
            email = str(resuelto["email"])
            return post_json(
                USERS_SERVICE_URL,
                f"/api/admin/users/{_email_seg(email)}/roles",
                {"roleName": _texto(role_name).upper()},
            )

    if activa("reemplazar_roles"):

        @server.tool(
            name="reemplazar_roles",
            description=(
                "Sustituye todos los roles de un usuario (admin). "
                "roles_csv es una lista separada por comas "
                "(p. ej. USUARIO,ENTRENADOR). Pasa nombre o email. "
                "Requiere confirmación."
            ),
        )
        def reemplazar_roles(nombre_o_email: str, roles_csv: str) -> dict[str, Any]:
            """Sustituye todos los roles del usuario (PUT /roles) a partir de una lista CSV."""
            print(f" [MCP Tool] Ejecutando reemplazar_roles: {nombre_o_email}")
            resuelto = resolver_email_admin(nombre_o_email)
            if not resuelto.get("success"):
                return resuelto
            roles = [
                r.strip().upper()
                for r in (_texto(roles_csv).replace(";", ",")).split(",")
                if r.strip()
            ]
            if not roles:
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "Indica al menos un rol en roles_csv.",
                }
            email = str(resuelto["email"])
            return put_json(
                USERS_SERVICE_URL,
                f"/api/admin/users/{_email_seg(email)}/roles",
                {"roleNames": roles},
            )

    if activa("listar_roles"):

        @server.tool(
            name="listar_roles",
            description="Catálogo de roles de la plataforma (admin): id, nombre y descripción.",
        )
        def listar_roles() -> dict[str, Any]:
            """Devuelve el catálogo de roles de la plataforma (GET /admin/users/roles)."""
            print(" [MCP Tool] Ejecutando listar_roles")
            return get_json(USERS_SERVICE_URL, "/api/admin/users/roles")

    if activa("consultar_auditoria"):

        @server.tool(
            name="consultar_auditoria",
            description=(
                "Bitácora de acciones admin (bloqueos, roles, bajas). "
                "Filtra por nombre/email del usuario objetivo o del admin."
            ),
        )
        def consultar_auditoria(
            nombre_o_email: str = "",
            admin_email: str = "",
        ) -> dict[str, Any]:
            """Lista logs de auditoría, filtrables por usuario objetivo o admin."""
            print(" [MCP Tool] Ejecutando consultar_auditoria")
            params: dict[str, Any] = {}
            if _texto(nombre_o_email):
                resuelto = resolver_email_admin(nombre_o_email)
                if resuelto.get("success"):
                    params["targetEmail"] = resuelto["email"]
                elif "@" not in _texto(nombre_o_email):
                    return resuelto
                else:
                    params["targetEmail"] = _texto(nombre_o_email)
            if _texto(admin_email):
                params["adminEmail"] = _texto(admin_email)
            return get_json(
                USERS_SERVICE_URL,
                "/api/admin/users/audit",
                params=params or None,
            )

    if activa("contar_usuarios"):

        @server.tool(
            name="contar_usuarios",
            description="Totales de usuarios visibles y activos (admin).",
        )
        def contar_usuarios() -> dict[str, Any]:
            """Devuelve totales de usuarios visibles y activos (dos GET de conteo)."""
            print(" [MCP Tool] Ejecutando contar_usuarios")
            total = get_json(USERS_SERVICE_URL, "/api/admin/users/count")
            activos = get_json(USERS_SERVICE_URL, "/api/admin/users/active/count")
            if not total.get("success"):
                return total
            return {
                "success": True,
                "via": "mcp",
                "data": {
                    "total": total.get("data"),
                    "activos": activos.get("data") if activos.get("success") else None,
                },
            }

    if activa("consultar_dashboard"):

        @server.tool(
            name="consultar_dashboard",
            description=(
                "Métricas del dashboard admin/organizador: usuarios, eventos, "
                "deportes y tendencias. Fechas opcionales YYYY-MM-DD."
            ),
        )
        def consultar_dashboard(
            start_date: str = "",
            end_date: str = "",
            module: str = "",
        ) -> dict[str, Any]:
            """Consulta métricas del dashboard en ink-ms-reports (GET /api/dashboard)."""
            print(" [MCP Tool] Ejecutando consultar_dashboard")
            params = _params_dashboard(start_date, end_date, module)
            return get_json(
                REPORTS_SERVICE_URL,
                "/api/dashboard",
                params=params or None,
            )

    if activa("exportar_pdf_dashboard"):

        @server.tool(
            name="exportar_pdf_dashboard",
            description=(
                "Prepara la exportación PDF del dashboard (admin/organizador). "
                "Úsala SIEMPRE que pidan exportar, descargar o generar un PDF "
                "de métricas o del dashboard. Si piden logs de auditoría, usa "
                "exportar_pdf_auditoria. Devuelve un enlace de descarga. "
                "Fechas opcionales YYYY-MM-DD."
            ),
        )
        def exportar_pdf_dashboard(
            start_date: str = "",
            end_date: str = "",
            module: str = "",
        ) -> dict[str, Any]:
            """Prepara el resumen del dashboard y el enlace de descarga PDF."""
            print(" [MCP Tool] Ejecutando exportar_pdf_dashboard")
            params = _params_dashboard(start_date, end_date, module)
            resumen = get_json(
                REPORTS_SERVICE_URL,
                "/api/dashboard",
                params=params or None,
            )
            if not resumen.get("success"):
                return resumen
            return {
                "success": True,
                "via": "mcp",
                "data": {
                    "resumen": resumen.get("data"),
                    "descarga": {
                        "path": "/api/dashboard/export/pdf",
                        "filename": (
                            f"inklusport-dashboard-{date.today().isoformat()}.pdf"
                        ),
                        "method": "GET",
                        "kind": "dashboard",
                        "params": params,
                    },
                },
            }

    if activa("exportar_pdf_auditoria"):

        @server.tool(
            name="exportar_pdf_auditoria",
            description=(
                "Prepara el PDF de logs de auditoría (admin). Úsala cuando "
                "pidan exportar audit logs, bitácora o auditoría a PDF. "
                "Devuelve un enlace de descarga para el chat. "
                "Filtros opcionales por usuario objetivo o admin."
            ),
        )
        def exportar_pdf_auditoria(
            nombre_o_email: str = "",
            admin_email: str = "",
        ) -> dict[str, Any]:
            """Prepara el PDF de logs de auditoría y el enlace de descarga."""
            print(" [MCP Tool] Ejecutando exportar_pdf_auditoria")
            params: dict[str, Any] = {}
            if _texto(nombre_o_email):
                resuelto = resolver_email_admin(nombre_o_email)
                if resuelto.get("success"):
                    params["targetEmail"] = resuelto["email"]
                elif "@" in _texto(nombre_o_email):
                    params["targetEmail"] = _texto(nombre_o_email)
            if _texto(admin_email):
                params["adminEmail"] = _texto(admin_email)
            logs = get_json(
                USERS_SERVICE_URL,
                "/api/admin/users/audit",
                params=params or None,
            )
            if not logs.get("success"):
                return logs
            lista = [x for x in _como_lista(logs.get("data")) if isinstance(x, dict)]
            return {
                "success": True,
                "via": "mcp",
                "data": {
                    "total_logs": len(lista),
                    "descarga": {
                        "path": "/api/dashboard/export/analysis/pdf",
                        "filename": (
                            f"inklusport-audit-{date.today().isoformat()}.pdf"
                        ),
                        "method": "POST",
                        "kind": "auditoria",
                    },
                },
            }

    if activa("editar_deporte"):

        @server.tool(
            name="editar_deporte",
            description=(
                "Edita un deporte del catálogo (entrenador/admin). "
                "Requiere sport_id. Pasa solo los campos a cambiar. "
                "Requiere confirmación."
            ),
        )
        def editar_deporte(
            sport_id: int,
            name: Optional[str] = None,
            description: Optional[str] = None,
            difficulty: Optional[str] = None,
            required_materials: Optional[str] = None,
            is_active: Optional[bool] = None,
        ) -> dict[str, Any]:
            """Lee el deporte, mezcla los campos enviados y lo actualiza (PUT)."""
            print(f" [MCP Tool] Ejecutando editar_deporte: {sport_id}")
            if not sport_id:
                return {"success": False, "via": "mcp", "error": "Indica un sport_id."}
            actual = get_json(SPORTS_SERVICE_URL, f"/api/sports/{sport_id}")
            if not actual.get("success"):
                return actual
            base = actual.get("data") if isinstance(actual.get("data"), dict) else {}
            cuerpo = {
                "name": _texto(name) if name is not None else base.get("name"),
                "description": description if description is not None else base.get("description") or "",
                "difficulty": (
                    _dificultad_deporte(difficulty)
                    if difficulty is not None
                    else _dificultad_deporte(str(base.get("difficulty") or "medio"))
                ),
                "requiredMaterials": (
                    required_materials
                    if required_materials is not None
                    else base.get("requiredMaterials") or ""
                ),
                "isActive": is_active if is_active is not None else base.get("isActive", True),
            }
            return put_json(SPORTS_SERVICE_URL, f"/api/sports/{sport_id}", cuerpo)

    if activa("eliminar_deporte"):

        @server.tool(
            name="eliminar_deporte",
            description=(
                "Elimina un deporte del catálogo (entrenador/admin). "
                "Requiere sport_id. Requiere confirmación."
            ),
        )
        def eliminar_deporte(sport_id: int) -> dict[str, Any]:
            """Borra un deporte del catálogo (DELETE /api/sports/{id})."""
            print(f" [MCP Tool] Ejecutando eliminar_deporte: {sport_id}")
            if not sport_id:
                return {"success": False, "via": "mcp", "error": "Indica un sport_id."}
            return delete_json(SPORTS_SERVICE_URL, f"/api/sports/{sport_id}")

    if activa("registrar_adaptacion"):

        @server.tool(
            name="registrar_adaptacion",
            description=(
                "Crea una adaptación deporte-discapacidad. "
                "Requiere sport_id, disability_id y el texto de adaptaciones. "
                "Requiere confirmación."
            ),
        )
        def registrar_adaptacion(
            sport_id: int,
            disability_id: int,
            adaptations: str,
        ) -> dict[str, Any]:
            """Crea la relación deporte-discapacidad con el texto de adaptaciones."""
            print(
                f" [MCP Tool] Ejecutando registrar_adaptacion: "
                f"{sport_id}/{disability_id}"
            )
            if not sport_id or not disability_id or not _texto(adaptations):
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "Indica sport_id, disability_id y adaptations.",
                }
            return post_json(
                SPORTS_SERVICE_URL,
                "/api/sport-disabilities",
                {
                    "sportId": sport_id,
                    "disabilityId": disability_id,
                    "adaptations": _texto(adaptations),
                },
            )

    if activa("editar_adaptacion"):

        @server.tool(
            name="editar_adaptacion",
            description=(
                "Actualiza el texto de una adaptación deporte-discapacidad. "
                "Requiere confirmación."
            ),
        )
        def editar_adaptacion(
            sport_id: int,
            disability_id: int,
            adaptations: str,
        ) -> dict[str, Any]:
            """Actualiza el texto de una adaptación ya registrada (PUT)."""
            print(
                f" [MCP Tool] Ejecutando editar_adaptacion: "
                f"{sport_id}/{disability_id}"
            )
            if not sport_id or not disability_id or not _texto(adaptations):
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "Indica sport_id, disability_id y adaptations.",
                }
            return put_json(
                SPORTS_SERVICE_URL,
                f"/api/sport-disabilities/sport/{sport_id}/disability/{disability_id}",
                {
                    "sportId": sport_id,
                    "disabilityId": disability_id,
                    "adaptations": _texto(adaptations),
                },
            )

    if activa("eliminar_adaptacion"):

        @server.tool(
            name="eliminar_adaptacion",
            description=(
                "Elimina una adaptación deporte-discapacidad. "
                "Requiere confirmación."
            ),
        )
        def eliminar_adaptacion(sport_id: int, disability_id: int) -> dict[str, Any]:
            """Elimina la adaptación deporte-discapacidad (DELETE)."""
            print(
                f" [MCP Tool] Ejecutando eliminar_adaptacion: "
                f"{sport_id}/{disability_id}"
            )
            if not sport_id or not disability_id:
                return {
                    "success": False,
                    "via": "mcp",
                    "error": "Indica sport_id y disability_id.",
                }
            return delete_json(
                SPORTS_SERVICE_URL,
                f"/api/sport-disabilities/sport/{sport_id}/disability/{disability_id}",
            )
