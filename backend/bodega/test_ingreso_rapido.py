from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import EstadoTemperatura, Existencia, KardexMovimiento, Movimiento
from bodega.services import ubicacion_bodega_seca, ubicacion_default
from productos.models import Producto


class IngresoRapidoLoteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.alitas = Producto.objects.create(
            nombre="Alitas Congeladas",
            unidad="libra",
            precio_base="45.00",
            controla_lote=True,
        )
        cls.bodega = ubicacion_default()

    def login(self, username):
        client = APIClient()
        response = client.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        return client

    def test_ingreso_rapido_3_cajas_suma_peso_real_al_stock_y_kardex(self):
        inventario = self.login("inventario")
        inventario.post("/api/bodega/jornada/abrir/", {}, format="json")
        vencimiento = (timezone.localdate() + timedelta(days=10)).isoformat()

        payload = {
            "bodega_id": self.bodega.id,
            "producto_id": self.alitas.id,
            "estado_temperatura": EstadoTemperatura.CONGELADO,
            "lote": "L-SCAN-01",
            "fecha_vencimiento": vencimiento,
            "nota": "Recepción por escáner",
            "items": [
                {"codigo_barra": "CAJA-001", "peso_etiqueta": "10.000", "peso_real": "9.850"},
                {
                    "codigo_barra": "CAJA-002",
                    "peso_etiqueta": "12.000",
                    "peso_real": "11.700",
                    "estado_temperatura": EstadoTemperatura.DESCONGELADO,
                },
                {"codigo_barra": "CAJA-003", "peso_etiqueta": "8.000", "peso_real": "7.950"},
            ],
        }
        res = inventario.post("/api/bodega/movimientos/ingreso-rapido/", payload, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["cajas_registradas"], 3)
        self.assertEqual(Decimal(str(res.data["total_peso_etiqueta"])), Decimal("30.000"))
        self.assertEqual(Decimal(str(res.data["total_peso_real"])), Decimal("29.500"))
        self.assertEqual(Decimal(str(res.data["diferencia_total"])), Decimal("-0.500"))
        self.assertEqual(len(res.data["ids"]), 3)

        existencia = Existencia.objects.get(producto=self.alitas, ubicacion=self.bodega, lote="L-SCAN-01")
        self.assertEqual(existencia.cantidad, Decimal("29.500"))

        movs = list(Movimiento.objects.filter(id__in=res.data["ids"]).order_by("id"))
        self.assertEqual(movs[0].estado_temperatura, EstadoTemperatura.CONGELADO)
        self.assertEqual(movs[0].diferencia_peso, Decimal("-0.150"))
        self.assertEqual(movs[1].estado_temperatura, EstadoTemperatura.DESCONGELADO)
        self.assertEqual(movs[1].diferencia_peso, Decimal("-0.300"))
        self.assertEqual(movs[2].estado_temperatura, EstadoTemperatura.CONGELADO)

        kardex_total = sum(
            k.entrada_cantidad for k in KardexMovimiento.objects.filter(producto=self.alitas, ubicacion=self.bodega)
        )
        self.assertEqual(kardex_total, Decimal("29.500"))

    def test_ingreso_rapido_rechaza_codigo_barra_duplicado_en_mismo_lote(self):
        inventario = self.login("inventario")
        inventario.post("/api/bodega/jornada/abrir/", {}, format="json")
        vencimiento = (timezone.localdate() + timedelta(days=10)).isoformat()

        payload = {
            "bodega_id": self.bodega.id,
            "producto_id": self.alitas.id,
            "estado_temperatura": EstadoTemperatura.CONGELADO,
            "lote": "L-DUP-01",
            "fecha_vencimiento": vencimiento,
            "items": [
                {"codigo_barra": "CAJA-DUP", "peso_etiqueta": "10.000", "peso_real": "9.900"},
                {"codigo_barra": "CAJA-DUP", "peso_etiqueta": "10.000", "peso_real": "9.800"},
            ],
        }
        res = inventario.post("/api/bodega/movimientos/ingreso-rapido/", payload, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertFalse(Movimiento.objects.filter(producto=self.alitas, lote="L-DUP-01").exists())
        self.assertFalse(Existencia.objects.filter(producto=self.alitas, lote="L-DUP-01").exists())

    def test_ingreso_rapido_bodega_seca_permite_estado_temperatura_vacio_o_null(self):
        bodega_seca = ubicacion_bodega_seca()
        aceite = Producto.objects.create(
            nombre="Aceite Vegetal Galón",
            unidad="unidad",
            precio_base="120.00",
            controla_lote=False,
            bodega_asignada=bodega_seca,
        )
        inventario = self.login("inventario")
        inventario.post("/api/bodega/jornada/abrir/", {}, format="json")

        payload = {
            "bodega_id": bodega_seca.id,
            "producto_id": aceite.id,
            "estado_temperatura": None,
            "lote": "",
            "fecha_vencimiento": None,
            "nota": "Ingreso producto seco",
            "items": [
                {"codigo_barra": "SECO-001", "peso_etiqueta": "1.000", "peso_real": "1.000", "estado_temperatura": None},
                {"codigo_barra": "SECO-002", "peso_etiqueta": "2.000", "peso_real": "2.000"},
            ],
        }
        res = inventario.post("/api/bodega/movimientos/ingreso-rapido/", payload, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["cajas_registradas"], 2)

        existencia = Existencia.objects.get(producto=aceite, ubicacion=bodega_seca)
        self.assertEqual(existencia.cantidad, Decimal("3.000"))

        movs = list(Movimiento.objects.filter(id__in=res.data["ids"]).order_by("id"))
        self.assertIsNone(movs[0].estado_temperatura)
        self.assertIsNone(movs[1].estado_temperatura)
