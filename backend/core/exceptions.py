import logging
import re
import sqlite3
import traceback
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import (
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from django.db import (
    DatabaseError,
    IntegrityError,
    InterfaceError,
    OperationalError,
    ProgrammingError,
    close_old_connections,
)
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotAuthenticated,
    NotFound,
    ParseError,
    PermissionDenied as DRFPermissionDenied,
    Throttled,
    ValidationError as DRFValidationError,
)
from rest_framework.response import Response
from rest_framework.views import exception_handler
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

logger = logging.getLogger("core.exceptions")

EXACT_TRANSLATIONS = {
    "Authentication credentials were not provided.": "Debes iniciar sesión para realizar esta acción.",
    "Given token not valid for any token type": "Tu sesión venció o el token es inválido. Inicia sesión nuevamente.",
    "Token is invalid or expired": "Tu sesión venció. Inicia sesión nuevamente.",
    "Token is expired": "Tu sesión venció. Inicia sesión nuevamente.",
    "Invalid token.": "Token de sesión inválido. Inicia sesión nuevamente.",
    "User is inactive": "Tu usuario está inactivo. Contacta a Gerencia.",
    "User not found": "Usuario no encontrado.",
    "No active account found with the given credentials": "Usuario o contraseña incorrectos.",
    "Unable to log in with provided credentials.": "Usuario o contraseña incorrectos.",
    "You do not have permission to perform this action.": "No tienes permisos para realizar esta acción.",
    "Not found.": "El recurso solicitado no existe o fue eliminado.",
    "Invalid page.": "La página solicitada no existe.",
    "This field is required.": "Este campo es obligatorio.",
    "This field may not be blank.": "Este campo no puede estar vacío.",
    "This field may not be null.": "Este campo no puede estar vacío.",
    "Enter a valid number.": "Ingresa un número válido.",
    "A valid integer is required.": "Ingresa un número entero válido.",
    "Enter a valid email address.": "Ingresa un correo electrónico válido.",
    "Invalid pk": "El registro seleccionado no existe.",
}


def _translate_text(text: str) -> str:
    cleaned = text.strip()
    if cleaned in EXACT_TRANSLATIONS:
        return EXACT_TRANSLATIONS[cleaned]
    if cleaned.startswith("No ") and cleaned.endswith("matches the given query."):
        return "El recurso solicitado no existe o fue eliminado."
    if re.match(r'^Method "[A-Z]+" not allowed\.$', cleaned):
        return "Método no permitido para esta operación."
    if cleaned.startswith("Token ") and ("invalid" in cleaned.lower() or "expired" in cleaned.lower()):
        return "Tu sesión venció. Inicia sesión nuevamente."
    return text


