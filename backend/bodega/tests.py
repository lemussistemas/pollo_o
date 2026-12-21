from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from productos.models import Producto


class BodegaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.alitas = Producto.objects.create(nombre="Alitas", unidad="libra", precio_base="42.00", controla_lote=True)
        cls.huevo = Producto.objects.create(nombre="Huevo", unidad="unidad", precio_base="5.00", controla_lote=False)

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

    def test_ingreso_requires_lot_and_updates_stock(self):
        inventario = self.login("inventario")
        inventario.post("/api/bodega/jornada/abrir/", {}, format="json")
        missing = inventario.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": self.alitas.id, "cantidad": "10"},
            format="json",
        )
        self.assertEqual(missing.status_code, 400)
        self.assertIn("lote", missing.data.get("errores", missing.data))

        tomorrow = (timezone.localdate() + timedelta(days=5)).isoformat()
        created = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "producto_id": self.alitas.id,
                "cantidad": "12.5",
                "lote": "L-1",
                "fecha_vencimiento": tomorrow,
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        stock = inventario.get("/api/bodega/existencias/")
        self.assertEqual(stock.status_code, 200)
        row = stock.data[0]
        self.assertEqual(row["lote"], "L-1")
        self.assertEqual(Decimal(row["cantidad"]), Decimal("12.5"))

        extra = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "salida_danado",
                "producto_id": self.alitas.id,
                "cantidad": "2.5",
                "lote": "L-1",
                "fecha_vencimiento": tomorrow,
                "nota": "Se descongeló",
            },
            format="json",
        )
        self.assertEqual(extra.status_code, 201, extra.content)
        stock = inventario.get("/api/bodega/existencias/")
        self.assertEqual(Decimal(stock.data[0]["cantidad"]), Decimal("10"))

        too_much = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "salida_danado",
                "producto_id": self.alitas.id,
                "cantidad": "40",
                "lote": "L-1",
                "fecha_vencimiento": tomorrow,
            },
            format="json",
        )
        self.assertEqual(too_much.status_code, 400)
        stock = inventario.get("/api/bodega/existencias/")
        self.assertEqual(Decimal(stock.data[0]["cantidad"]), Decimal("10"))

    def test_plain_product_accepts_optional_lot_barcode_and_editing(self):
        inventario = self.login("inventario")
        inventario.post("/api/bodega/jornada/abrir/", {}, format="json")
        with_lot = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "producto_id": self.huevo.id,
                "cantidad": "4",
                "lote": "X-1",
                "codigo_barra": "7412345678901",
            },
            format="json",
        )
        self.assertEqual(with_lot.status_code, 201, with_lot.content)
        self.assertEqual(with_lot.data["codigo_barra"], "7412345678901")

        stock = inventario.get("/api/bodega/existencias/").data[0]
        # Operador de bodega (operate) no puede cambiar cantidad directamente (requiere full)
        denied_qty = inventario.patch(
            f"/api/bodega/existencias/{stock['id']}/",
            {"cantidad": "6", "codigo_barra": "7412345678999", "nota": "Corrección directa"},
            format="json",
        )
        self.assertEqual(denied_qty.status_code, 403)

        # Operador sí puede corregir código de barra sin alterar cantidad
        edited_meta = inventario.patch(
            f"/api/bodega/existencias/{stock['id']}/",
            {"codigo_barra": "7412345678999", "nota": "Etiqueta actualizada"},
            format="json",
        )
        self.assertEqual(edited_meta.status_code, 200, edited_meta.content)
        self.assertEqual(edited_meta.data["codigo_barra"], "7412345678999")

        # Gerencia / Admin (inventario.ingreso:full) puede modificar cantidad con motivo obligatorio
        gerencia = self.login("gerencia")
        edited = gerencia.patch(
            f"/api/bodega/existencias/{stock['id']}/",
            {"cantidad": "6", "codigo_barra": "7412345678999", "nota": "Corrección autorizada por conteo"},
            format="json",
        )
        self.assertEqual(edited.status_code, 200, edited.content)
        self.assertEqual(Decimal(edited.data["cantidad"]), Decimal("6"))
        self.assertEqual(edited.data["codigo_barra"], "7412345678999")

        facturacion = self.login("facturacion")
        denied = facturacion.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": self.huevo.id, "cantidad": "1"},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)
        hidden = facturacion.get("/api/bodega/existencias/")
        self.assertEqual(hidden.status_code, 403)

        contador = self.login("contador")
        visible = contador.get("/api/bodega/movimientos/")
        self.assertEqual(visible.status_code, 200)
        self.assertGreaterEqual(visible.data["count"], 1)
        blocked = contador.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": self.huevo.id, "cantidad": "1"},
            format="json",
        )
        self.assertEqual(blocked.status_code, 403)

    def test_existencias_bodega_excludes_pos_and_sums_repeated_ingresos(self):
        from django.core.cache import cache
        from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega, TipoUbicacion, Ubicacion
        from bodega.services import trasladar_ubicacion

        cache.clear()
        self.addCleanup(cache.clear)
        JornadaBodega.objects.create(estado=EstadoJornadaBodega.ABIERTA)
        inventario = self.login("inventario")
        vence = (timezone.localdate() + timedelta(days=10)).isoformat()

        # Dos ingresos del mismo producto/lote/vencimiento deben sumarse en 1 sola existencia
        r1 = inventario.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": self.huevo.id, "cantidad": "10", "fecha_vencimiento": vence},
            format="json",
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        r2 = inventario.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": self.huevo.id, "cantidad": "5", "fecha_vencimiento": vence},
            format="json",
        )
        self.assertEqual(r2.status_code, 201, r2.content)

        stock = inventario.get("/api/bodega/existencias/").data
        huevo_rows = [r for r in stock if r["producto"] == self.huevo.id]
        self.assertEqual(len(huevo_rows), 1)
        self.assertEqual(Decimal(huevo_rows[0]["cantidad"]), Decimal("15.000"))

        # Trasladar 3 a POS · Sala de ventas NO debe duplicar la fila en /api/bodega/existencias/
        pos_ub, _ = Ubicacion.objects.get_or_create(
            codigo="pos-sala-ventas-test",
            defaults={"nombre": "POS · Sala de ventas", "tipo": TipoUbicacion.PUNTO_VENTA},
        )
        ex_bodega = Existencia.objects.get(pk=huevo_rows[0]["id"])
        trasladar_ubicacion(
            existencia_id=ex_bodega.id,
            cantidad=Decimal("3.000"),
            ubicacion_destino=pos_ub,
            usuario=None,
            nota="Traslado a POS",
        )

        stock_after = inventario.get("/api/bodega/existencias/").data
        huevo_after = [r for r in stock_after if r["producto"] == self.huevo.id]
        self.assertEqual(len(huevo_after), 1)
        self.assertEqual(Decimal(huevo_after[0]["cantidad"]), Decimal("12.000"))

        # Con ?todas=1 sí se incluyen ambas ubicaciones (Bodega + POS)
        stock_all = inventario.get("/api/bodega/existencias/?todas=1").data
        huevo_all = [r for r in stock_all if r["producto"] == self.huevo.id]
        self.assertEqual(len(huevo_all), 2)
