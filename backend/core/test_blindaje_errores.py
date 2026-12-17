import logging
import re
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import IntegrityError, OperationalError
from django.http import Http404, JsonResponse
from django.test import override_settings
from django.urls import path
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.test import APIClient, APITestCase
from rest_framework.views import APIView

from accounts.models import Role, RoleCode, User
from config.urls import urlpatterns as base_urlpatterns

ERROR_ID_REGEX = re.compile(r"^ERR-\d{8}-[0-9A-F]{4}$")


class _RaiseMigrationOperationalErrorView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        raise OperationalError("no such column: distribucion_ruta.nueva_col")


class _RaiseLockedErrorView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        raise OperationalError("database is locked")


class _RaiseIntegrityErrorView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        raise IntegrityError("UNIQUE constraint failed: clientes_cliente.rtn")


class _RaiseZeroDivisionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return JsonResponse({"val": 1 / 0})


class _RaiseAttributeErrorView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        obj = None
        return JsonResponse({"val": obj.inexistente})


class _RaiseValidationErrorView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        raise DRFValidationError({"nombre": ["This field is required."]})


class _RaisePermissionDeniedView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        raise DjangoPermissionDenied("No permitido")


class _RaiseNotFoundView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        raise Http404("No encontrado")


def _non_drf_bug_view(request):
    raise ZeroDivisionError("fallo fuera de DRF")


urlpatterns = [
    path("api/test-blindaje/migration-error/", _RaiseMigrationOperationalErrorView.as_view()),
    path("api/test-blindaje/db-locked/", _RaiseLockedErrorView.as_view()),
    path("api/test-blindaje/integrity-error/", _RaiseIntegrityErrorView.as_view()),
    path("api/test-blindaje/zero-div/", _RaiseZeroDivisionView.as_view()),
    path("api/test-blindaje/attr-error/", _RaiseAttributeErrorView.as_view()),
    path("api/test-blindaje/validation-error/", _RaiseValidationErrorView.as_view()),
    path("api/test-blindaje/permission-denied/", _RaisePermissionDeniedView.as_view()),
    path("api/test-blindaje/not-found/", _RaiseNotFoundView.as_view()),
    path("api/test-blindaje/non-drf-bug/", _non_drf_bug_view),
    *base_urlpatterns,
]


