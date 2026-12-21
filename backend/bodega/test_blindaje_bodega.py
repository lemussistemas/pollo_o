from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import (
    EstadoJornadaBodega,
    EstadoTemperatura,
    Existencia,
    JornadaBodega,
    Movimiento,
    SolicitudAjusteInventario,
    TipoMovimiento,
)
from bodega.services import (
    asegurar_tres_bodegas,
    ubicacion_bodega_seca,
    ubicacion_cuarto_frio,
    ubicacion_default,
)
from libros.models import BitacoraContable
from productos.models import Producto


class BlindajeBodegaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        asegurar_tres_bodegas()
        cls.ub_normal = ubicacion_default()
        cls.ub_frio = ubicacion_cuarto_frio()
        cls.ub_seca = ubicacion_bodega_seca()

        cls.pollo_frio = Producto.objects.create(
            nombre="Pechuga Congelada",
            unidad="libra",
            precio_base="48.00",
            controla_lote=True,
            bodega_asignada=cls.ub_frio,
        )
        cls.producto_seco = Producto.objects.create(
            nombre="Sazonador Seco",
            unidad="unidad",
            precio_base="20.00",
            controla_lote=False,
            bodega_asignada=cls.ub_seca,
        )

    def setUp(self):
        JornadaBodega.objects.create(estado=EstadoJornadaBodega.ABIERTA)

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

    def test_a_rollback_atomico_movimiento_sin_stock(self):
        """Si falla aplicar_movimiento por falta de stock, no queda ningún Movimiento huérfano."""
        inv = self.login("inventario")
        vence = (timezone.localdate() + timedelta(days=15)).isoformat()

        r_in = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "ubicacion_id": self.ub_frio.id,
                "producto_id": self.pollo_frio.id,
                "cantidad": "5.000",
                "lote": "L-ATOM-1",
                "fecha_vencimiento": vence,
            },
            format="json",
        )
        self.assertEqual(r_in.status_code, 201, r_in.content)
        antes_count = Movimiento.objects.count()

        r_fail = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "salida_danado",
                "ubicacion_id": self.ub_frio.id,
                "producto_id": self.pollo_frio.id,
                "cantidad": "99.000",
                "lote": "L-ATOM-1",
                "fecha_vencimiento": vence,
                "nota": "Intento de merma mayor al stock disponible",
            },
            format="json",
        )
        self.assertEqual(r_fail.status_code, 400)
        self.assertEqual(Movimiento.objects.count(), antes_count)

    def test_b_merma_exige_motivo_y_permite_lote_vencido(self):
        """salida_danado exige motivo >= 5 chars y permite lotes ya vencidos; ingreso/PATCH siguen bloqueando vencidos."""
        inv = self.login("inventario")
        ayer = timezone.localdate() - timedelta(days=2)

        # Ingreso con fecha vencida bloqueado (400)
        r_ing_vencido = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "ubicacion_id": self.ub_frio.id,
                "producto_id": self.pollo_frio.id,
                "cantidad": "10.000",
                "lote": "L-VENC-1",
                "fecha_vencimiento": ayer.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r_ing_vencido.status_code, 400)
        self.assertIn("fecha_vencimiento", r_ing_vencido.data.get("errores", r_ing_vencido.data))

        # Crear existencia vencida en BD (simula lote que venció en bodega)
        ex_vencida = Existencia.objects.create(
            ubicacion=self.ub_frio,
            producto=self.pollo_frio,
            lote="L-VENC-1",
            fecha_vencimiento=ayer,
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("30.0000"),
        )

        # PATCH existencia con fecha vencida sigue bloqueado (400)
        gerencia = self.login("gerencia")
        r_patch_vencido = gerencia.patch(
            f"/api/bodega/existencias/{ex_vencida.id}/",
            {"fecha_vencimiento": ayer.isoformat()},
            format="json",
        )
        self.assertEqual(r_patch_vencido.status_code, 400)
        self.assertIn("fecha_vencimiento", r_patch_vencido.data.get("errores", r_patch_vencido.data))

        # Merma sin motivo o con motivo muy corto bloqueada (400)
        r_sin_motivo = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "salida_danado",
                "ubicacion_id": self.ub_frio.id,
                "producto_id": self.pollo_frio.id,
                "cantidad": "4.000",
                "lote": "L-VENC-1",
                "fecha_vencimiento": ayer.isoformat(),
                "nota": "malo",
            },
            format="json",
        )
        self.assertEqual(r_sin_motivo.status_code, 400)
        self.assertIn("nota", r_sin_motivo.data.get("errores", r_sin_motivo.data))

        # Merma sobre lote vencido con motivo válido sí se permite (201)
        r_merma_ok = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "salida_danado",
                "ubicacion_id": self.ub_frio.id,
                "producto_id": self.pollo_frio.id,
                "cantidad": "4.000",
                "lote": "L-VENC-1",
                "fecha_vencimiento": ayer.isoformat(),
                "nota": "Lote vencido retirado de cámara fría",
            },
            format="json",
        )
        self.assertEqual(r_merma_ok.status_code, 201, r_merma_ok.content)
        ex_vencida.refresh_from_db()
        self.assertEqual(ex_vencida.cantidad, Decimal("6.000"))

    def test_c_bloqueo_termico_congelado_a_bodega_seca(self):
        """Bloquea 400 ingresar o trasladar producto CONGELADO o de Cuarto Frío hacia Bodega Seca."""
        inv = self.login("inventario")
        vence = (timezone.localdate() + timedelta(days=20)).isoformat()

        # 1. Ingreso de producto asignado a Cuarto Frío hacia Bodega Seca -> 400
        r_ing_cf = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "ubicacion_id": self.ub_seca.id,
                "producto_id": self.pollo_frio.id,
                "cantidad": "8.000",
                "lote": "L-TERM-1",
                "fecha_vencimiento": vence,
            },
            format="json",
        )
        self.assertEqual(r_ing_cf.status_code, 400)

        # 2. Ingreso con estado_temperatura=CONGELADO hacia Bodega Seca -> 400
        r_ing_cong = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "ubicacion_id": self.ub_seca.id,
                "producto_id": self.producto_seco.id,
                "cantidad": "5.000",
                "estado_temperatura": EstadoTemperatura.CONGELADO,
            },
            format="json",
        )
        self.assertEqual(r_ing_cong.status_code, 400)

        # 3. Traslado de producto de Cuarto Frío hacia Bodega Seca -> 400
        r_ok_cf = inv.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "ubicacion_id": self.ub_frio.id,
                "producto_id": self.pollo_frio.id,
                "cantidad": "12.000",
                "lote": "L-TERM-2",
                "fecha_vencimiento": vence,
                "estado_temperatura": EstadoTemperatura.CONGELADO,
            },
            format="json",
        )
        self.assertEqual(r_ok_cf.status_code, 201, r_ok_cf.content)
        ex_frio = Existencia.objects.get(producto=self.pollo_frio, ubicacion=self.ub_frio, lote="L-TERM-2")

        r_traslado_bloqueado = inv.post(
            "/api/bodega/traslados/",
            {
                "existencia_id": ex_frio.id,
                "ubicacion_destino_id": self.ub_seca.id,
                "cantidad": "3.000",
                "nota": "Intento inválido a seca",
            },
            format="json",
        )
        self.assertEqual(r_traslado_bloqueado.status_code, 400)

        # 4. Traslado válido (Cuarto Frío -> Bodega Normal) funciona y registra auditoría + trazabilidad
        r_traslado_ok = inv.post(
            "/api/bodega/traslados/",
            {
                "existencia_id": ex_frio.id,
                "ubicacion_destino_id": self.ub_normal.id,
                "cantidad": "3.000",
                "nota": "Despacho a bodega normal",
            },
            format="json",
        )
        self.assertEqual(r_traslado_ok.status_code, 201, r_traslado_ok.content)
        self.assertTrue(AuditLog.objects.filter(modulo="BODEGA", accion="TRASLADO_BODEGA").exists())
        self.assertTrue(BitacoraContable.objects.filter(modulo="bodega", accion="traslado_ubicacion").exists())

    def test_c2_bloqueo_termico_cuarto_frio_a_bodega_seca_sin_bodega_asignada(self):
        """Bloquea 400 trasladar de Cuarto Frío a Bodega Seca aunque el producto no tenga bodega_asignada ni temperatura registrada."""
        inv = self.login("inventario")
        prod_sin_asignar = Producto.objects.create(
            nombre="Alitas Congeladas Sin Asignar",
            unidad="libra",
            precio_base="55.00",
            controla_lote=False,
            bodega_asignada=None,
        )
        ex_cf = Existencia.objects.create(
            ubicacion=self.ub_frio,
            producto=prod_sin_asignar,
            lote="",
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("35.0000"),
        )
        r_block = inv.post(
            "/api/bodega/traslados/",
            {
                "existencia_id": ex_cf.id,
                "ubicacion_destino_id": self.ub_seca.id,
                "cantidad": "2.000",
                "nota": "Intento traslado desde cuarto frio a seca",
            },
            format="json",
        )
        self.assertEqual(r_block.status_code, 400, r_block.content)
        self.assertIn("Regla térmica", str(r_block.data))
        ex_cf.refresh_from_db()
        self.assertEqual(ex_cf.cantidad, Decimal("10.000"))

    def test_d_mermas_danados_view_con_solicitud_ajuste_sin_attribute_error(self):
        """MermasDanadosView devuelve 200 y diferencia calculada cuando existen solicitudes de ajuste."""
        inv = self.login("inventario")
        ex = Existencia.objects.create(
            ubicacion=self.ub_normal,
            producto=self.producto_seco,
            lote="L-AJ-1",
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("10.0000"),
        )
        SolicitudAjusteInventario.objects.create(
            existencia=ex,
            cantidad_actual=Decimal("20.000"),
            cantidad_propuesta=Decimal("17.500"),
            motivo="Diferencia detectada en conteo cíclico",
        )

        res = inv.get("/api/bodega/mermas-danados/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["pendientes_ajuste_count"], 1)
        self.assertEqual(len(res.data["solicitudes_ajuste"]), 1)
        self.assertEqual(res.data["solicitudes_ajuste"][0]["diferencia"], "-2.500")
