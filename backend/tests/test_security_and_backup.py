import sqlite3
import subprocess
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog, AuditOrigen, Role, RoleCode
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import Existencia, SolicitudAjusteInventario, TipoUbicacion, Ubicacion
from clientes.models import Cliente, PuntoVenta, SolicitudCredito
from libros.models import Proveedor
from productos.models import NivelPrecio, PrecioCliente, Producto, TipoImpuesto, UnidadMedida

User = get_user_model()


class RBACSecurityAuditTest(TestCase):
    """
    Auditoría RBAC (cero escalamiento de privilegios):
    Verifica que CAJERO (facturacion), BODEGA (inventario) y VENDEDOR (vendedor)
    reciban estrictamente HTTP 403 Forbidden al intentar acciones exclusivas de Gerencia/Admin.
    """

    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        self.rol_cajero = Role.objects.get(code=RoleCode.FACTURACION)
        self.rol_bodega = Role.objects.get(code=RoleCode.INVENTARIO)
        self.rol_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)

        self.cajero_user = User.objects.create_user(
            username="sec_cajero",
            password=DEMO_PASSWORD,
            role=self.rol_cajero,
            is_active=True,
        )
        self.bodega_user = User.objects.create_user(
            username="sec_bodega",
            password=DEMO_PASSWORD,
            role=self.rol_bodega,
            is_active=True,
        )
        self.vendedor_user = User.objects.create_user(
            username="sec_vendedor",
            password=DEMO_PASSWORD,
            role=self.rol_vendedor,
            is_active=True,
        )

        self.punto = PuntoVenta.objects.get(code="sala_de_ventas")
        self.bp, _ = Ubicacion.objects.get_or_create(
            codigo="bodega-principal",
            defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL, "activa": True},
        )
        self.producto = Producto.objects.create(
            codigo="SEC-001",
            nombre="Producto Auditoría RBAC",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("50.00"),
            activo=True,
        )
        self.existencia = Existencia.objects.create(
            ubicacion=self.bp,
            producto=self.producto,
            lote="SEC-LOTE-1",
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("30.0000"),
        )
        self.proveedor = Proveedor.objects.create(
            nombre="Proveedor Auditoría RBAC",
            rtn="08019999887766",
            condicion_pago="contado",
        )
        self.cliente = Cliente.objects.create(
            codigo="SEC-CLI-1",
            nombre="Cliente Auditoría RBAC",
            punto=self.punto,
            vendedor=self.vendedor_user,
            telefono="9999-8888",
            zona="24_de_mayo",
            ruta="olanchito",
            credito_habilitado=False,
            activo=True,
        )
        self.nivel, _ = NivelPrecio.objects.get_or_create(
            nivel=1, defaults={"nombre": "Cat. 1", "descuento_porcentaje": Decimal("0.00")}
        )
        self.precio_cli = PrecioCliente.objects.create(
            producto=self.producto,
            cliente=self.cliente,
            precio=Decimal("48.00"),
        )
        self.sol_ajuste = SolicitudAjusteInventario.objects.create(
            existencia=self.existencia,
            cantidad_actual=Decimal("20.000"),
            cantidad_propuesta=Decimal("15.000"),
            motivo="Prueba RBAC ajuste",
            solicitado_por=self.bodega_user,
        )
        self.sol_credito = SolicitudCredito.objects.create(
            cliente=self.cliente,
            monto_solicitado=Decimal("10000.00"),
            motivo="Prueba RBAC crédito",
            solicitado_por=self.cajero_user,
        )

        self.clients_by_role = {
            "CAJERO": self._login_jwt("sec_cajero"),
            "BODEGA": self._login_jwt("sec_bodega"),
            "VENDEDOR": self._login_jwt("sec_vendedor"),
        }

    def _login_jwt(self, username):
        cli = APIClient()
        resp = cli.post("/api/auth/login/", {"username": username, "password": DEMO_PASSWORD}, format="json")
        self.assertEqual(resp.status_code, 200, f"Login falló para {username}: {resp.content}")
        cli.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.json()['access']}")
        return cli

    def test_roles_no_autorizados_reciben_estrictamente_403(self):
        hoy_str = timezone.localdate().isoformat()
        checks = [
            ("POST", "/api/contabilidad/cierre-dia/", {"fecha": hoy_str}),
            (
                "POST",
                "/api/contabilidad/cierre-dia/",
                {"fecha": hoy_str, "forzar_cierre_gerencia": True, "motivo": "Intento escalamiento"},
            ),
            ("GET", "/api/gerencia/operacion-vivo/", None),
            ("GET", "/api/auditoria/en-vivo/", None),
            ("PATCH", "/api/app-version/", {"min_version_code": 999}),
            ("GET", "/api/app-version/github-latest/", None),
            ("DELETE", f"/api/proveedores/{self.proveedor.id}/", None),
            ("PATCH", f"/api/productos/{self.producto.id}/", {"precio_base": "1.00"}),
            ("PATCH", f"/api/productos/{self.producto.id}/", {"tipo_impuesto": "isv_15"}),
            ("PATCH", f"/api/productos/niveles-precio/{self.nivel.id}/", {"descuento_porcentaje": "50.00"}),
            (
                "POST",
                f"/api/productos/{self.producto.id}/precios/",
                {"cliente_id": self.cliente.id, "precio": "1.00"},
            ),
            ("DELETE", f"/api/productos/{self.producto.id}/precios/{self.precio_cli.id}/", None),
            (
                "POST",
                f"/api/bodega/ajustes-solicitud/{self.sol_ajuste.id}/decidir/",
                {"decision": "aprobar", "comentario": "Auto-aprobación"},
            ),
            (
                "POST",
                f"/api/clientes/creditos/solicitudes/{self.sol_credito.id}/resolver/",
                {"decision": "aprobada", "monto_aprobado": "50000.00"},
            ),
            (
                "PATCH",
                f"/api/clientes/{self.cliente.id}/",
                {"credito_habilitado": True, "limite_credito": "50000.00"},
            ),
        ]

        total_checks = 0
        failures = []
        for role_label, client in self.clients_by_role.items():
            for method, path, payload in checks:
                total_checks += 1
                fn = getattr(client, method.lower())
                if payload is not None and method in ("POST", "PATCH", "PUT", "DELETE"):
                    resp = fn(path, payload, format="json")
                else:
                    resp = fn(path)
                if resp.status_code != 403:
                    failures.append(
                        f"[{role_label}] {method} {path} -> HTTP {resp.status_code} "
                        f"(esperado 403): {resp.content.decode('utf-8', errors='replace')[:300]}"
                    )

        print("\n" + "=" * 80)
        print(f"AUDITORÍA RBAC: {total_checks} verificaciones (CAJERO, BODEGA, VENDEDOR)")
        print(f"Fallas / escalamientos detectados: {len(failures)}")
        for f in failures:
            print(f"  - {f}")
        print("=" * 80)

        self.assertEqual(failures, [], "Se detectaron endpoints sin HTTP 403:\n" + "\n".join(failures))


