from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AlertaSistema, Role, RoleCode, User
from bodega.models import (
    AlertaStockMinimo,
    EstadoJornadaBodega,
    Existencia,
    JornadaBodega,
    Movimiento,
    TipoMovimiento,
)
from bodega.services import aplicar_movimiento, asegurar_tres_bodegas
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, TipoVehiculo, Vehiculo
from distribucion.services import agregar_linea
from facturacion.models import EstadoTurnoCaja, FormaPago, TurnoCaja
from facturacion.services import facturar
from productos.models import Producto, TipoImpuesto, UnidadMedida


class AlertasStockMinimoTests(TestCase):
    def setUp(self):
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia"},
        )
        self.role_bodega, _ = Role.objects.get_or_create(
            code=RoleCode.INVENTARIO,
            defaults={"name": "Inventario"},
        )
        self.role_vendedor, _ = Role.objects.get_or_create(
            code=RoleCode.VENDEDOR,
            defaults={"name": "Vendedor"},
        )

        self.gerencia = User.objects.create_user(
            username="gerencia_stock_test",
            password="pass1234",
            role=self.role_gerencia,
            is_superuser=True,
        )
        self.bodega_user = User.objects.create_user(
            username="bodega_stock_test",
            password="pass1234",
            role=self.role_bodega,
        )
        self.vendedor_user = User.objects.create_user(
            username="vendedor_stock_test",
            password="pass1234",
            role=self.role_vendedor,
        )

        self.ub_normal, _ub_frio, _ub_seca = asegurar_tres_bodegas()
        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="pdv-stock-test",
            defaults={"name": "Sala de Ventas Test", "activo": True},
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
            codigo="P-ALR-01",
            nombre="Pechuga de Pollo",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.ISV_15,
            costo_ultimo=Decimal("35.00"),
            costo_promedio=Decimal("35.00"),
            precio_base=Decimal("55.00"),
            minima=Decimal("15.00"),
            stock_minimo=Decimal("15.00"),
            stock_maximo=Decimal("100.00"),
            bodega_asignada=self.ub_normal,
        )

    def _client_for(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_alerta_activada_y_visible_para_bodega_y_gerencia(self):
        # Ingreso inicial de 20 (por encima del mínimo 15)
        aplicar_movimiento(
            Movimiento.objects.create(
                ubicacion=self.ub_normal,
                tipo=TipoMovimiento.INGRESO,
                producto=self.producto,
                cantidad=Decimal("20.000"),
                costo_unitario=Decimal("35.0000"),
                creado_por=self.gerencia,
            )
        )
        self.assertFalse(AlertaStockMinimo.objects.filter(producto=self.producto, resuelta=False).exists())

        # 1) Salida de bodega de 12 -> queda 8 (< 15) -> activa alerta
        aplicar_movimiento(
            Movimiento.objects.create(
                ubicacion=self.ub_normal,
                tipo=TipoMovimiento.SALIDA_DANADO,
                producto=self.producto,
                cantidad=Decimal("12.000"),
                creado_por=self.gerencia,
            )
        )

        esperado = "Stock bajo: Pechuga de Pollo (Actual: 8 / Mínimo: 15) — requiere abastecimiento"
        alerta_bodega = AlertaStockMinimo.objects.filter(
            producto=self.producto,
            ubicacion=self.ub_normal,
            resuelta=False,
        ).first()
        self.assertIsNotNone(alerta_bodega)
        self.assertEqual(alerta_bodega.mensaje, esperado)

        alerta_sys = AlertaSistema.objects.filter(
            clave_unica=f"stock_min:{alerta_bodega.id}",
            resuelta=False,
        ).first()
        self.assertIsNotNone(alerta_sys)
        self.assertEqual(alerta_sys.mensaje, esperado)

        # Visible para Bodega (inventario) y Gerencia, pero no para Vendedor
        res_bodega = self._client_for(self.bodega_user).get("/api/alertas/centro/?estado=activas")
        self.assertEqual(res_bodega.status_code, 200)
        self.assertTrue(any(a["mensaje"] == esperado for a in res_bodega.data["alertas"]))

        res_gerencia = self._client_for(self.gerencia).get("/api/alertas/centro/?estado=activas")
        self.assertEqual(res_gerencia.status_code, 200)
        self.assertTrue(any(a["mensaje"] == esperado for a in res_gerencia.data["alertas"]))

        res_vendedor = self._client_for(self.vendedor_user).get("/api/alertas/centro/?estado=activas")
        self.assertEqual(res_vendedor.status_code, 200)
        self.assertFalse(any(a["mensaje"] == esperado for a in res_vendedor.data["alertas"]))

        # También visible en Panel de Gerencia (/api/gerencia/operacion-vivo/)
        vivo = self._client_for(self.gerencia).get("/api/gerencia/operacion-vivo/")
        self.assertEqual(vivo.status_code, 200)
        self.assertTrue(
            any(a["producto_id"] == self.producto.id and a["mensaje"] == esperado for a in vivo.data["alertas_stock_minimo"])
        )

        # 2) Despacho a ruta actualiza la alerta con el nuevo stock (8 - 3 = 5)
        vehiculo = Vehiculo.objects.create(codigo="CAM-TST", nombre="Camión Test", tipo=TipoVehiculo.CAMION)
        carga = Carga.objects.create(vehiculo=vehiculo, fecha=timezone.localdate(), creado_por=self.gerencia)
        ex_bodega = Existencia.objects.get(producto=self.producto, ubicacion=self.ub_normal)
        agregar_linea(carga, ex_bodega.id, Decimal("3.000"), self.gerencia)
        alerta_bodega.refresh_from_db()
        self.assertEqual(
            alerta_bodega.mensaje,
            "Stock bajo: Pechuga de Pollo (Actual: 5 / Mínimo: 15) — requiere abastecimiento",
        )

        # 3) Facturación en punto de venta dispara verificación de stock mínimo
        from facturacion.services import ubicacion_de_punto

        ub_pos = ubicacion_de_punto(self.punto)
        ex_pos = Existencia.objects.create(
            ubicacion=ub_pos,
            producto=self.producto,
            lote="L-POS-1",
            cantidad=Decimal("16.000"),
            costo_unitario=Decimal("35.0000"),
        )
        cliente = Cliente.objects.create(codigo="CLI-TST", nombre="Cliente Test", punto=self.punto, activo=True)
        facturar(
            punto=self.punto,
            cliente=cliente,
            fecha=timezone.localdate(),
            lineas=[{"existencia_id": ex_pos.id, "cantidad": Decimal("4.000"), "precio_unitario": Decimal("55.00")}],
            pagos=[{"forma": FormaPago.EFECTIVO, "monto": Decimal("253.00")}],
            usuario=self.gerencia,
        )
        alerta_pos = AlertaStockMinimo.objects.filter(
            producto=self.producto,
            ubicacion=ub_pos,
            resuelta=False,
        ).first()
        self.assertIsNotNone(alerta_pos)
        self.assertEqual(
            alerta_pos.mensaje,
            "Stock bajo: Pechuga de Pollo (Actual: 12 / Mínimo: 15) — requiere abastecimiento",
        )

    def test_alerta_se_resuelve_al_reabastecer(self):
        aplicar_movimiento(
            Movimiento.objects.create(
                ubicacion=self.ub_normal,
                tipo=TipoMovimiento.INGRESO,
                producto=self.producto,
                cantidad=Decimal("8.000"),
                costo_unitario=Decimal("35.0000"),
                creado_por=self.gerencia,
            )
        )
        alerta_bodega = AlertaStockMinimo.objects.filter(
            producto=self.producto,
            ubicacion=self.ub_normal,
            resuelta=False,
        ).first()
        self.assertIsNotNone(alerta_bodega)
        self.assertTrue(
            AlertaSistema.objects.filter(clave_unica=f"stock_min:{alerta_bodega.id}", resuelta=False).exists()
        )

        # Reabastecer +12 -> queda 20 (>= 15) -> resuelve automáticamente
        aplicar_movimiento(
            Movimiento.objects.create(
                ubicacion=self.ub_normal,
                tipo=TipoMovimiento.INGRESO,
                producto=self.producto,
                cantidad=Decimal("12.000"),
                costo_unitario=Decimal("35.0000"),
                creado_por=self.gerencia,
            )
        )
        alerta_bodega.refresh_from_db()
        self.assertTrue(alerta_bodega.resuelta)
        alerta_sys = AlertaSistema.objects.get(clave_unica=f"stock_min:{alerta_bodega.id}")
        self.assertTrue(alerta_sys.resuelta)

        for user in (self.bodega_user, self.gerencia):
            res = self._client_for(user).get("/api/alertas/centro/?estado=activas")
            self.assertEqual(res.status_code, 200)
            self.assertFalse(any(a["id"] == alerta_sys.id for a in res.data["alertas"]))

    def test_stock_maximo_opcional_validacion_y_no_bloqueo(self):
        cli = self._client_for(self.gerencia)

        # 1) Crear producto sin stock_maximo (opcional)
        res_ok = cli.post(
            "/api/productos/",
            {
                "codigo": "P-OPT-01",
                "nombre": "Producto Sin Máximo",
                "unidad": UnidadMedida.UNIDAD,
                "precio_base": "50.00",
                "stock_minimo": "15.00",
                "stock_maximo": None,
            },
            format="json",
        )
        self.assertEqual(res_ok.status_code, 201, res_ok.data)
        self.assertIsNone(res_ok.data["stock_maximo"])
        self.assertEqual(res_ok.data["stock_minimo"], "15.00")

        # 2) Validación: stock_maximo < stock_minimo falla en modelo y en endpoints
        prod_bad = Producto(
            codigo="P-BAD-01",
            nombre="Producto Inválido",
            stock_minimo=Decimal("20.00"),
            stock_maximo=Decimal("10.00"),
        )
        with self.assertRaises(ValidationError):
            prod_bad.full_clean()

        res_bad_prod = cli.post(
            "/api/productos/",
            {
                "codigo": "P-BAD-02",
                "nombre": "Producto Inválido API",
                "unidad": UnidadMedida.UNIDAD,
                "precio_base": "50.00",
                "stock_minimo": "20.00",
                "stock_maximo": "10.00",
            },
            format="json",
        )
        self.assertEqual(res_bad_prod.status_code, 400)
        self.assertIn("stock_maximo", res_bad_prod.data.get("errores", res_bad_prod.data))

        res_bad_bodega = cli.post(
            "/api/bodega/stock-minimo/",
            {
                "producto_id": self.producto.id,
                "ubicacion_id": self.ub_normal.id,
                "stock_minimo": "30.000",
                "stock_maximo": "20.000",
            },
            format="json",
        )
        self.assertEqual(res_bad_bodega.status_code, 400)
        self.assertIn("stock_maximo", res_bad_bodega.data.get("errores", res_bad_bodega.data))

        # 3) Superar stock_maximo NO bloquea entrada y activa indicador discreto sobre_stock_maximo
        aplicar_movimiento(
            Movimiento.objects.create(
                ubicacion=self.ub_normal,
                tipo=TipoMovimiento.INGRESO,
                producto=self.producto,
                cantidad=Decimal("120.000"),
                costo_unitario=Decimal("35.0000"),
                creado_por=self.gerencia,
            )
        )
        res_ex = cli.get("/api/bodega/existencias/")
        self.assertEqual(res_ex.status_code, 200)
        item = next((x for x in res_ex.data if x["producto"] == self.producto.id), None)
        self.assertIsNotNone(item)
        self.assertEqual(item["stock_maximo"], "100.000")
        self.assertTrue(item["sobre_stock_maximo"])
        self.assertFalse(item["bajo_stock_minimo"])