def _translate_payload(data):
    if isinstance(data, dict):
        return {k: _translate_payload(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_translate_payload(item) for item in data]
    if isinstance(data, str):
        return _translate_text(data)
    return data


def generate_error_id() -> str:
    """Genera un identificador único de rastreo con formato ERR-YYYYMMDD-XXXX."""
    fecha = timezone.localdate().strftime("%Y%m%d")
    sufijo = uuid.uuid4().hex[:4].upper()
    return f"ERR-{fecha}-{sufijo}"


def is_admin_user(user) -> bool:
    """Determina de forma segura si el usuario es administrador o superusuario."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    if not getattr(user, "is_active", False):
        return False

    # Evitar consulta adicional a BD si el rol ya está en caché (crítico si la BD falló)
    state = getattr(user, "_state", None)
    fields_cache = getattr(state, "fields_cache", {}) if state is not None else {}
    if "role" in fields_cache:
        cached_role = fields_cache.get("role")
        return bool(cached_role is not None and getattr(cached_role, "code", None) == "admin")

    if getattr(user, "role_id", None) is None:
        return False

    try:
        return bool(user.is_admin_role())
    except Exception:
        return False


def should_include_admin_detail(user) -> bool:
    """Incluye diagnóstico técnico solo para administradores/superusuarios o cuando DEBUG=True."""
    return bool(getattr(settings, "DEBUG", False) or is_admin_user(user))


def _safe_close_old_connections() -> None:
    """Cierra conexiones obsoletas o dañadas de forma segura tras fallos transitorios de BD."""
    try:
        close_old_connections()
    except Exception:
        pass


def _extract_project_location(exc) -> dict:
    """Obtiene archivo, línea y función del último frame dentro del proyecto."""
    tb = getattr(exc, "__traceback__", None)
    if tb is None:
        return {"archivo": "N/A", "linea": 0, "funcion": "N/A"}

    frames = traceback.extract_tb(tb)
    if not frames:
        return {"archivo": "N/A", "linea": 0, "funcion": "N/A"}

    base_dir = Path(settings.BASE_DIR).resolve()
    excluded = {
        (base_dir / "core" / "exceptions.py").resolve(),
        (base_dir / "core" / "middleware.py").resolve(),
    }

    preferred_frame = None
    fallback_project_frame = None

    for frame in frames:
        try:
            frame_path = Path(frame.filename).resolve()
            frame_path.relative_to(base_dir)
        except Exception:
            continue
        fallback_project_frame = frame
        if frame_path not in excluded:
            preferred_frame = frame

    chosen = preferred_frame or fallback_project_frame or frames[-1]
    try:
        rel_path = str(Path(chosen.filename).resolve().relative_to(base_dir))
    except Exception:
        rel_path = chosen.filename

    return {
        "archivo": rel_path,
        "linea": chosen.lineno,
        "funcion": chosen.name,
    }


def _format_endpoint(request) -> str:
    if request is None:
        return "N/A"
    method = getattr(request, "method", "") or ""
    path = getattr(request, "path", "") or ""
    return f"{method} {path}".strip() or "N/A"


def _extract_detail_message(data, default: str) -> str:
    if isinstance(data, dict) and isinstance(data.get("detail"), str) and data["detail"].strip():
        return data["detail"].strip()
    if isinstance(data, list) and data and isinstance(data[0], str) and data[0].strip():
        return data[0].strip()
    return default


def _classify_exception(exc, translated_data=None):
    """
    Clasifica la excepción en:
    (http_status, tipo_error, mensaje_usuario, reintentable, causa_probable, accion_sugerida, is_db_error)
    """
    msg_lower = str(exc).lower()

    if isinstance(exc, (OperationalError, ProgrammingError, sqlite3.OperationalError)):
        if (
            "no such column" in msg_lower
            or "no such table" in msg_lower
            or "has no column named" in msg_lower
            or "unknown column" in msg_lower
            or ("does not exist" in msg_lower and ("column" in msg_lower or "relation" in msg_lower))
        ):
            return (
                500,
                "DB_MIGRATION_PENDING",
                "El sistema requiere una actualización de base de datos. Contacta al administrador.",
                False,
                "Falta aplicar una o más migraciones en la base de datos.",
                "Ejecuta 'python manage.py migrate' en el servidor y verifica el estado de las migraciones.",
                True,
            )

        if (
            "database is locked" in msg_lower
            or "database table is locked" in msg_lower
            or "deadlock" in msg_lower
            or "lock wait timeout" in msg_lower
            or "locked" in msg_lower
        ):
            _safe_close_old_connections()
            return (
                503,
                "DB_LOCKED",
                "La base de datos está ocupada temporalmente. Intenta de nuevo en unos segundos.",
                True,
                "Bloqueo concurrente temporal en SQLite (database is locked).",
                "Reintenta la operación en unos segundos; si persiste, revisa transacciones largas o procesos bloqueando la BD.",
                True,
            )

        if isinstance(exc, ProgrammingError) and not any(
            token in msg_lower
            for token in (
                "could not connect",
                "connection refused",
                "connection reset",
                "server closed the connection",
                "timeout",
                "timed out",
                "unable to open database file",
                "disk i/o error",
                "lost connection",
                "broken pipe",
                "gone away",
            )
        ):
            return (
                500,
                "APP_INTERNAL_ERROR",
                "Ocurrió un error interno de consulta en el servidor. Contacta a soporte.",
                False,
                "Error de programación SQL o consulta mal formada.",
                "Revisa la consulta SQL o el ORM en la ubicación indicada.",
                True,
            )

        _safe_close_old_connections()
        return (
            503,
            "DB_CONNECTION_ERROR",
            "No se pudo conectar temporalmente con la base de datos. Intenta de nuevo en unos segundos.",
            True,
            "Fallo transitorio o pérdida de conexión con la base de datos.",
            "Se limpiaron conexiones obsoletas. Reintenta la operación; si persiste, verifica el servicio y permisos del archivo de BD.",
            True,
        )

    if isinstance(exc, IntegrityError):
        return (
            409,
            "DB_INTEGRITY_ERROR",
            "No se pudo completar la operación por un conflicto de integridad o registro duplicado.",
            False,
            "Violación de restricción de unicidad, llave foránea o campo obligatorio en la BD.",
            "Verifica que no existan registros duplicados ni referencias faltantes antes de reintentar.",
            True,
        )

    if isinstance(exc, (InterfaceError, DatabaseError)):
        _safe_close_old_connections()
        return (
            503,
            "DB_CONNECTION_ERROR",
            "No se pudo conectar temporalmente con la base de datos. Intenta de nuevo en unos segundos.",
            True,
            "Fallo transitorio o pérdida de conexión con la base de datos.",
            "Se limpiaron conexiones obsoletas. Reintenta la operación; si persiste, verifica el servicio y permisos del archivo de BD.",
            True,
        )

    if isinstance(exc, (AuthenticationFailed, NotAuthenticated, InvalidToken, TokenError)):
        mensaje = _extract_detail_message(
            translated_data,
            "Tu sesión venció o las credenciales no son válidas. Inicia sesión nuevamente.",
        )
        return (
            401,
            "AUTH_EXPIRED",
            mensaje,
            False,
            "Credenciales ausentes, token expirado, inválido o sesión reemplazada.",
            "El usuario debe iniciar sesión nuevamente para obtener un token válido.",
            False,
        )

    if isinstance(exc, (DRFPermissionDenied, DjangoPermissionDenied)):
        mensaje = _extract_detail_message(
            translated_data,
            "No tienes permisos para realizar esta acción.",
        )
        return (
            403,
            "PERMISSION_DENIED",
            mensaje,
            False,
            "El usuario autenticado no cuenta con los permisos o rol requerido.",
            "Verifica el rol y los permisos asignados al usuario si debería tener acceso.",
            False,
        )

    if isinstance(exc, (Http404, NotFound)):
        return (
            404,
            "NOT_FOUND",
            "El recurso solicitado no existe o fue eliminado.",
            False,
            "La ruta o registro solicitado no existe en el sistema.",
            "Verifica el identificador del recurso o la URL solicitada.",
            False,
        )

    if isinstance(exc, (DRFValidationError, ParseError)):
        mensaje = _extract_detail_message(
            translated_data,
            "Los datos enviados no son válidos. Revisa los campos ingresados.",
        )
        return (
            400,
            "VALIDATION_ERROR",
            mensaje,
            False,
            "Los datos de entrada no superaron las validaciones del serializer o endpoint.",
            "Revisa el formato y los valores obligatorios enviados en la petición.",
            False,
        )

    if isinstance(exc, DjangoValidationError):
        msg = " ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
        return (
            400,
            "VALIDATION_ERROR",
            _translate_text(msg) or "Los datos enviados no son válidos.",
            False,
            "Error de validación de modelo o dominio en Django.",
            "Revisa las reglas de validación del modelo afectado.",
            False,
        )

    if isinstance(exc, Throttled):
        wait_s = int(exc.wait) + 1 if exc.wait is not None else 60
        return (
            429,
            "PERMISSION_DENIED",
            f"Demasiados intentos fallidos. Espera {wait_s} segundos antes de reintentar.",
            True,
            "Se superó el límite de peticiones permitido (rate limit).",
            "Esperar el tiempo indicado en Retry-After antes de reintentar.",
            False,
        )

    if isinstance(exc, APIException):
        status_code = getattr(exc, "status_code", 400) or 400
        if status_code == 401:
            tipo = "AUTH_EXPIRED"
        elif status_code in (403, 429):
            tipo = "PERMISSION_DENIED"
        elif status_code == 404:
            tipo = "NOT_FOUND"
        elif 400 <= status_code < 500:
            tipo = "VALIDATION_ERROR"
        else:
            tipo = "APP_INTERNAL_ERROR"
        mensaje = _extract_detail_message(
            translated_data,
            "No se pudo procesar la solicitud.",
        )
        return (
            status_code,
            tipo,
            mensaje,
            False,
            f"Excepción de API ({exc.__class__.__name__}) con código HTTP {status_code}.",
            "Revisa el detalle de la solicitud o la configuración del endpoint.",
            False,
        )

    return (
        500,
        "APP_INTERNAL_ERROR",
        "Ocurrió un error interno inesperado en el servidor. Intenta de nuevo o contacta a soporte.",
        False,
        f"Excepción no controlada ({exc.__class__.__name__}) en la lógica de la aplicación.",
        "Revisa el archivo, línea y traza en el log del servidor usando el error_id.",
        False,
    )


def build_error_payload(exc, request=None, extra_errors=None, translated_data=None):
    """Construye el JSON estándar de error y registra en el log fallos 500 o de BD."""
    error_id = generate_error_id()
    (
        http_status,
        tipo_error,
        mensaje_usuario,
        reintentable,
        causa_probable,
        accion_sugerida,
        is_db_error,
    ) = _classify_exception(exc, translated_data=translated_data)

    endpoint = _format_endpoint(request)
    ubicacion = _extract_project_location(exc)

    payload = {
        "error_id": error_id,
        "tipo_error": tipo_error,
        "mensaje_usuario": mensaje_usuario,
        "reintentable": reintentable,
        "detail": mensaje_usuario,
    }

    if extra_errors is not None:
        payload["errores"] = extra_errors

    if hasattr(exc, "get_codes") and exc.get_codes() == "SESSION_REPLACED":
        payload["code"] = "SESSION_REPLACED"

    user = getattr(request, "user", None) if request is not None else None
    if should_include_admin_detail(user):
        payload["detalle_admin"] = {
            "endpoint": endpoint,
            "excepcion": f"{exc.__class__.__name__}: {exc}",
            "ubicacion": ubicacion,
            "causa_probable": causa_probable,
            "accion_sugerida": accion_sugerida,
        }

    if http_status >= 500 or is_db_error:
        logger.error(
            "[%s] %s en %s (%s:%s en %s): %s",
            error_id,
            tipo_error,
            endpoint,
            ubicacion["archivo"],
            ubicacion["linea"],
            ubicacion["funcion"],
            exc,
            exc_info=(type(exc), exc, exc.__traceback__),
        )

    return payload, http_status


def custom_exception_handler(exc, context):
    """Manejador global de excepciones para Django REST Framework."""
    request = context.get("request") if isinstance(context, dict) else None
    response = exception_handler(exc, context)

    translated_data = None
    headers = {}
    extra_errors = None

    if response is not None:
        translated_data = _translate_payload(response.data)
        headers = dict(getattr(response, "headers", {}) or {})
        if isinstance(exc, (DRFValidationError, ParseError)):
            extra_errors = translated_data
    elif isinstance(exc, Throttled):
        wait_s = int(exc.wait) + 1 if exc.wait is not None else 60
        headers["Retry-After"] = str(wait_s)

    payload, http_status = build_error_payload(
        exc,
        request=request,
        extra_errors=extra_errors,
        translated_data=translated_data,
    )
    return Response(payload, status=http_status, headers=headers)