class BackupDBIntegrityTest(TestCase):
    """
    Verifica que el comando management `backup_db` genere respaldos íntegros
    sobre SQLite en modo WAL activo y pase `PRAGMA integrity_check;` == 'ok'.
    """

    def test_backup_db_en_modo_wal_devuelve_integrity_ok(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_db = Path(tmpdir) / "wal_source.sqlite3"
            out_dir = Path(tmpdir) / "backups"

            # Crear SQLite en modo WAL con escrituras activas
            conn = sqlite3.connect(str(src_db), timeout=30)
            mode_row = conn.execute("PRAGMA journal_mode=WAL;").fetchone()
            self.assertEqual(str(mode_row[0]).lower(), "wal")
            conn.execute("CREATE TABLE facturas_prueba (id INTEGER PRIMARY KEY, codigo TEXT, monto NUMERIC)")
            conn.executemany(
                "INSERT INTO facturas_prueba (codigo, monto) VALUES (?, ?)",
                [(f"FAC-{i:05d}", i * 10.5) for i in range(1, 501)],
            )
            conn.commit()

            # Mantener una conexión de lectura abierta sobre WAL durante el respaldo
            reader_conn = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True, timeout=30)
            reader_conn.execute("SELECT COUNT(*) FROM facturas_prueba").fetchone()

            fake_db = {
                "default": {
                    "ENGINE": "django.db.backends.sqlite3",
                    "NAME": src_db,
                }
            }
            try:
                with patch("libros.management.commands.backup_db.settings.DATABASES", fake_db):
                    call_command("backup_db", output_dir=str(out_dir), keep=5)
            finally:
                reader_conn.close()
                conn.close()

            backups = sorted(out_dir.glob("pollo_o_backup_*.sqlite3"))
            self.assertEqual(len(backups), 1)
            backup_file = backups[0]

            chk = sqlite3.connect(str(backup_file), timeout=30)
            try:
                integrity = chk.execute("PRAGMA integrity_check;").fetchone()
                count_row = chk.execute("SELECT COUNT(*) FROM facturas_prueba").fetchone()
            finally:
                chk.close()

            self.assertIsNotNone(integrity)
            self.assertEqual(str(integrity[0]).lower(), "ok")
            self.assertEqual(count_row[0], 500)

            print("\n" + "=" * 80)
            print(f"RESPALDO WAL VERIFICADO: {backup_file.name} ({backup_file.stat().st_size:,} bytes)")
            print(f"PRAGMA integrity_check: {integrity[0]} | Registros verificados: {count_row[0]}/500")
            print("=" * 80)


