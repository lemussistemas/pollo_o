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

    def test_mismo_usuario_no_puede_iniciar_sesion_dos_veces_sin_cerrar(self):
        cli1 = APIClient()
        res1 = cli1.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res1.status_code, 200, res1.data)
        access1 = res1.data["access"]
        refresh1 = res1.data["refresh"]

        # Segundo intento con el mismo usuario mientras la sesión 1 sigue abierta
        cli2 = APIClient()
        res2 = cli2.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res2.status_code, 409, res2.data)
        self.assertIn("ya hay una sesión abierta", res2.data["detail"].lower())

        # Queda registrado en auditoría
        self.assertTrue(
            AuditLog.objects.filter(
                accion="LOGIN_BLOQUEADO_SESION_ACTIVA",
                referencia="facturacion",
            ).exists()
        )

        # Al cerrar la sesión 1, ya puede iniciar sesión nuevamente
        cli1.credentials(HTTP_AUTHORIZATION=f"Bearer {access1}")
        res_out = cli1.post("/api/auth/logout/", {"refresh": refresh1}, format="json")
        self.assertEqual(res_out.status_code, 200)

        res3 = cli2.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res3.status_code, 200, res3.data)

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
