from datetime import date
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import Existencia, Movimiento, TipoMovimiento
from bodega.services import aplicar_movimiento
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, Vehiculo
from distribucion.services import agregar_linea, despachar
from libros.models import BitacoraContable, EstadoPeriodo, PeriodoContable
from productos.models import Producto


class ContabilidadPeriodosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()

    def login(self, username):
        client = APIClient()
        res = client.post("/api/auth/login/", {"username": username, "password": DEMO_PASSWORD}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def test_close_past_period_block_past_month_and_reopen_with_audit_trail(self):
        contador = self.login("contador")
        gerencia = self.login("gerencia")
        facturacion = self.login("facturacion")

        # 1. Contador can close a past period (e.g., October 2026)
        closed = contador.post(
            "/api/contabilidad/periodos/cerrar/",
            {"anio": 2026, "mes": 10, "notas": "Cierre histórico octubre"},
            format="json",
        )
        self.assertEqual(closed.status_code, 201, closed.content)
        self.assertEqual(closed.data["estado"], EstadoPeriodo.CERRADO)
        periodo_id = closed.data["id"]

        # 2. Attempting to invoice in a closed/past period is blocked & logged in BitacoraContable
        prod = Producto.objects.create(codigo="1001", nombre="Pollo", unidad="libra", precio_base=Decimal("35.00"))
        from django.contrib.auth import get_user_model
        u_ger = get_user_model().objects.get(username="gerencia")
        mov = Movimiento.objects.create(tipo=TipoMovimiento.INGRESO, producto=prod, cantidad=Decimal("20"), creado_por=u_ger)
        aplicar_movimiento(mov)
        ex = Existencia.objects.get(producto=prod)
        veh = Vehiculo.objects.get(codigo="camion-1")
        carga = Carga.objects.create(vehiculo=veh, fecha=date(2026, 10, 15), creado_por=u_ger)
        cl = agregar_linea(carga, ex.id, Decimal("10"), u_ger)
        punto = PuntoVenta.objects.get(code="pulperias")
        desp = despachar(carga, punto, cl.id, Decimal("5"), u_ger)
        dl = desp.lineas.first()
        cli = Cliente.objects.create(nombre="Cliente Oct", telefono="99001122", zona="24_de_mayo", ruta="olanchito", punto=punto)

        blocked = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cli.id,
                "fecha": "2026-10-15",
                "lineas": [{"despacho_linea_id": dl.id, "cantidad": "2"}],
                "pagos": [{"forma": "efectivo", "monto": "70.00"}],
            },
            format="json",
        )
        self.assertEqual(blocked.status_code, 400, blocked.content)
        self.assertIn("cerrado", str(blocked.data).lower())
        self.assertTrue(BitacoraContable.objects.filter(accion="intento_bloqueado").exists())

        # 3. Contador CANNOT reopen a closed period (only Gerencia)
        denied_reopen = contador.post(
            f"/api/contabilidad/periodos/{periodo_id}/reabrir/",
            {"motivo": "Intento contador"},
            format="json",
        )
        self.assertEqual(denied_reopen.status_code, 403)

        # 4. Gerencia CAN reopen with a mandatory reason, and audit trail records everything
        reopened = gerencia.post(
            f"/api/contabilidad/periodos/{periodo_id}/reabrir/",
            {"motivo": "Ajuste autorizado por Gerencia"},
            format="json",
        )
        self.assertEqual(reopened.status_code, 200, reopened.content)
        self.assertEqual(reopened.data["estado"], EstadoPeriodo.ABIERTO)

        log = gerencia.get("/api/contabilidad/bitacora/")
        self.assertEqual(log.status_code, 200)
        actions = [row["accion"] for row in log.data["results"]]
        self.assertIn("cierre_periodo", actions)
        self.assertIn("intento_bloqueado", actions)
        self.assertIn("reapertura_periodo", actions)

        # 5. Facturas historico supports fecha_asc and fecha_desc sorting
        asc = gerencia.get("/api/facturacion/historico/", {"orden": "fecha_asc"})
        desc = gerencia.get("/api/facturacion/historico/", {"orden": "fecha_desc"})
        self.assertEqual(asc.status_code, 200)
        self.assertEqual(desc.status_code, 200)
