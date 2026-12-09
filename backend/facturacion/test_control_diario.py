from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import Role, RoleCode
from accounts.seed import seed
from bodega.models import Existencia, TipoUbicacion, Ubicacion
from clientes.models import PuntoVenta
from facturacion.models import EstadoTurnoCaja, TurnoCaja
from productos.models import Producto, TipoImpuesto

User = get_user_model()


class ControlDiarioEfectivoYCierreTests(APITestCase):
    def setUp(self):
        seed()
        self.punto = PuntoVenta.objects.create(code="sala_test", name="Sala de Ventas Test")
        self.ubicacion = Ubicacion.objects.create(
            codigo="POS-TEST",
            nombre="Sala de Ventas Test",
            tipo=TipoUbicacion.PUNTO_VENTA,
            punto_venta=self.punto,
        )
        role_ger = Role.objects.get(code=RoleCode.GERENCIA)
        role_cont = Role.objects.get(code=RoleCode.CONTADOR)
        role_fac = Role.objects.get(code=RoleCode.FACTURACION)

        self.gerencia = User.objects.create_user("ger_cd", "ger@test.local", "Pass1234!", role=role_ger)
        self.contador = User.objects.create_user("cnt_cd", "cnt@test.local", "Pass1234!", role=role_cont)
        self.cajero = User.objects.create_user("caj_cd", "caj@test.local", "Pass1234!", role=role_fac)

        # Producto nuevo: debe nacer con ISV 15% por defecto
        self.prod = Producto.objects.create(nombre="CHORIZO TEST", precio_base=Decimal("100.00"))
        self.ex = Existencia.objects.create(
            ubicacion=self.ubicacion,
            producto=self.prod,
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("60.0000"),
        )

    def test_1_producto_nuevo_es_isv_15_por_defecto(self):
        self.assertEqual(self.prod.tipo_impuesto, TipoImpuesto.ISV_15)
        self.assertEqual(self.prod.tasa_impuesto, Decimal("15.00"))

    def test_2_consumidor_final_y_bloqueo_credito(self):
        self.client.force_authenticate(self.cajero)
        res = self.client.post("/api/facturacion/consumidor-final/", {"punto_id": self.punto.id}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        cf_id = res.data["consumidor_final_id"]
        cf = next(c for c in res.data["clientes"] if c["id"] == cf_id)
        self.assertEqual(cf["nombre"], "CONSUMIDOR FINAL")
        self.assertEqual(cf["rtn"], "00000000000000")
        self.assertTrue(cf["es_consumidor_final"])
        self.assertFalse(cf["credito_habilitado"])

        # Intentar facturar a crédito a Consumidor Final debe ser rechazado
        fail = self.client.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": cf_id,
                "fecha": timezone.localdate().isoformat(),
                "lineas": [{"existencia_id": self.ex.id, "cantidad": "1"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(fail.status_code, 400)
        self.assertIn("Consumidor Final", str(fail.data))

    def test_3_caja_obligatoria_inventario_billetes_y_alerta_sencillo(self):
        self.client.force_authenticate(self.cajero)
        cf_res = self.client.post("/api/facturacion/consumidor-final/", {"punto_id": self.punto.id}, format="json")
        cf_id = cf_res.data["consumidor_final_id"]

        # Sin caja abierta, facturar en efectivo debe fallar
        sin_caja = self.client.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": cf_id,
                "fecha": timezone.localdate().isoformat(),
                "lineas": [{"existencia_id": self.ex.id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "115.00"}],
            },
            format="json",
        )
        self.assertEqual(sin_caja.status_code, 400)
        self.assertIn("caja abierta", str(sin_caja.data).lower())

        # Abrir caja con conteo inicial de billetes (5 de L 20, 5 de L 10, 5 de L 5, 5 de L 2, 5 de L 1)
        abrir = self.client.post(
            "/api/caja/turnos/",
            {
                "punto_id": self.punto.id,
                "desglose_inicial": {
                    "500": 0,
                    "200": 0,
                    "100": 2,
                    "50": 2,
                    "20": 5,
                    "10": 5,
                    "5": 5,
                    "2": 5,
                    "1": 5,
                    "monedas": "0.00",
                },
            },
            format="json",
        )
        self.assertEqual(abrir.status_code, 201, abrir.content)
        turno = abrir.data["turno"]
        self.assertEqual(turno["monto_inicial"], "490.00")
        self.assertFalse(turno["tiene_alerta_sencillo"])

        # Facturar 1 unidad (100 + 15% ISV = L 115.00), cliente paga con L 200 y recibe vuelto de 4×L20 + 1×L5 = L 85
        fac = self.client.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": cf_id,
                "fecha": timezone.localdate().isoformat(),
                "lineas": [{"existencia_id": self.ex.id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "115.00"}],
                "desglose_entrada": {"200": 1},
                "desglose_salida": {"20": 4, "5": 1},
            },
            format="json",
        )
        self.assertEqual(fac.status_code, 201, fac.content)
        caja_res = fac.data["caja_abierta"]
        self.assertEqual(caja_res["desglose_actual"]["200"], 1)
        self.assertEqual(caja_res["desglose_actual"]["20"], 1)  # 5 - 4 = 1 (< min 5)
        self.assertEqual(caja_res["desglose_actual"]["5"], 4)   # 5 - 1 = 4 (< min 5)
        self.assertTrue(caja_res["tiene_alerta_sencillo"])
        denoms_alerta = {a["denominacion"] for a in caja_res["alertas_sencillo"]}
        self.assertIn("20", denoms_alerta)
        self.assertIn("5", denoms_alerta)

        # Gerencia también recibe la alerta en /api/caja/alertas/
        self.client.force_authenticate(self.gerencia)
        al_res = self.client.get("/api/caja/alertas/")
        self.assertEqual(al_res.status_code, 200)
        self.assertEqual(len(al_res.data["alertas"]), 1)
        self.assertEqual(al_res.data["alertas"][0]["punto_id"], self.punto.id)

    def test_4_panel_cierre_diario_exclusivo_gerencia_y_contabilidad(self):
        # Cajero NO puede acceder al cierre diario
        self.client.force_authenticate(self.cajero)
        denied = self.client.get("/api/contabilidad/cierre-dia/")
        self.assertEqual(denied.status_code, 403)

        # Contabilidad y Gerencia SÍ acceden y reciben los 4 bloques
        for user in (self.contador, self.gerencia):
            self.client.force_authenticate(user)
            res = self.client.get(f"/api/contabilidad/cierre-dia/?fecha={timezone.localdate().isoformat()}")
            self.assertEqual(res.status_code, 200, res.content)
            self.assertIn("inventario", res.data)
            self.assertIn("finanzas_cajas", res.data)
            self.assertIn("flota_rutas", res.data)
            self.assertIn("bitacora", res.data)
            self.assertTrue(res.data["inventario"]["tiene_fotografia_apertura"])
