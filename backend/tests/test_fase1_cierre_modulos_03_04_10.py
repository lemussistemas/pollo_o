from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.kardex import ubicacion_de_punto
from bodega.models import (
    Compra,
    CompraLinea,
    CondicionCompra,
    ConteoFisico,
    DevolucionCompra,
    EstadoCompra,
    EstadoConteoFisico,
    EstadoProgramacionPago,
    Existencia,
    KardexMovimiento,
    PagoProveedor,
    ProgramacionPagoCxP,
    TipoKardex,
    clave_de,
)
from bodega.services import asegurar_tres_bodegas, ubicacion_cuarto_frio
from clientes.models import Cliente, PuntoVenta
from facturacion.models import (
    CanalFactura,
    DevolucionCliente,
    EstadoFactura,
    EstadoTurnoCaja,
    Factura,
    FacturaLinea,
    NotaCredito,
    Pago,
    TurnoCaja,
)
from libros.models import CondicionProveedor, PartidaContable, Proveedor
from libros.motor_contable import seed_catalogo_y_reglas
from productos.models import Producto

User = get_user_model()


class Fase1CierreModulos030410Tests(TestCase):
    def setUp(self):
        call_command("seed_roles")
        seed_catalogo_y_reglas()
        asegurar_tres_bodegas()

        self.role_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        self.role_inventario = Role.objects.get(code=RoleCode.INVENTARIO)

        self.gerente_1 = User.objects.create_user(
            username="ger_cierre_1",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.gerente_2 = User.objects.create_user(
            username="ger_cierre_2",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.bodega_user = User.objects.create_user(
            username="bod_cierre_1",
            password="pass1234",
            role=self.role_inventario,
        )

        self.ub_cf = ubicacion_cuarto_frio()
        self.punto = PuntoVenta.objects.create(code="sala_de_ventas_test", name="Sala Test", activo=True)
        self.ub_pos = ubicacion_de_punto(self.punto)

        self.prod_a = Producto.objects.create(
            codigo="POLLO-ENT-01",
            nombre="Pollo Entero Fresco",
            unidad="libra",
            precio_base=Decimal("50.00"),
            costo_promedio=Decimal("32.0000"),
            costo_ultimo=Decimal("32.0000"),
            tipo_impuesto="exento",
            activo=True,
        )
        self.prod_b = Producto.objects.create(
            codigo="ALITA-01",
            nombre="Alita de Pollo",
            unidad="libra",
            precio_base=Decimal("60.00"),
            costo_promedio=Decimal("40.0000"),
            costo_ultimo=Decimal("40.0000"),
            tipo_impuesto="isv_15",
            activo=True,
        )
        self.prod_c = Producto.objects.create(
            codigo="PECHUGA-01",
            nombre="Pechuga Especial",
            unidad="libra",
            precio_base=Decimal("100.00"),
            costo_promedio=Decimal("65.0000"),
            costo_ultimo=Decimal("65.0000"),
            tipo_impuesto="exento",
            activo=True,
        )

        self.ex_a = Existencia.objects.create(
            ubicacion=self.ub_cf,
            producto=self.prod_a,
            lote="L-CF-01",
            cantidad=Decimal("100.000"),
            costo_unitario=Decimal("32.0000"),
        )
        self.ex_b = Existencia.objects.create(
            ubicacion=self.ub_cf,
            producto=self.prod_b,
            lote="L-CF-02",
            cantidad=Decimal("50.000"),
            costo_unitario=Decimal("40.0000"),
        )

        self.proveedor = Proveedor.objects.create(
            nombre="Avícola Norte S.A.",
            rtn="08011999000111",
            condicion_pago=CondicionProveedor.CREDITO,
            dias_credito=30,
            activo=True,
        )
        self.cliente = Cliente.objects.create(
            nombre="Comedor El Buen Gusto",
            punto=self.punto,
            activo=True,
        )

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def test_conteo_fisico_ciego_y_conciliacion_contable(self):
        c_bod = self._client(self.bodega_user)
        c_ger = self._client(self.gerente_1)

        # 1. Crear hoja de conteo ciego en Cuarto Frío
        res_create = c_bod.post(
            "/api/bodega/conteos-fisicos/",
            {"ubicacion_id": self.ub_cf.id, "modo_ciego": True, "nota": "Conteo ciego semanal"},
            format="json",
        )
        self.assertEqual(res_create.status_code, 201, res_create.content)
        conteo_data = res_create.data["conteo"]
        self.assertEqual(conteo_data["estado"], EstadoConteoFisico.EN_CONTEO)
        self.assertTrue(conteo_data["ciego_activo"])
        # Modo ciego: existencia_sistema y diferencia deben estar ocultas (None)
        for linea in conteo_data["lineas"]:
            self.assertIsNone(linea["existencia_sistema"])
            self.assertIsNone(linea["diferencia"])

        linea_a = next(l for l in conteo_data["lineas"] if l["producto_id"] == self.prod_a.id)
        linea_b = next(l for l in conteo_data["lineas"] if l["producto_id"] == self.prod_b.id)

        # 2. Capturar conteo físico: prod_a sobrante (+5), prod_b faltante (-3)
        res_cap = c_bod.post(
            f"/api/bodega/conteos-fisicos/{conteo_data['id']}/registrar-conteo/",
            {
                "lineas": [
                    {"linea_id": linea_a["id"], "existencia_fisica": "105.000", "nota": "Sobrante"},
                    {"linea_id": linea_b["id"], "existencia_fisica": "47.000", "nota": "Faltante"},
                ]
            },
            format="json",
        )
        self.assertEqual(res_cap.status_code, 200, res_cap.content)
        self.assertTrue(res_cap.data["conteo"]["ciego_activo"])

        # 3. Cerrar conteo -> revela diferencias
        res_close = c_bod.post(
            f"/api/bodega/conteos-fisicos/{conteo_data['id']}/cerrar-conteo/",
            {},
            format="json",
        )
        self.assertEqual(res_close.status_code, 200, res_close.content)
        cerrado = res_close.data["conteo"]
        self.assertFalse(cerrado["ciego_activo"])
        self.assertEqual(cerrado["total_sobrante_valor"], "160.00")  # 5 * 32
        self.assertEqual(cerrado["total_faltante_valor"], "120.00")  # 3 * 40

        # 4. Anti auto-aprobación: si gerente_1 crea otro conteo, no puede conciliarlo él mismo
        res_self = c_ger.post(
            "/api/bodega/conteos-fisicos/",
            {"ubicacion_id": self.ub_cf.id, "modo_ciego": True},
            format="json",
        )
        self.assertEqual(res_self.status_code, 201)
        self_id = res_self.data["conteo"]["id"]
        c_ger.post(
            f"/api/bodega/conteos-fisicos/{self_id}/registrar-conteo/",
            {"lineas": [{"linea_id": l["id"], "existencia_fisica": "10.000"} for l in res_self.data["conteo"]["lineas"]]},
            format="json",
        )
        c_ger.post(f"/api/bodega/conteos-fisicos/{self_id}/cerrar-conteo/", {}, format="json")
        res_block = c_ger.post(f"/api/bodega/conteos-fisicos/{self_id}/conciliar/", {}, format="json")
        self.assertEqual(res_block.status_code, 403)

        # 5. Conciliar el conteo original por Gerencia distinta
        res_conc = c_ger.post(
            f"/api/bodega/conteos-fisicos/{conteo_data['id']}/conciliar/",
            {"comentario": "Conciliación aprobada"},
            format="json",
        )
        self.assertEqual(res_conc.status_code, 200, res_conc.content)
        self.assertEqual(res_conc.data["conteo"]["estado"], EstadoConteoFisico.CONCILIADO)

        self.ex_a.refresh_from_db()
        self.ex_b.refresh_from_db()
        self.assertEqual(self.ex_a.cantidad, Decimal("105.000"))
        self.assertEqual(self.ex_b.cantidad, Decimal("47.000"))

        self.assertTrue(
            KardexMovimiento.objects.filter(
                documento=cerrado["codigo"],
                producto=self.prod_a,
                tipo_movimiento=TipoKardex.AJUSTE_ENTRADA,
                entrada_cantidad=Decimal("5.000"),
            ).exists()
        )
        self.assertTrue(
            KardexMovimiento.objects.filter(
                documento=cerrado["codigo"],
                producto=self.prod_b,
                tipo_movimiento=TipoKardex.AJUSTE_SALIDA,
                salida_cantidad=Decimal("3.000"),
            ).exists()
        )

        partida = PartidaContable.objects.get(clave_unica=f"conteo_fisico:{conteo_data['id']}")
        self.assertEqual(partida.total_debe, partida.total_haber)
        self.assertEqual(partida.total_debe, Decimal("280.00"))

    def test_devolucion_formal_a_proveedor(self):
        c_ger = self._client(self.gerente_1)
        hoy = timezone.localdate()

        compra = Compra.objects.create(
            proveedor=self.proveedor,
            numero_factura="FAC-PROV-9001",
            fecha=hoy,
            condicion_pago=CondicionCompra.CREDITO,
            ubicacion_destino=self.ub_cf,
            estado=EstadoCompra.CONFIRMADA,
            subtotal=Decimal("2000.00"),
            impuesto=Decimal("300.00"),
            total=Decimal("2300.00"),
            creado_por=self.bodega_user,
        )
        cl = CompraLinea.objects.create(
            compra=compra,
            producto=self.prod_b,
            cantidad=Decimal("50.000"),
            cantidad_recibida=Decimal("50.000"),
            costo_unitario=Decimal("40.0000"),
            tasa_impuesto=Decimal("15.00"),
            base_imponible=Decimal("2000.00"),
            impuesto_monto=Decimal("300.00"),
            total_linea=Decimal("2300.00"),
            lote="L-CF-02",
            lote_recibido="L-CF-02",
        )

        res_dev = c_ger.post(
            f"/api/compras/{compra.id}/devoluciones/",
            {
                "numero_nota_proveedor": "NC-PROV-555",
                "motivo": "Producto con empaque dañado",
                "lineas": [{"compra_linea_id": cl.id, "cantidad": "10.000"}],
            },
            format="json",
        )
        self.assertEqual(res_dev.status_code, 201, res_dev.content)

        # Rebaja de inventario (50 - 10 = 40)
        self.ex_b.refresh_from_db()
        self.assertEqual(self.ex_b.cantidad, Decimal("40.000"))

        # Rebaja de CxP (10 * 40 = 400 + 15% ISV 60 = 460 -> 2300 - 460 = 1840)
        compra.refresh_from_db()
        self.assertEqual(compra.devuelto(), Decimal("460.00"))
        self.assertEqual(compra.saldo_pendiente(), Decimal("1840.00"))

        # Kárdex de salida por devolución a proveedor
        dev_id = res_dev.data["devolucion"]["id"]
        dev_obj = DevolucionCompra.objects.get(pk=dev_id)
        self.assertTrue(
            KardexMovimiento.objects.filter(
                producto=self.prod_b,
                tipo_movimiento=TipoKardex.DEVOLUCION_PROVEEDOR,
                salida_cantidad=Decimal("10.000"),
                documento__startswith=dev_obj.codigo,
            ).exists()
        )

        # Asiento contable balanceado
        partida = PartidaContable.objects.get(clave_unica=f"devolucion_compra:{dev_id}")
        self.assertEqual(partida.total_debe, Decimal("460.00"))
        self.assertEqual(partida.total_haber, Decimal("460.00"))

    def test_programacion_y_autorizacion_pagos_cxp(self):
        c_bod = self._client(self.bodega_user)
        c_ger1 = self._client(self.gerente_1)
        c_ger2 = self._client(self.gerente_2)
        hoy = timezone.localdate()

        c1 = Compra.objects.create(
            proveedor=self.proveedor,
            numero_factura="FAC-CXP-1",
            fecha=hoy,
            condicion_pago=CondicionCompra.CREDITO,
            ubicacion_destino=self.ub_cf,
            estado=EstadoCompra.CONFIRMADA,
            subtotal=Decimal("1000.00"),
            total=Decimal("1000.00"),
            creado_por=self.bodega_user,
        )
        c2 = Compra.objects.create(
            proveedor=self.proveedor,
            numero_factura="FAC-CXP-2",
            fecha=hoy,
            condicion_pago=CondicionCompra.CREDITO,
            ubicacion_destino=self.ub_cf,
            estado=EstadoCompra.CONFIRMADA,
            subtotal=Decimal("500.00"),
            total=Decimal("500.00"),
            creado_por=self.bodega_user,
        )

        # 1. Gerente 1 crea programación de pagos
        res_prog = c_ger1.post(
            "/api/cxp/programaciones/",
            {
                "fecha_programada": hoy.isoformat(),
                "forma_pago": "transferencia",
                "banco": "atlantida",
                "nota": "Lote semanal",
                "lineas": [
                    {"compra_id": c1.id, "monto_programado": "600.00"},
                    {"compra_id": c2.id, "monto_programado": "500.00"},
                ],
            },
            format="json",
        )
        self.assertEqual(res_prog.status_code, 201, res_prog.content)
        prog_id = res_prog.data["programacion"]["id"]
        self.assertEqual(res_prog.data["programacion"]["estado"], EstadoProgramacionPago.PENDIENTE_APROBACION)
        self.assertEqual(res_prog.data["programacion"]["monto_total"], "1100.00")

        # 2. No se puede ejecutar antes de aprobar
        res_ejec_early = c_ger1.post(f"/api/cxp/programaciones/{prog_id}/ejecutar/", {}, format="json")
        self.assertEqual(res_ejec_early.status_code, 400)

        # 3. Anti auto-aprobación: gerente_1 no puede aprobar su propia programación
        res_self_apr = c_ger1.post(
            f"/api/cxp/programaciones/{prog_id}/decidir/",
            {"decision": "aprobar"},
            format="json",
        )
        self.assertEqual(res_self_apr.status_code, 403)

        # 4. Gerente 2 aprueba
        res_apr = c_ger2.post(
            f"/api/cxp/programaciones/{prog_id}/decidir/",
            {"decision": "aprobar", "comentario": "Autorizado para desembolso"},
            format="json",
        )
        self.assertEqual(res_apr.status_code, 200, res_apr.content)
        self.assertEqual(res_apr.data["programacion"]["estado"], EstadoProgramacionPago.APROBADO)

        # 5. Ejecutar desembolso
        res_ejec = c_ger1.post(
            f"/api/cxp/programaciones/{prog_id}/ejecutar/",
            {"referencia": "TRF-9988"},
            format="json",
        )
        self.assertEqual(res_ejec.status_code, 200, res_ejec.content)
        self.assertEqual(res_ejec.data["programacion"]["estado"], EstadoProgramacionPago.EJECUTADO)

        self.assertEqual(c1.saldo_pendiente(), Decimal("400.00"))
        self.assertEqual(c2.saldo_pendiente(), Decimal("0.00"))
        self.assertEqual(PagoProveedor.objects.filter(compra__in=[c1, c2]).count(), 2)

        # Contabilización de pagos
        for pago in PagoProveedor.objects.filter(compra__in=[c1, c2]):
            p = PartidaContable.objects.get(clave_unica=f"pago_proveedor:{pago.pk}")
            self.assertEqual(p.total_debe, p.total_haber)

        # Evitar unused warning
        self.assertIsNotNone(c_bod)

    def test_devolucion_clientes_dia_diferente_tres_decisiones(self):
        c_ger = self._client(self.gerente_1)
        hoy = timezone.localdate()
        ayer = hoy - timedelta(days=1)

        # Inventario en POS para facturar y reemplazar
        ex_pos_a = Existencia.objects.create(
            ubicacion=self.ub_pos,
            producto=self.prod_a,
            lote="L-POS-A",
            cantidad=Decimal("40.000"),
            costo_unitario=Decimal("32.0000"),
        )
        Existencia.objects.create(
            ubicacion=self.ub_pos,
            producto=self.prod_c,
            lote="L-POS-C",
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("65.0000"),
        )
        TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerente_1,
            monto_inicial=Decimal("1000.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )

        # Factura emitida AYER por 4 lb de prod_a (L 200) y 2 lb de prod_c (L 200)
        fac = Factura.objects.create(
            punto=self.punto,
            cliente=self.cliente,
            canal=CanalFactura.PDV,
            fecha=ayer,
            estado=EstadoFactura.VIGENTE,
            exenta=Decimal("400.00"),
            total_documento=Decimal("400.00"),
            creado_por=self.bodega_user,
        )
        fl_a = FacturaLinea.objects.create(
            factura=fac,
            existencia_pos=ex_pos_a,
            cantidad=Decimal("4.000"),
            descripcion=self.prod_a.nombre,
            precio=Decimal("50.00"),
            precio_aplicado=Decimal("50.00"),
            base_imponible=Decimal("200.00"),
            importe=Decimal("200.00"),
            costo_unitario=Decimal("32.0000"),
            costo_total=Decimal("128.00"),
        )
        Pago.objects.create(factura=fac, forma="efectivo", monto=Decimal("200.00"), creado_por=self.bodega_user)

        # Caso 1: Solicitud -> Alerta en /api/gerencia/pendientes/ -> Decisión: cambio_mismo_producto como pérdida
        res_sol1 = c_ger.post(
            "/api/facturacion/devoluciones-clientes/",
            {
                "factura_id": fac.id,
                "motivo": "Pollo golpeado reportado al día siguiente",
                "lineas": [{"factura_linea_id": fl_a.id, "cantidad": "1.000"}],
            },
            format="json",
        )
        self.assertEqual(res_sol1.status_code, 201, res_sol1.content)
        dev1_id = res_sol1.data["devolucion"]["id"]
        self.assertTrue(res_sol1.data["devolucion"]["es_dia_diferente"])

        res_pend = c_ger.get("/api/gerencia/pendientes/")
        self.assertEqual(res_pend.status_code, 200)
        self.assertTrue(any(i["tipo"] == "devolucion_cliente" and i["id"] == dev1_id for i in res_pend.data["items"]))

        res_dec1 = c_ger.post(
            f"/api/facturacion/devoluciones-clientes/{dev1_id}/decidir/",
            {
                "accion": "resolver",
                "decision": "cambio_mismo_producto",
                "destino_producto": "perdida_merma",
                "comentario_gerencia": "Se entrega 1 lb nueva y se registra pérdida",
            },
            format="json",
        )
        self.assertEqual(res_dec1.status_code, 200, res_dec1.content)
        p1 = PartidaContable.objects.get(clave_unica=f"devolucion_cliente:{dev1_id}")
        self.assertEqual(p1.fecha, hoy)
        self.assertEqual(p1.total_debe, p1.total_haber)

        # Caso 2: cambio_otro_producto cubriendo lo pagado (1 lb de prod_a = L 50 -> 0.5 lb de prod_c L 100)
        res_sol2 = c_ger.post(
            "/api/facturacion/devoluciones-clientes/",
            {
                "factura_id": fac.id,
                "motivo": "Cliente prefiere pechuga por el monto pagado",
                "lineas": [{"factura_linea_id": fl_a.id, "cantidad": "1.000"}],
            },
            format="json",
        )
        self.assertEqual(res_sol2.status_code, 201)
        dev2_id = res_sol2.data["devolucion"]["id"]

        res_dec2 = c_ger.post(
            f"/api/facturacion/devoluciones-clientes/{dev2_id}/decidir/",
            {
                "accion": "resolver",
                "decision": "cambio_otro_producto",
                "destino_producto": "reingreso_inventario",
                "producto_reemplazo_id": self.prod_c.id,
            },
            format="json",
        )
        self.assertEqual(res_dec2.status_code, 200, res_dec2.content)
        self.assertEqual(res_dec2.data["devolucion"]["cantidad_reemplazo"], "0.500")
        nc2 = NotaCredito.objects.get(pk=res_dec2.data["devolucion"]["nota_credito_id"])
        self.assertEqual(nc2.fecha, hoy)
        p2 = PartidaContable.objects.get(clave_unica=f"devolucion_cliente:{dev2_id}")
        self.assertEqual(p2.fecha, hoy)
        self.assertEqual(p2.total_debe, p2.total_haber)

        # Caso 3: devolver_dinero en día diferente como pérdida -> NotaCredito hoy + egreso caja + partida balanceada
        res_sol3 = c_ger.post(
            "/api/facturacion/devoluciones-clientes/",
            {
                "factura_id": fac.id,
                "motivo": "Devolución de dinero por reclamo",
                "lineas": [{"factura_linea_id": fl_a.id, "cantidad": "1.000"}],
            },
            format="json",
        )
        self.assertEqual(res_sol3.status_code, 201)
        dev3_id = res_sol3.data["devolucion"]["id"]

        res_dec3 = c_ger.post(
            f"/api/facturacion/devoluciones-clientes/{dev3_id}/decidir/",
            {
                "accion": "resolver",
                "decision": "devolver_dinero",
                "destino_producto": "perdida_merma",
                "forma_reembolso": "efectivo",
            },
            format="json",
        )
        self.assertEqual(res_dec3.status_code, 200, res_dec3.content)
        nc3 = NotaCredito.objects.get(pk=res_dec3.data["devolucion"]["nota_credito_id"])
        self.assertEqual(nc3.fecha, hoy)
        p3 = PartidaContable.objects.get(clave_unica=f"devolucion_cliente:{dev3_id}")
        self.assertEqual(p3.fecha, hoy)
        self.assertEqual(p3.total_debe, p3.total_haber)

        # La factura de ayer mantiene su fecha original intacta
        fac.refresh_from_db()
        self.assertEqual(fac.fecha, ayer)
        self.assertEqual(fac.estado, EstadoFactura.VIGENTE)