class LoginSecurityHardeningTest(TestCase):
    """
    Auditoría de autenticación y endurecimiento para producción:
    - Fuerza bruta en login Web y Móvil (5/minute por IP -> HTTP 429 en español).
    - Mensajes genéricos y registro en AuditLog de LOGIN_FALLIDO con IP y origen.
    - Bloqueo inmediato de login, access y refresh tokens cuando is_active=False o tras logout.
    - Configuración de seguridad para producción (CORS, JWT lifetimes, SECRET_KEY/HSTS en DEBUG=False).
    """

    def setUp(self):
        cache.clear()
        seed()
        self.rol_cajero = Role.objects.get(code=RoleCode.FACTURACION)
        self.rol_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)

        self.web_user = User.objects.create_user(
            username="sec_login_cajero",
            password=DEMO_PASSWORD,
            role=self.rol_cajero,
        )
        self.mobile_user = User.objects.create_user(
            username="sec_login_vendedor",
            password=DEMO_PASSWORD,
            role=self.rol_vendedor,
        )
        self.client = APIClient()

    def test_web_login_brute_force_429_and_audit_log(self):
        ip = "10.20.30.40"
        expected_msg = "Usuario o contraseña incorrectos."

        for i in range(5):
            username = "sec_login_cajero" if i % 2 == 0 else "usuario_inexistente_xyz"
            resp = self.client.post(
                "/api/auth/login/",
                {"username": username, "password": "wrong-password"},
                format="json",
                REMOTE_ADDR=ip,
            )
            self.assertEqual(resp.status_code, 401, resp.content)
            self.assertEqual(resp.json().get("detail"), expected_msg)

        logs = AuditLog.objects.filter(modulo="AUTH", accion="LOGIN_FALLIDO", origen=AuditOrigen.WEB)
        self.assertEqual(logs.count(), 5)
        self.assertTrue(all(ip in log.detalle for log in logs))
        self.assertTrue(any(log.referencia == "usuario_inexistente_xyz" for log in logs))

        # 6to intento desde la misma IP (incluso con credenciales correctas) -> 429 en español
        blocked = self.client.post(
            "/api/auth/login/",
            {"username": "sec_login_cajero", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR=ip,
        )
        self.assertEqual(blocked.status_code, 429, blocked.content)
        detail = blocked.json().get("detail", "")
        self.assertIn("Demasiados intentos", detail)
        self.assertIn("Retry-After", blocked)

        # Otra IP no debe verse afectada
        other_ip_ok = self.client.post(
            "/api/auth/login/",
            {"username": "sec_login_cajero", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR="10.20.30.99",
        )
        self.assertEqual(other_ip_ok.status_code, 200, other_ip_ok.content)

    def test_mobile_login_brute_force_429_and_audit_log(self):
        ip = "10.50.60.70"
        expected_msg = "Usuario o contraseña incorrectos."

        for i in range(5):
            username = "sec_login_vendedor" if i < 3 else "no_existe_movil"
            resp = self.client.post(
                "/api/mobile/v1/auth/login/",
                {"username": username, "password": "bad-password"},
                format="json",
                REMOTE_ADDR=ip,
            )
            self.assertEqual(resp.status_code, 401, resp.content)
            self.assertEqual(resp.json().get("detail"), expected_msg)

        logs = AuditLog.objects.filter(modulo="AUTH", accion="LOGIN_FALLIDO", origen=AuditOrigen.ANDROID)
        self.assertEqual(logs.count(), 5)
        self.assertTrue(all(ip in log.detalle for log in logs))
        self.assertTrue(any(log.referencia == "no_existe_movil" for log in logs))

        blocked = self.client.post(
            "/api/mobile/v1/auth/login/",
            {"username": "sec_login_vendedor", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR=ip,
        )
        self.assertEqual(blocked.status_code, 429, blocked.content)
        self.assertIn("Demasiados intentos", blocked.json().get("detail", ""))

    def test_deactivated_user_cannot_login_nor_use_previous_tokens(self):
        # 1. Login Web y Móvil válidos
        web_login = self.client.post(
            "/api/auth/login/",
            {"username": "sec_login_cajero", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR="10.1.1.10",
        )
        self.assertEqual(web_login.status_code, 200, web_login.content)
        web_access = web_login.json()["access"]
        web_refresh = web_login.json()["refresh"]

        mob_login = self.client.post(
            "/api/mobile/v1/auth/login/",
            {"username": "sec_login_vendedor", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR="10.1.1.11",
        )
        self.assertEqual(mob_login.status_code, 200, mob_login.content)
        mob_access = mob_login.json()["access"]
        mob_refresh = mob_login.json()["refresh"]

        # 2. Desactivar ambos usuarios (por ejemplo, desde Gerencia / BD)
        self.web_user.is_active = False
        self.web_user.save(update_fields=["is_active"])
        self.mobile_user.is_active = False
        self.mobile_user.save(update_fields=["is_active"])

        # 3. No pueden iniciar sesión (y el mensaje sigue siendo genérico)
        r_web = self.client.post(
            "/api/auth/login/",
            {"username": "sec_login_cajero", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR="10.1.1.12",
        )
        self.assertEqual(r_web.status_code, 401, r_web.content)
        self.assertEqual(r_web.json().get("detail"), "Usuario o contraseña incorrectos.")

        r_mob = self.client.post(
            "/api/mobile/v1/auth/login/",
            {"username": "sec_login_vendedor", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR="10.1.1.13",
        )
        self.assertEqual(r_mob.status_code, 401, r_mob.content)
        self.assertEqual(r_mob.json().get("detail"), "Usuario o contraseña incorrectos.")

        # 4. Sus access tokens previos quedan rechazados de inmediato (401)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {web_access}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {mob_access}")
        self.assertEqual(self.client.get("/api/mobile/v1/users/me/").status_code, 401)

        # 5. Sus refresh tokens previos también son rechazados (401)
        self.client.credentials()
        self.assertEqual(
            self.client.post("/api/auth/refresh/", {"refresh": web_refresh}, format="json").status_code,
            401,
        )
        self.assertEqual(
            self.client.post("/api/mobile/v1/auth/refresh/", {"refresh": mob_refresh}, format="json").status_code,
            401,
        )

    def test_logout_revokes_access_and_refresh_tokens(self):
        # Web logout
        web_login = self.client.post(
            "/api/auth/login/",
            {"username": "sec_login_cajero", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR="10.2.2.10",
        )
        self.assertEqual(web_login.status_code, 200)
        web_access = web_login.json()["access"]
        web_refresh = web_login.json()["refresh"]

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {web_access}")
        logout_resp = self.client.post("/api/auth/logout/", {"refresh": web_refresh}, format="json")
        self.assertEqual(logout_resp.status_code, 200, logout_resp.content)

        # Token access y refresh revocados de inmediato
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.client.credentials()
        self.assertEqual(
            self.client.post("/api/auth/refresh/", {"refresh": web_refresh}, format="json").status_code,
            401,
        )

        # Mobile logout
        mob_login = self.client.post(
            "/api/mobile/v1/auth/login/",
            {"username": "sec_login_vendedor", "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR="10.2.2.11",
        )
        self.assertEqual(mob_login.status_code, 200)
        mob_access = mob_login.json()["access"]
        mob_refresh = mob_login.json()["refresh"]

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {mob_access}")
        mob_logout = self.client.post("/api/mobile/v1/auth/logout/", {"refresh": mob_refresh}, format="json")
        self.assertEqual(mob_logout.status_code, 200, mob_logout.content)

        self.assertEqual(self.client.get("/api/mobile/v1/users/me/").status_code, 401)
        self.client.credentials()
        self.assertEqual(
            self.client.post("/api/mobile/v1/auth/refresh/", {"refresh": mob_refresh}, format="json").status_code,
            401,
        )

    def test_production_settings_hardening(self):
        self.assertFalse(settings.CORS_ALLOW_ALL_ORIGINS)
        self.assertEqual(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["login"], "5/minute")
        self.assertEqual(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"], timedelta(hours=8))
        self.assertEqual(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"], timedelta(days=7))

        # Verificar que DEBUG=False sin SECRET_KEY fuerte falla con ImproperlyConfigured
        backend_dir = str(Path(settings.BASE_DIR))
        env_bad = {
            "PATH": "/usr/bin:/bin",
            "DJANGO_DEBUG": "0",
            "DJANGO_SECRET_KEY": "",
        }
        proc_bad = subprocess.run(
            [sys.executable, "-c", "import config.settings"],
            cwd=backend_dir,
            env=env_bad,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(proc_bad.returncode, 0)
        self.assertIn("ImproperlyConfigured", proc_bad.stderr)

        # Verificar flags HTTPS/HSTS cuando DEBUG=False y SECRET_KEY válido está presente
        env_prod = {
            "PATH": "/usr/bin:/bin",
            "DJANGO_DEBUG": "0",
            "DJANGO_SECRET_KEY": "prod-strong-random-key-for-test-only-0123456789abcdef",
            "DJANGO_ALLOWED_HOSTS": "erp.pollo-o.hn",
        }
        proc_prod = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import config.settings as s; "
                    "assert s.SECURE_SSL_REDIRECT is True; "
                    "assert s.SESSION_COOKIE_SECURE is True; "
                    "assert s.CSRF_COOKIE_SECURE is True; "
                    "assert s.SECURE_HSTS_SECONDS == 31536000; "
                    "assert s.CORS_ALLOW_ALL_ORIGINS is False"
                ),
            ],
            cwd=backend_dir,
            env=env_prod,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc_prod.returncode, 0, proc_prod.stderr)
