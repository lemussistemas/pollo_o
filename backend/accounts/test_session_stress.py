from datetime import timedelta

from django.core.cache import cache
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import AuditLog, SessionTakeoverRequest, User
from accounts.seed import DEMO_PASSWORD


class SessionStressTests(APITestCase):
    def setUp(self):
        cache.clear()
        call_command("seed_roles")

    def tearDown(self):
        cache.clear()

    def _login(self, client=None, username="facturacion"):
        cli = client or self.client_class()
        return cli, cli.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )

    def test_1_ciclo_rapido_login_logout_login_x5(self):
        for i in range(5):
            cli, res = self._login()
            self.assertEqual(res.status_code, 200, f"Ciclo {i}: {res.data}")
            self.assertFalse(res.data["replaced_previous_session"])

            access = res.data["access"]
            refresh = res.data["refresh"]
            cli.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

            me_res = cli.get("/api/auth/me/")
            self.assertEqual(me_res.status_code, 200, me_res.data)

            logout_res = cli.post("/api/auth/logout/", {"refresh": refresh}, format="json")
            self.assertEqual(logout_res.status_code, 200, logout_res.data)

            # Token viejo debe quedar invalidado inmediatamente tras el logout
            old_me = cli.get("/api/auth/me/")
            self.assertEqual(old_me.status_code, 401, old_me.data)

            # El siguiente login no debe disparar 202 TAKEOVER_PENDING
            cli_next, res_next = self._login()
            self.assertEqual(res_next.status_code, 200, f"Post-logout ciclo {i}: {res_next.data}")
            self.assertFalse(res_next.data["replaced_previous_session"])
            cli_next.credentials(HTTP_AUTHORIZATION=f"Bearer {res_next.data['access']}")
            cli_next.post("/api/auth/logout/", {"refresh": res_next.data["refresh"]}, format="json")

    def test_2_doble_login_simultaneo_desde_cero(self):
        cli1, res1 = self._login()
        cli2, res2 = self._login()

        self.assertNotIn(res1.status_code, (500,))
        self.assertNotIn(res2.status_code, (500,))
        self.assertEqual(res1.status_code, 200, res1.data)
        self.assertEqual(res2.status_code, 202, res2.data)
        self.assertEqual(res2.data["status"], "TAKEOVER_PENDING")

        # Solo la primera sesión está activa y válida en este punto
        cli1.credentials(HTTP_AUTHORIZATION=f"Bearer {res1.data['access']}")
        self.assertEqual(cli1.get("/api/auth/me/").status_code, 200)

    def test_3_sesion_sobre_sesion_tres_caminos(self):
        # Camino A: KEEP_OLD
        cli_a, res_a = self._login()
        self.assertEqual(res_a.status_code, 200, res_a.data)
        cli_a.credentials(HTTP_AUTHORIZATION=f"Bearer {res_a.data['access']}")

        cli_b, res_b = self._login()
        self.assertEqual(res_b.status_code, 202, res_b.data)
        req_id = res_b.data["request_id"]
        challenge = res_b.data["challenge_token"]

        resp_keep = cli_a.post(
            f"/api/auth/takeover/{req_id}/respond/",
            {"action": "KEEP_OLD"},
            format="json",
        )
        self.assertEqual(resp_keep.status_code, 200, resp_keep.data)

        poll_b = cli_b.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id, "challenge_token": challenge},
            format="json",
        )
        self.assertEqual(poll_b.status_code, 403, poll_b.data)
        self.assertEqual(cli_a.get("/api/auth/me/").status_code, 200)
        self.assertTrue(
            AuditLog.objects.filter(
                accion="ALERTA_SEGURIDAD_ACCESO_RECHAZADO",
                referencia="facturacion",
            ).exists()
        )

        # Camino B: USE_NEW
        cli_c, res_c = self._login()
        self.assertEqual(res_c.status_code, 202, res_c.data)
        req_id_2 = res_c.data["request_id"]
        challenge_2 = res_c.data["challenge_token"]

        resp_use = cli_a.post(
            f"/api/auth/takeover/{req_id_2}/respond/",
            {"action": "USE_NEW"},
            format="json",
        )
        self.assertEqual(resp_use.status_code, 200, resp_use.data)

        poll_c = cli_c.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id_2, "challenge_token": challenge_2},
            format="json",
        )
        self.assertEqual(poll_c.status_code, 200, poll_c.data)
        self.assertIn("access", poll_c.data)
        self.assertIn("refresh", poll_c.data)

        old_a_me = cli_a.get("/api/auth/me/")
        self.assertEqual(old_a_me.status_code, 401, old_a_me.data)
        self.assertEqual(old_a_me.data.get("code"), "SESSION_REPLACED")

        # Camino C: Expiración de 8s
        cli_c.credentials(HTTP_AUTHORIZATION=f"Bearer {poll_c.data['access']}")
        cli_d, res_d = self._login()
        self.assertEqual(res_d.status_code, 202, res_d.data)
        req_id_3 = res_d.data["request_id"]
        challenge_3 = res_d.data["challenge_token"]

        SessionTakeoverRequest.objects.filter(pk=req_id_3).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        poll_d = cli_d.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id_3, "challenge_token": challenge_3},
            format="json",
        )
        self.assertEqual(poll_d.status_code, 200, poll_d.data)
        self.assertIn("access", poll_d.data)

        old_c_me = cli_c.get("/api/auth/me/")
        self.assertEqual(old_c_me.status_code, 401, old_c_me.data)
        self.assertEqual(old_c_me.data.get("code"), "SESSION_REPLACED")

    def test_4_tres_sesiones_en_cascada(self):
        cli_a, res_a = self._login()
        self.assertEqual(res_a.status_code, 200, res_a.data)
        cli_a.credentials(HTTP_AUTHORIZATION=f"Bearer {res_a.data['access']}")

        cli_b, res_b = self._login()
        self.assertEqual(res_b.status_code, 202, res_b.data)

        cli_c, res_c = self._login()
        self.assertNotEqual(res_c.status_code, 500)
        self.assertEqual(res_c.status_code, 202, res_c.data)

        req_c_id = res_c.data["request_id"]
        challenge_c = res_c.data["challenge_token"]
        SessionTakeoverRequest.objects.filter(pk=req_c_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        poll_c = cli_c.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_c_id, "challenge_token": challenge_c},
            format="json",
        )
        self.assertEqual(poll_c.status_code, 200, poll_c.data)
        self.assertIn("access", poll_c.data)

        cli_c.credentials(HTTP_AUTHORIZATION=f"Bearer {poll_c.data['access']}")
        self.assertEqual(cli_c.get("/api/auth/me/").status_code, 200)
        self.assertEqual(cli_a.get("/api/auth/me/").status_code, 401)

    def test_5_doble_polling_al_expirar(self):
        cli_a, res_a = self._login()
        self.assertEqual(res_a.status_code, 200, res_a.data)

        cli_b, res_b = self._login()
        self.assertEqual(res_b.status_code, 202, res_b.data)
        req_id = res_b.data["request_id"]
        challenge = res_b.data["challenge_token"]

        SessionTakeoverRequest.objects.filter(pk=req_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        poll_1 = cli_b.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id, "challenge_token": challenge},
            format="json",
        )
        poll_2 = cli_b.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id, "challenge_token": challenge},
            format="json",
        )

        self.assertNotEqual(poll_1.status_code, 500)
        self.assertNotEqual(poll_2.status_code, 500)
        self.assertEqual(poll_1.status_code, 200, poll_1.data)

    def test_6_refresh_token_en_sesion_desplazada(self):
        cli_a, res_a = self._login()
        self.assertEqual(res_a.status_code, 200, res_a.data)
        refresh_a = res_a.data["refresh"]

        cli_b, res_b = self._login()
        self.assertEqual(res_b.status_code, 202, res_b.data)
        req_id = res_b.data["request_id"]
        challenge = res_b.data["challenge_token"]

        SessionTakeoverRequest.objects.filter(pk=req_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        poll_b = cli_b.post(
            "/api/auth/login/takeover-status/",
            {"request_id": req_id, "challenge_token": challenge},
            format="json",
        )
        self.assertEqual(poll_b.status_code, 200, poll_b.data)

        # Intentar refrescar con el refresh token de la sesión A desplazada
        refresh_res = cli_a.post(
            "/api/auth/refresh/",
            {"refresh": refresh_a},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, 401, refresh_res.data)
