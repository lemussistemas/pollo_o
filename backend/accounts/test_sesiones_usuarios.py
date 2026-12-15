from datetime import timedelta

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog, SessionTakeoverRequest, User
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

    def test_takeover_keep_old_rechaza_nuevo_login_y_crea_alerta(self):
        cli1 = APIClient()
        res1 = cli1.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res1.status_code, 200, res1.data)
        cli1.credentials(HTTP_AUTHORIZATION=f"Bearer {res1.data['access']}")

        cli2 = APIClient()
        res2 = cli2.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res2.status_code, 202, res2.data)
        self.assertEqual(res2.data["status"], "TAKEOVER_PENDING")
        req_id = res2.data["request_id"]
        challenge = res2.data["challenge_token"]

        # Sesión vieja ve solicitud pendiente
        status_old = cli1.get("/api/auth/session-status/")
        self.assertEqual(status_old.status_code, 200)
        self.assertTrue(status_old.data["pending"])
        self.assertEqual(status_old.data["request_id"], req_id)

        # Sesión vieja elige KEEP_OLD
        resp = cli1.post(f"/api/auth/takeover/{req_id}/respond/", {"action": "KEEP_OLD"}, format="json")
        self.assertEqual(resp.status_code, 200)

        # Sesión nueva recibe 403 Forbidden
        poll_new = cli2.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id, "challenge_token": challenge},
            format="json",
        )
        self.assertEqual(poll_new.status_code, 403, poll_new.data)

        # Sesión vieja sigue funcionando
        self.assertEqual(cli1.get("/api/auth/me/").status_code, 200)

        # Se creó alerta de seguridad para el administrador
        self.assertTrue(
            AuditLog.objects.filter(
                accion="ALERTA_SEGURIDAD_ACCESO_RECHAZADO",
                referencia="facturacion",
            ).exists()
        )

    def test_takeover_use_new_aprueba_nuevo_login_y_cierra_viejo(self):
        cli1 = APIClient()
        res1 = cli1.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res1.status_code, 200, res1.data)
        cli1.credentials(HTTP_AUTHORIZATION=f"Bearer {res1.data['access']}")

        cli2 = APIClient()
        res2 = cli2.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res2.status_code, 202, res2.data)
        req_id = res2.data["request_id"]
        challenge = res2.data["challenge_token"]

        # Sesión vieja elige USE_NEW
        resp = cli1.post(f"/api/auth/takeover/{req_id}/respond/", {"action": "USE_NEW"}, format="json")
        self.assertEqual(resp.status_code, 200)

        # Sesión nueva obtiene JWTs
        poll_new = cli2.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id, "challenge_token": challenge},
            format="json",
        )
        self.assertEqual(poll_new.status_code, 200, poll_new.data)
        self.assertIn("access", poll_new.data)

        # Sesión vieja recibe 401 SESSION_REPLACED
        res_old = cli1.get("/api/auth/me/")
        self.assertEqual(res_old.status_code, 401)
        self.assertEqual(res_old.data.get("code"), "SESSION_REPLACED")

    def test_takeover_expira_8_segundos_aprueba_nuevo_e_invalida_viejo(self):
        cli1 = APIClient()
        res1 = cli1.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res1.status_code, 200, res1.data)
        cli1.credentials(HTTP_AUTHORIZATION=f"Bearer {res1.data['access']}")

        cli2 = APIClient()
        res2 = cli2.post(
            "/api/auth/login/",
            {"username": "facturacion", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res2.status_code, 202, res2.data)
        req_id = res2.data["request_id"]
        challenge = res2.data["challenge_token"]

        # Simular que ya vencieron los 8 segundos sin respuesta
        SessionTakeoverRequest.objects.filter(pk=req_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        poll_new = cli2.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id, "challenge_token": challenge},
            format="json",
        )
        self.assertEqual(poll_new.status_code, 200, poll_new.data)
        self.assertIn("access", poll_new.data)

        res_old = cli1.get("/api/auth/me/")
        self.assertEqual(res_old.status_code, 401)
        self.assertEqual(res_old.data.get("code"), "SESSION_REPLACED")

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
