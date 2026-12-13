import sqlite3
import tempfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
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
