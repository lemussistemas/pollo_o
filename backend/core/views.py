import logging

from django.db import DatabaseError, InterfaceError, OperationalError, connection
from django.db.migrations.executor import MigrationExecutor
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from accounts.authentication import PolloJWTAuthentication
from core.exceptions import (
    _extract_project_location,
    _safe_close_old_connections,
    generate_error_id,
    is_admin_user,
)

logger = logging.getLogger("core.exceptions")


class HealthCheckView(APIView):
    """Verifica conexión a la base de datos y estado de migraciones pendientes."""

    permission_classes = [AllowAny]
    authentication_classes = [PolloJWTAuthentication, SessionAuthentication]

    def perform_authentication(self, request):
        try:
            super().perform_authentication(request)
        except (AuthenticationFailed, InvalidToken, TokenError):
            pass

    def get(self, request):
        is_admin = is_admin_user(getattr(request, "user", None))

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except (OperationalError, InterfaceError, DatabaseError) as exc:
            _safe_close_old_connections()
            error_id = generate_error_id()
            ubicacion = _extract_project_location(exc)
            logger.error(
                "[%s] DB_CONNECTION_ERROR en GET /api/health/ (%s:%s en %s): %s",
                error_id,
                ubicacion["archivo"],
                ubicacion["linea"],
                ubicacion["funcion"],
                exc,
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            payload = {
                "status": "error",
                "error_id": error_id,
                "tipo_error": "DB_CONNECTION_ERROR",
                "mensaje_usuario": "No se pudo conectar con la base de datos. Intenta de nuevo en unos segundos.",
                "reintentable": True,
            }
            if is_admin:
                payload["detalle_admin"] = {
                    "endpoint": "GET /api/health/",
                    "excepcion": f"{exc.__class__.__name__}: {exc}",
                    "ubicacion": ubicacion,
                    "causa_probable": "La base de datos no respondió al ping de salud.",
                    "accion_sugerida": "Verifica el archivo o servicio de base de datos y revisa conexiones obsoletas.",
                    "db_conectada": False,
                }
            return Response(payload, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        try:
            executor = MigrationExecutor(connection)
            targets = executor.loader.graph.leaf_nodes()
            plan = executor.migration_plan(targets)
            pending = [f"{mig.app_label}.{mig.name}" for mig, _ in plan]
        except (OperationalError, InterfaceError, DatabaseError) as exc:
            _safe_close_old_connections()
            error_id = generate_error_id()
            logger.error(
                "[%s] DB_CONNECTION_ERROR al verificar migraciones en GET /api/health/: %s",
                error_id,
                exc,
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            payload = {
                "status": "error",
                "error_id": error_id,
                "tipo_error": "DB_CONNECTION_ERROR",
                "mensaje_usuario": "No se pudo verificar el estado de la base de datos. Intenta de nuevo en unos segundos.",
                "reintentable": True,
            }
            if is_admin:
                payload["detalle_admin"] = {
                    "endpoint": "GET /api/health/",
                    "excepcion": f"{exc.__class__.__name__}: {exc}",
                    "ubicacion": _extract_project_location(exc),
                    "causa_probable": "Error de BD al consultar la tabla de migraciones.",
                    "accion_sugerida": "Revisa la integridad y permisos de la base de datos.",
                    "db_conectada": False,
                }
            return Response(payload, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        if pending:
            error_id = generate_error_id()
            logger.error(
                "[%s] DB_MIGRATION_PENDING en GET /api/health/: %d migraciones pendientes (%s)",
                error_id,
                len(pending),
                ", ".join(pending[:10]),
            )
            payload = {
                "status": "degraded",
                "error_id": error_id,
                "tipo_error": "DB_MIGRATION_PENDING",
                "mensaje_usuario": "El sistema tiene migraciones de base de datos pendientes.",
                "reintentable": False,
            }
            if is_admin:
                payload["detalle_admin"] = {
                    "db_conectada": True,
                    "migraciones_pendientes": pending,
                    "total_migraciones_pendientes": len(pending),
                    "accion_sugerida": "Ejecuta 'python manage.py migrate' en el servidor.",
                }
            return Response(payload, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        payload = {"status": "ok"}
        if is_admin:
            payload["detalle_admin"] = {
                "db_conectada": True,
                "migraciones_pendientes": [],
                "total_migraciones_pendientes": 0,
                "motor_bd": connection.vendor,
            }
        return Response(payload, status=status.HTTP_200_OK)