@override_settings(ROOT_URLCONF="core.test_blindaje_errores", DEBUG=False)
class BlindajeErroresTests(APITestCase):
    def setUp(self):
        self.role_admin, _ = Role.objects.get_or_create(
            code=RoleCode.ADMIN,
            defaults={
                "name": "Administrador",
                "summary": "Admin",
                "description": "Acceso total",
            },
        )
        self.role_vendedor, _ = Role.objects.get_or_create(
            code=RoleCode.VENDEDOR,
            defaults={
                "name": "Vendedor",
                "summary": "Vendedor",
                "description": "Ventas",
            },
        )
        self.admin_user = User.objects.create_user(
            username="admin_blindaje",
            password="Password123!",
            role=self.role_admin,
            is_staff=True,
        )
        self.vendedor_user = User.objects.create_user(
            username="vendedor_blindaje",
            password="Password123!",
            role=self.role_vendedor,
        )
        self.admin_client = APIClient()
        self.admin_client.force_authenticate(user=self.admin_user)
        self.vendedor_client = APIClient()
        self.vendedor_client.force_authenticate(user=self.vendedor_user)

    def _assert_standard_error_shape(self, data):
        self.assertRegex(data.get("error_id", ""), ERROR_ID_REGEX)
        self.assertIn("tipo_error", data)
        self.assertTrue(isinstance(data.get("mensaje_usuario"), str) and data["mensaje_usuario"].strip())
        self.assertIn("reintentable", data)
        self.assertIsInstance(data["reintentable"], bool)

    def _assert_admin_detail_shape(self, data):
        self.assertIn("detalle_admin", data)
        detalle = data["detalle_admin"]
        for key in ("endpoint", "excepcion", "ubicacion", "causa_probable", "accion_sugerida"):
            self.assertIn(key, detalle)
        ubicacion = detalle["ubicacion"]
        self.assertIn("archivo", ubicacion)
        self.assertIn("linea", ubicacion)
        self.assertIn("funcion", ubicacion)

    def test_sqlite_timeout_is_20_seconds(self):
        self.assertEqual(settings.DATABASES["default"]["OPTIONS"]["timeout"], 20)

    def test_migration_pending_error_admin_vs_vendedor_and_logged(self):
        with self.assertLogs("core.exceptions", level=logging.ERROR) as cm:
            resp_admin = self.admin_client.get("/api/test-blindaje/migration-error/")

        self.assertEqual(resp_admin.status_code, 500)
        data_admin = resp_admin.json()
        self._assert_standard_error_shape(data_admin)
        self.assertEqual(data_admin["tipo_error"], "DB_MIGRATION_PENDING")
        self.assertFalse(data_admin["reintentable"])
        self._assert_admin_detail_shape(data_admin)
        self.assertIn("OperationalError", data_admin["detalle_admin"]["excepcion"])
        self.assertTrue(any(data_admin["error_id"] in line for line in cm.output))

        resp_vend = self.vendedor_client.get("/api/test-blindaje/migration-error/")
        self.assertEqual(resp_vend.status_code, 500)
        data_vend = resp_vend.json()
        self._assert_standard_error_shape(data_vend)
        self.assertEqual(data_vend["tipo_error"], "DB_MIGRATION_PENDING")
        self.assertFalse(data_vend["reintentable"])
        self.assertNotIn("detalle_admin", data_vend)
        self.assertNotIn("no such column", data_vend["mensaje_usuario"].lower())

    def test_db_locked_error_is_retryable_and_closes_old_connections(self):
        with patch("core.exceptions.close_old_connections") as mock_close:
            resp_admin = self.admin_client.get("/api/test-blindaje/db-locked/")
            self.assertEqual(mock_close.call_count, 1)

        self.assertEqual(resp_admin.status_code, 503)
        data_admin = resp_admin.json()
        self._assert_standard_error_shape(data_admin)
        self.assertEqual(data_admin["tipo_error"], "DB_LOCKED")
        self.assertTrue(data_admin["reintentable"])
        self._assert_admin_detail_shape(data_admin)

        resp_vend = self.vendedor_client.get("/api/test-blindaje/db-locked/")
        self.assertEqual(resp_vend.status_code, 503)
        data_vend = resp_vend.json()
        self._assert_standard_error_shape(data_vend)
        self.assertEqual(data_vend["tipo_error"], "DB_LOCKED")
        self.assertTrue(data_vend["reintentable"])
        self.assertNotIn("detalle_admin", data_vend)

    def test_integrity_error_returns_db_integrity_error(self):
        resp_admin = self.admin_client.post("/api/test-blindaje/integrity-error/", {})
        self.assertEqual(resp_admin.status_code, 409)
        data_admin = resp_admin.json()
        self._assert_standard_error_shape(data_admin)
        self.assertEqual(data_admin["tipo_error"], "DB_INTEGRITY_ERROR")
        self.assertFalse(data_admin["reintentable"])
        self._assert_admin_detail_shape(data_admin)

        resp_vend = self.vendedor_client.post("/api/test-blindaje/integrity-error/", {})
        self.assertEqual(resp_vend.status_code, 409)
        data_vend = resp_vend.json()
        self._assert_standard_error_shape(data_vend)
        self.assertEqual(data_vend["tipo_error"], "DB_INTEGRITY_ERROR")
        self.assertFalse(data_vend["reintentable"])
        self.assertNotIn("detalle_admin", data_vend)

    def test_internal_bugs_zero_division_and_attribute_error(self):
        resp_zero_admin = self.admin_client.get("/api/test-blindaje/zero-div/")
        self.assertEqual(resp_zero_admin.status_code, 500)
        data_zero_admin = resp_zero_admin.json()
        self._assert_standard_error_shape(data_zero_admin)
        self.assertEqual(data_zero_admin["tipo_error"], "APP_INTERNAL_ERROR")
        self.assertFalse(data_zero_admin["reintentable"])
        self._assert_admin_detail_shape(data_zero_admin)
        self.assertIn("ZeroDivisionError", data_zero_admin["detalle_admin"]["excepcion"])
        self.assertIn("test_blindaje_errores.py", data_zero_admin["detalle_admin"]["ubicacion"]["archivo"])
        self.assertGreater(data_zero_admin["detalle_admin"]["ubicacion"]["linea"], 0)

        resp_zero_vend = self.vendedor_client.get("/api/test-blindaje/zero-div/")
        self.assertEqual(resp_zero_vend.status_code, 500)
        self.assertNotIn("detalle_admin", resp_zero_vend.json())

        resp_attr_admin = self.admin_client.get("/api/test-blindaje/attr-error/")
        self.assertEqual(resp_attr_admin.status_code, 500)
        data_attr_admin = resp_attr_admin.json()
        self._assert_standard_error_shape(data_attr_admin)
        self.assertEqual(data_attr_admin["tipo_error"], "APP_INTERNAL_ERROR")
        self._assert_admin_detail_shape(data_attr_admin)
        self.assertIn("AttributeError", data_attr_admin["detalle_admin"]["excepcion"])

    def test_middleware_handles_non_drf_exception_and_debug_flag(self):
        client_vendedor = APIClient()
        client_vendedor.force_login(self.vendedor_user)
        resp_vend = client_vendedor.get("/api/test-blindaje/non-drf-bug/")
        self.assertEqual(resp_vend.status_code, 500)
        data_vend = resp_vend.json()
        self._assert_standard_error_shape(data_vend)
        self.assertEqual(data_vend["tipo_error"], "APP_INTERNAL_ERROR")
        self.assertNotIn("detalle_admin", data_vend)

        with override_settings(DEBUG=True):
            resp_debug = client_vendedor.get("/api/test-blindaje/non-drf-bug/")
            self.assertEqual(resp_debug.status_code, 500)
            self._assert_admin_detail_shape(resp_debug.json())

    def test_standard_http_400_401_403_404_errors(self):
        resp_400 = self.vendedor_client.post("/api/test-blindaje/validation-error/", {})
        self.assertEqual(resp_400.status_code, 400)
        data_400 = resp_400.json()
        self._assert_standard_error_shape(data_400)
        self.assertEqual(data_400["tipo_error"], "VALIDATION_ERROR")
        self.assertFalse(data_400["reintentable"])
        self.assertNotIn("detalle_admin", data_400)

        anon = APIClient()
        resp_401 = anon.get("/api/test-blindaje/not-found/")
        self.assertEqual(resp_401.status_code, 401)
        data_401 = resp_401.json()
        self._assert_standard_error_shape(data_401)
        self.assertEqual(data_401["tipo_error"], "AUTH_EXPIRED")
        self.assertFalse(data_401["reintentable"])

        resp_403 = self.vendedor_client.get("/api/test-blindaje/permission-denied/")
        self.assertEqual(resp_403.status_code, 403)
        data_403 = resp_403.json()
        self._assert_standard_error_shape(data_403)
        self.assertEqual(data_403["tipo_error"], "PERMISSION_DENIED")
        self.assertFalse(data_403["reintentable"])

        resp_404 = self.vendedor_client.get("/api/test-blindaje/not-found/")
        self.assertEqual(resp_404.status_code, 404)
        data_404 = resp_404.json()
        self._assert_standard_error_shape(data_404)
        self.assertEqual(data_404["tipo_error"], "NOT_FOUND")
        self.assertFalse(data_404["reintentable"])

    def test_health_endpoint_ok_pending_migrations_and_db_error(self):
        anon = APIClient()
        resp_anon = anon.get("/api/health/")
        self.assertEqual(resp_anon.status_code, 200)
        self.assertEqual(resp_anon.json(), {"status": "ok"})

        resp_vend = self.vendedor_client.get("/api/health/")
        self.assertEqual(resp_vend.status_code, 200)
        self.assertEqual(resp_vend.json(), {"status": "ok"})

        resp_admin = self.admin_client.get("/api/health/")
        self.assertEqual(resp_admin.status_code, 200)
        data_admin = resp_admin.json()
        self.assertEqual(data_admin["status"], "ok")
        self.assertTrue(data_admin["detalle_admin"]["db_conectada"])
        self.assertEqual(data_admin["detalle_admin"]["migraciones_pendientes"], [])

        fake_mig = MagicMock()
        fake_mig.app_label = "distribucion"
        fake_mig.name = "0099_fake"
        with patch("core.views.MigrationExecutor") as mock_exec:
            instance = mock_exec.return_value
            instance.loader.graph.leaf_nodes.return_value = []
            instance.migration_plan.return_value = [(fake_mig, False)]

            resp_pend_vend = self.vendedor_client.get("/api/health/")
            self.assertEqual(resp_pend_vend.status_code, 503)
            self.assertEqual(resp_pend_vend.json()["tipo_error"], "DB_MIGRATION_PENDING")
            self.assertNotIn("detalle_admin", resp_pend_vend.json())

            resp_pend_admin = self.admin_client.get("/api/health/")
            self.assertEqual(resp_pend_admin.status_code, 503)
            self.assertEqual(resp_pend_admin.json()["tipo_error"], "DB_MIGRATION_PENDING")
            self.assertEqual(
                resp_pend_admin.json()["detalle_admin"]["migraciones_pendientes"],
                ["distribucion.0099_fake"],
            )

        with patch("core.views.connection.cursor", side_effect=OperationalError("unable to open database file")):
            resp_err_admin = self.admin_client.get("/api/health/")
            self.assertEqual(resp_err_admin.status_code, 503)
            data_err = resp_err_admin.json()
            self._assert_standard_error_shape(data_err)
            self.assertEqual(data_err["tipo_error"], "DB_CONNECTION_ERROR")
            self.assertTrue(data_err["reintentable"])
            self.assertIn("detalle_admin", data_err)
