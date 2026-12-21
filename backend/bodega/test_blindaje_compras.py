from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog
from accounts.seed import DEMO_PASSWORD, seed
from bodega.services import asegurar_tres_bodegas, ubicacion_default
from libros.models import CondicionProveedor, Proveedor
from productos.models import Categoria, Producto


class BlindajeComprasVariacionCostoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        asegurar_tres_bodegas()
        cls.ub = ubicacion_default()
        cls.cat = Categoria.objects.create(nombre="COMPRAS_TEST", activa=True)
        cls.proveedor = Proveedor.objects.create(
            nombre="Avícola Blindaje SA",
            rtn="08019999000111",
            condicion_pago=CondicionProveedor.CREDITO,
            dias_credito=15,
            activo=True,
        )
        cls.prod_cpp = Producto.objects.create(
            codigo="CMP-100",
            nombre="Pollo Costo Promedio",
            categoria=cls.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            costo_promedio=Decimal("100.0000"),
            costo_ultimo=Decimal("95.0000"),
            precio_base=Decimal("130.00"),
            activo=True,
        )
        cls.prod_ultimo = Producto.objects.create(
            codigo="CMP-200",
            nombre="Alitas Costo Ultimo",
            categoria=cls.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            costo_promedio=Decimal("0.0000"),
            costo_ultimo=Decimal("50.0000"),
            precio_base=Decimal("70.00"),
            activo=True,
        )

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def _login(self, username="gerencia"):
        client = APIClient()
        res = client.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def test_alerta_409_variacion_extrema_y_confirmacion_con_auditoria(self):
        ger = self._login("gerencia")
        vence = (timezone.localdate() + timedelta(days=30)).isoformat()

        # 1. Variación dentro de ±50% (150.00 sobre 100.00 = +50.00%) -> 201 directo
        r_ok_borde = ger.post(
            "/api/compras/",
            {
                "proveedor_id": self.proveedor.id,
                "numero_factura": "FAC-PROV-OK-50",
                "ubicacion_destino_id": self.ub.id,
                "lineas": [
                    {
                        "producto_id": self.prod_cpp.id,
                        "cantidad": "10.000",
                        "costo_unitario": "150.0000",
                        "fecha_vencimiento": vence,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r_ok_borde.status_code, 201, r_ok_borde.content)

        # 2. Variación > +50% (160.00 sobre 100.00 = +60%) sin confirmar -> 409 Conflict
        payload_extremo = {
            "proveedor_id": self.proveedor.id,
            "numero_factura": "FAC-PROV-ALZA-60",
            "ubicacion_destino_id": self.ub.id,
            "lineas": [
                {
                    "producto_id": self.prod_cpp.id,
                    "cantidad": "10.000",
                    "costo_unitario": "160.0000",
                    "fecha_vencimiento": vence,
                }
            ],
        }
        r_409_alta = ger.post("/api/compras/", payload_extremo, format="json")
        self.assertEqual(r_409_alta.status_code, 409, r_409_alta.content)
        self.assertEqual(r_409_alta.data["code"], "VARIACION_COSTO_EXTREMA")
        self.assertEqual(len(r_409_alta.data["lineas"]), 1)
        self.assertEqual(r_409_alta.data["lineas"][0]["producto_id"], self.prod_cpp.id)

        # 3. Reintento inmediato con confirmar_variacion_costo=True -> 201 + AuditLog
        r_conf = ger.post(
            "/api/compras/",
            {**payload_extremo, "confirmar_variacion_costo": True},
            format="json",
        )
        self.assertEqual(r_conf.status_code, 201, r_conf.content)
        self.assertTrue(
            AuditLog.objects.filter(
                modulo="COMPRAS",
                accion="COMPRA_VARIACION_COSTO_EXTREMA",
                detalle__icontains="Pollo Costo Promedio",
            ).exists()
        )

        # 4. Variación < -50% usando costo_ultimo (20.00 sobre 50.00 = -60%) -> 409 Conflict
        r_409_baja = ger.post(
            "/api/compras/",
            {
                "proveedor_id": self.proveedor.id,
                "numero_factura": "FAC-PROV-BAJA-60",
                "ubicacion_destino_id": self.ub.id,
                "lineas": [
                    {
                        "producto_id": self.prod_ultimo.id,
                        "cantidad": "5.000",
                        "costo_unitario": "20.0000",
                        "fecha_vencimiento": vence,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r_409_baja.status_code, 409, r_409_baja.content)
        self.assertEqual(r_409_baja.data["code"], "VARIACION_COSTO_EXTREMA")
        self.assertEqual(r_409_baja.data["lineas"][0]["producto_id"], self.prod_ultimo.id)
