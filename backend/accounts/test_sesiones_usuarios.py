from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import AuditLog, User
from accounts.seed import DEMO_PASSWORD


class SesionesUsuariosTests(TestCase):
    def setUp(self):
        cache.clear()
        call_command("seed_roles")

    def tearDown(self):
        cache.clear()

    def test_ciclo_login_logout_login_no_reporta_sesion_reemplazada(self):
        cli = APIClient()
        res1 = cli.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res1.status_code, 200, res1.data)
        self.assertFalse(res1.data["replaced_previous_session"])

        cli.credentials(HTTP_AUTHORIZATION=f"Bearer {res1.data['access']}")
        res_out = cli.post("/api/auth/logout/", {"refresh": res1.data["refresh"]}, format="json")
        self.assertEqual(res_out.status_code, 200)

        cli2 = APIClient()
        res2 = cli2.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res2.status_code, 200, res2.data)
        self.assertFalse(res2.data["replaced_previous_session"])

    def test_segundo_login_sin_logout_reemplaza_sesion_y_devuelve_401_session_replaced(self):
        cli1 = APIClient()
        res1 = cli1.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res1.status_code, 200, res1.data)
        self.assertFalse(res1.data["replaced_previous_session"])
        access1 = res1.data["access"]

        # Segundo login sin haber cerrado la sesión 1
        cli2 = APIClient()
        res2 = cli2.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res2.status_code, 200, res2.data)
        self.assertTrue(res2.data["replaced_previous_session"])

        # Queda registrado en auditoría
        self.assertTrue(
            AuditLog.objects.filter(
                accion="LOGIN_REEMPLAZA_SESION",
                referencia="facturacion",
            ).exists()
        )

        # La sesión vieja recibe 401 con code="SESSION_REPLACED"
        cli1.credentials(HTTP_AUTHORIZATION=f"Bearer {access1}")
        res_old = cli1.get("/api/auth/me/")
        self.assertEqual(res_old.status_code, 401, res_old.data)
        self.assertEqual(res_old.data.get("code"), "SESSION_REPLACED")

        # La sesión nueva sigue funcionando
        cli2.credentials(HTTP_AUTHORIZATION=f"Bearer {res2.data['access']}")
        res_new = cli2.get("/api/auth/me/")
        self.assertEqual(res_new.status_code, 200, res_new.data)

    def test_usuarios_distintos_pueden_tener_sesiones_simultaneas(self):
        usuarios = ["admin", "gerencia", "contador", "facturacion", "caja_pulperias", "inventario", "vendedor", "chequeo"]
        for uname in usuarios:
            cli = APIClient()
            res = cli.post(
                "/api/auth/login/",
                {"username": uname, "password": DEMO_PASSWORD},
                format="json",
            )
            self.assertEqual(res.status_code, 200, f"Falló login para {uname}: {res.data}")

    def test_desactivar_usuario_revoca_y_libera_sesion(self):
        cli_user = APIClient()
        res_login = cli_user.post(
            "/api/auth/login/",
            {"username": "bodega2", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res_login.status_code, 200)
        cli_user.credentials(HTTP_AUTHORIZATION=f"Bearer {res_login.data['access']}")

        # Admin desactiva a bodega2
        admin = User.objects.get(username="admin")
        cli_admin = APIClient()
        cli_admin.force_authenticate(user=admin)
        bodega2 = User.objects.get(username="bodega2")
        res_patch = cli_admin.patch(
            f"/api/usuarios/{bodega2.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(res_patch.status_code, 200)

        # El token anterior queda revocado
        res_me = cli_user.get("/api/auth/me/")
        self.assertEqual(res_me.status_code, 401)
