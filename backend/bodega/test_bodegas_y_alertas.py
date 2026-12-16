from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog, Role, RoleCode, User
from bodega.models import (
    AlertaStockMinimo,
    EstadoJornadaBodega,
    Existencia,
    JornadaBodega,
    KardexMovimiento,
    ManifiestoBodegaSeca,
    Movimiento,
    StockBodega,
    TipoMovimiento,
    TipoUbicacion,
)
from bodega.services import (
    StockError,
    aplicar_movimiento,
    asegurar_tres_bodegas,
    ubicacion_bodega_seca,
    ubicacion_cuarto_frio,
    ubicacion_default,
)
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, TipoVehiculo, Vehiculo
from distribucion.services import agregar_linea
from facturacion.models import EstadoTurnoCaja, FormaPago, TurnoCaja
from facturacion.services import FacturaError, facturar
from productos.models import Producto, TipoImpuesto, UnidadMedida


class BodegasYAlertasTests(TestCase):
    def setUp(self):
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia"},
        )
        self.gerencia = User.objects.create_user(
            username="gerencia_test",
            password="pass1234",
            role=self.role_gerencia,
            is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.gerencia)

        self.ub_normal, self.ub_frio, self.ub_seca = asegurar_tres_bodegas()
        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="pdv-principal",
            defaults={"name": "Sala de Ventas", "activo": True},
        )
        TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerencia,
            monto_inicial=Decimal("100.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )
        JornadaBodega.objects.create(
            fecha=timezone.localdate(),
            abierta_por=self.gerencia,
            estado=EstadoJornadaBodega.ABIERTA,
        )

        self.producto = Producto.objects.create(
            codigo="P-SECA-01",
            nombre="Harina Empanizadora",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            costo_ultimo=Decimal("50.00"),
            costo_promedio=Decimal("50.00"),
            precio_base=Decimal("80.00"),
            margen_minimo_porcentaje=Decimal("10.00"),
            bodega_asignada=self.ub_seca,
        )
        self.cliente_pollolandia = Cliente.objects.create(
            codigo="CLI-POLLO",
            nombre="Pollolandia S.A.",
            punto=self.punto,
            activo=True,
        )
        self.cliente_otro = Cliente.objects.create(
            codigo="CLI-OTRO",
            nombre="Comedor El Centro",
            punto=self.punto,
            activo=True,
        )

    def test_tres_bodegas_y_manifiesto_bodega_seca(self):
        self.assertEqual(self.ub_normal.tipo, TipoUbicacion.BODEGA_PRINCIPAL)
        self.assertEqual(self.ub_frio.tipo, TipoUbicacion.CUARTO_FRIO)
        self.assertEqual(self.ub_seca.tipo, TipoUbicacion.BODEGA_SECA)

        resp = self.client.post(
            "/api/bodega/manifiestos-seca/",
            {
                "numero_manifiesto": "MAN-2026-001",
                "fecha": timezone.localdate().isoformat(),
                "proveedor_origen": "Planta Central Honduras",
                "nota": "Ingreso inicial",
                "lineas": [
                    {
                        "producto_id": self.producto.id,
                        "cantidad": "25.000",
                        "costo_unitario": "50.0000",
                        "lote": "L-SECA-1",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["numero_manifiesto"], "MAN-2026-001")

        # Existencia sumada directamente a Bodega Seca y Kárdex separado por bodega
        ex_seca = Existencia.objects.get(producto=self.producto, ubicacion=self.ub_seca)
        self.assertEqual(ex_seca.cantidad, Decimal("25.000"))
        self.assertFalse(Existencia.objects.filter(producto=self.producto, ubicacion=self.ub_normal).exists())
        self.assertTrue(
            KardexMovimiento.objects.filter(
                producto=self.producto,
                ubicacion=self.ub_seca,
                documento="MAN-MAN-2026-001",
            ).exists()
        )

        # Historial de manifiestos
        hist = self.client.get("/api/bodega/manifiestos-seca/")
        self.assertEqual(hist.status_code, 200)
        self.assertEqual(len(hist.data["results"]), 1)
        self.assertEqual(hist.data["results"][0]["numero_manifiesto"], "MAN-2026-001")
        self.assertTrue(ManifiestoBodegaSeca.objects.filter(numero_manifiesto="MAN-2026-001").exists())

    def test_bodega_seca_solo_vende_a_pollolandia(self):
        ex_seca = Existencia.objects.create(
            ubicacion=self.ub_seca,
            producto=self.producto,
            lote="L-01",
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("50.0000"),
        )

        # Bloqueado para cliente distinto de Pollolandia
        with self.assertRaises(FacturaError) as ctx:
            facturar(
                punto=self.punto,
                cliente=self.cliente_otro,
                fecha=timezone.localdate(),
                lineas=[{"existencia_id": ex_seca.id, "cantidad": Decimal("2.000"), "precio_unitario": Decimal("80.00")}],
                pagos=[{"forma": FormaPago.EFECTIVO, "monto": Decimal("184.00")}],
                usuario=self.gerencia,
            )
        self.assertIn("Pollolandia", str(ctx.exception))

        # Bloqueado cargar Bodega Seca a camión de ruta general
        veh = Vehiculo.objects.create(codigo="CAM-01", nombre="Camión 1", tipo=TipoVehiculo.CAMION)
        carga = Carga.objects.create(vehiculo=veh, fecha=timezone.localdate(), creado_por=self.gerencia)
        with self.assertRaises(StockError) as ctx_carga:
            agregar_linea(carga, ex_seca.id, Decimal("5.000"), self.gerencia)
        self.assertIn("Pollolandia", str(ctx_carga.exception))

        # Permitido facturar a Pollolandia
        factura = facturar(
            punto=self.punto,
            cliente=self.cliente_pollolandia,
            fecha=timezone.localdate(),
            lineas=[{"existencia_id": ex_seca.id, "cantidad": Decimal("2.000"), "precio_unitario": Decimal("80.00")}],
            pagos=[{"forma": FormaPago.EFECTIVO, "monto": Decimal("184.00")}],
            usuario=self.gerencia,
        )
        self.assertIsNotNone(factura.pk)
        ex_seca.refresh_from_db()
        self.assertEqual(ex_seca.cantidad, Decimal("18.000"))

    def test_alerta_stock_minimo_por_bodega_y_gerencia(self):
        prod_normal = Producto.objects.create(
            codigo="P-NORM-01",
            nombre="Pollo Entero",
            unidad=UnidadMedida.LIBRA,
            costo_ultimo=Decimal("30.00"),
            costo_promedio=Decimal("30.00"),
            precio_base=Decimal("45.00"),
            bodega_asignada=self.ub_normal,
        )
        mov_in = Movimiento.objects.create(
            ubicacion=self.ub_normal,
            tipo=TipoMovimiento.INGRESO,
            producto=prod_normal,
            cantidad=Decimal("15.000"),
            costo_unitario=Decimal("30.0000"),
            creado_por=self.gerencia,
        )
        aplicar_movimiento(mov_in)

        # Configurar stock_minimo = 10.000 en Bodega Normal
        res_min = self.client.post(
            "/api/bodega/stock-minimo/",
            {"producto_id": prod_normal.id, "ubicacion_id": self.ub_normal.id, "stock_minimo": "10.000"},
            format="json",
        )
        self.assertEqual(res_min.status_code, 200)
        self.assertEqual(
            StockBodega.objects.get(producto=prod_normal, ubicacion=self.ub_normal).stock_minimo,
            Decimal("10.000"),
        )
        self.assertFalse(AlertaStockMinimo.objects.filter(producto=prod_normal, resuelta=False).exists())

        # Salida de 6 -> queda 9 <= 10 -> genera alerta a Gerencia
        mov_out = Movimiento.objects.create(
            ubicacion=self.ub_normal,
            tipo=TipoMovimiento.SALIDA_DANADO,
            producto=prod_normal,
            cantidad=Decimal("6.000"),
            creado_por=self.gerencia,
        )
        aplicar_movimiento(mov_out)

        alerta = AlertaStockMinimo.objects.filter(producto=prod_normal, ubicacion=self.ub_normal, resuelta=False).first()
        self.assertIsNotNone(alerta)
        self.assertEqual(alerta.existencia_actual, Decimal("9.000"))

        # Visible en Panel de Gerencia (/api/gerencia/operacion-vivo/)
        vivo = self.client.get("/api/gerencia/operacion-vivo/")
        self.assertEqual(vivo.status_code, 200)
        self.assertTrue(
            any(a["producto_id"] == prod_normal.id for a in vivo.data["alertas_stock_minimo"])
        )

        # Reabastecer +5 -> 14 > 10 -> resuelve automáticamente la alerta
        mov_restock = Movimiento.objects.create(
            ubicacion=self.ub_normal,
            tipo=TipoMovimiento.INGRESO,
            producto=prod_normal,
            cantidad=Decimal("5.000"),
            costo_unitario=Decimal("30.0000"),
            creado_por=self.gerencia,
        )
        aplicar_movimiento(mov_restock)
        alerta.refresh_from_db()
        self.assertTrue(alerta.resuelta)

    def test_alerta_precio_bajo_minimo_ganancia_en_pantallas(self):
        # precio_minimo_ganancia_efectivo = 50 * 1.10 = 55.00
        self.assertEqual(self.producto.precio_minimo_ganancia_efectivo, Decimal("55.00"))

        # 1) Edición de producto por debajo del mínimo de ganancia (52.00 < 55.00)
        res_edit = self.client.patch(
            f"/api/productos/{self.producto.id}/",
            {"precio_base": "52.00"},
            format="json",
        )
        self.assertEqual(res_edit.status_code, 200, res_edit.data)
        self.assertIn("alerta_precio_bajo_minimo", res_edit.data)
        self.assertTrue(
            AuditLog.objects.filter(
                modulo="PRODUCTOS",
                accion="ALERTA_PRECIO_BAJO_MINIMO",
                referencia="P-SECA-01",
            ).exists()
        )

        # 2) Precio especial por debajo del mínimo de ganancia (51.00 < 55.00)
        res_esp = self.client.post(
            "/api/productos/precios-especiales/",
            {
                "cliente_id": self.cliente_pollolandia.id,
                "producto_id": self.producto.id,
                "precio_especial": "51.00",
                "autorizar_bajo_minimo": True,
                "motivo_autorizacion": "Promoción autorizada",
            },
            format="json",
        )
        self.assertEqual(res_esp.status_code, 201, res_esp.data)
        self.assertIn("alerta_precio_bajo_minimo", res_esp.data)

        # 3) Facturación por debajo del mínimo de ganancia (51.00 < 55.00)
        ex_seca = Existencia.objects.create(
            ubicacion=self.ub_seca,
            producto=self.producto,
            lote="L-GAN-1",
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("50.0000"),
        )
        facturar(
            punto=self.punto,
            cliente=self.cliente_pollolandia,
            fecha=timezone.localdate(),
            lineas=[{"existencia_id": ex_seca.id, "cantidad": Decimal("1.000"), "precio_unitario": Decimal("51.00")}],
            pagos=[{"forma": FormaPago.EFECTIVO, "monto": Decimal("58.65")}],
            usuario=self.gerencia,
        )
        self.assertTrue(
            AuditLog.objects.filter(
                modulo="FACTURACION",
                accion="ALERTA_PRECIO_BAJO_MINIMO",
            ).exists()
        )

        # Visible en Panel de Gerencia (/api/gerencia/operacion-vivo/)
        vivo = self.client.get("/api/gerencia/operacion-vivo/")
        self.assertEqual(vivo.status_code, 200)
        self.assertGreaterEqual(len(vivo.data["alertas_precio_bajo_minimo"]), 3)
