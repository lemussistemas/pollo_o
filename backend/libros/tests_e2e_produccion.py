import uuid
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import (
    Compra,
    EstadoCompra,
    EstadoSolicitudReabastecimiento,
    Existencia,
    KardexMovimiento,
    TipoKardex,
    TipoUbicacion,
    Ubicacion,
)
from clientes.models import Cliente, PuntoVenta
from distribucion.models import (
    Carga,
    EstadoCarga,
    EstadoSolicitudCarga,
    SolicitudCarga,
    TipoVehiculo,
    Vehiculo,
)
from distribucion.workflow import estado_unico_vehiculo
from facturacion.models import (
    EstadoFactura,
    Factura,
    Pago,
    RangoFiscal,
    TipoFiscal,
    TurnoCaja,
)
from libros.models import (
    EstadoPartida,
    PartidaContable,
    Proveedor,
)
from productos.models import Producto, TipoImpuesto

User = get_user_model()


class ProduccionE2EVerificationTests(TestCase):
    """Suite integral E2E de los 5 flujos de negocio críticos antes de producción.

    Corre en una base de datos temporal aislada (django.test.TestCase) sin
    alterar la base de datos real ni los correlativos SAR/internos.
    """

    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        self.gerencia = User.objects.get(username="gerencia")
        self.contador = User.objects.get(username="contador")
        self.bodega = User.objects.get(username="inventario")
        self.facturacion = User.objects.get(username="facturacion")
        self.vendedor = User.objects.get(username="vendedor")

        self.bp, _ = Ubicacion.objects.get_or_create(
            codigo="bodega-principal",
            defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL, "activa": True},
        )
        self.punto_sala = PuntoVenta.objects.get(code="sala_de_ventas")
        self.pos_sala, _ = Ubicacion.objects.get_or_create(
            codigo=f"pos-{self.punto_sala.code}",
            defaults={
                "nombre": f"POS · {self.punto_sala.name}",
                "tipo": TipoUbicacion.PUNTO_VENTA,
                "punto_venta": self.punto_sala,
                "activa": True,
            },
        )

        self.proveedor = Proveedor.objects.create(
            nombre="CADECA E2E S.A.",
            rtn="08019003259634",
            contacto="Carlos Méndez",
            telefono="2275-3000",
            condicion_pago="credito",
            dias_credito=30,
        )

        self.prod_isv15 = Producto.objects.create(
            codigo="E2E-015",
            nombre="Chorizo Parrillero E2E",
            unidad="unidad",
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("100.00"),
            activo=True,
        )
        self.prod_exento = Producto.objects.create(
            codigo="E2E-000",
            nombre="Pollo Entero E2E",
            unidad="libra",
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("45.00"),
            activo=True,
        )

        self.cliente_credito = Cliente.objects.create(
            codigo="CLI-E2E-01",
            nombre="Supermercado E2E",
            rtn="08011990123456",
            punto=self.punto_sala,
            vendedor=self.vendedor,
            telefono="9988-7766",
            zona="centro",
            ruta="olanchito",
            credito_habilitado=True,
            limite_credito=Decimal("20000.00"),
            dias_credito=30,
            activo=True,
        )

        self.vehiculo = Vehiculo.objects.create(
            codigo="cam-e2e-1",
            nombre="Camión E2E 1",
            tipo=TipoVehiculo.CAMION,
            ruta_predeterminada="olanchito",
            vendedor=self.vendedor,
            activo=True,
        )

    def _api(self, user):
        client = APIClient()
        res = client.post(
            "/api/auth/login/",
            {"username": user.username, "password": DEMO_PASSWORD},
            format="json",
        )
        if res.status_code == 200:
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        else:
            client.force_authenticate(user=user)
        return client

    def _assert_partida_balanceada(self, partida: PartidaContable):
        lineas = list(partida.lineas.all())
        self.assertGreaterEqual(len(lineas), 2, f"Partida {partida.numero} debe tener al menos 2 líneas")
        total_debe = sum((l.debe for l in lineas), Decimal("0.00"))
        total_haber = sum((l.haber for l in lineas), Decimal("0.00"))
        self.assertEqual(total_debe, total_haber, f"Partida {partida.numero} descuadrada: Debe={total_debe} != Haber={total_haber}")
        self.assertGreater(total_debe, Decimal("0.00"), f"Partida {partida.numero} sin monto")
        self.assertEqual(partida.total_debe, total_debe)
        self.assertEqual(partida.total_haber, total_haber)

    # =========================================================================
    # FLUJO 1: Compras y Bodega
    # =========================================================================
    def test_1_compras_y_bodega_cpp_kardex_y_partida_balanceada(self):
        ger = self._api(self.gerencia)
        bod = self._api(self.bodega)
        bod.post("/api/bodega/jornada/abrir/", {}, format="json")
        hoy = timezone.localdate().isoformat()

        # 1. Registrar compra a crédito con ISV 15% (100 u @ L 50.00 = 5,000 + 750 ISV = 5,750)
        res_c1 = ger.post(
            "/api/compras/",
            {
                "proveedor_id": self.proveedor.id,
                "numero_factura": "010-001-01-00001001",
                "fecha": hoy,
                "condicion_pago": "credito",
                "ubicacion_destino_id": self.bp.id,
                "lineas": [
                    {
                        "producto_id": self.prod_isv15.id,
                        "cantidad": "100",
                        "peso_libras_facturado": "100",
                        "costo_unitario": "50.00",
                        "lote": "L-E2E-1",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(res_c1.status_code, 201, res_c1.data)
        compra1_id = res_c1.data["compra"]["id"]
        linea1_id = res_c1.data["compra"]["lineas"][0]["id"]
        self.assertEqual(res_c1.data["compra"]["estado"], EstadoCompra.PENDIENTE_BODEGA)
        self.assertEqual(res_c1.data["compra"]["subtotal"], "5000.00")
        self.assertEqual(res_c1.data["compra"]["impuesto"], "750.00")
        self.assertEqual(res_c1.data["compra"]["total"], "5750.00")
        self.assertEqual(res_c1.data["compra"]["saldo_pendiente"], "5750.00")

        # Antes de confirmar en Bodega: NO debe haber stock, Kárdex ni partida contable
        self.assertFalse(Existencia.objects.filter(producto=self.prod_isv15, ubicacion=self.bp).exists())
        self.assertEqual(KardexMovimiento.objects.filter(producto=self.prod_isv15).count(), 0)
        self.assertEqual(PartidaContable.objects.filter(referencia="010-001-01-00001001").count(), 0)

        # Verificar que aparece en recepciones pendientes de Bodega
        res_pend = bod.get("/api/bodega/recepciones-pendientes/")
        self.assertEqual(res_pend.status_code, 200)
        ids_pend = [c["id"] for c in res_pend.data.get("pendientes", [])]
        self.assertIn(compra1_id, ids_pend)

        # 2. Confirmación física en Bodega (llegan las 100 unidades completas)
        res_conf1 = bod.post(
            f"/api/bodega/recepciones-pendientes/{compra1_id}/confirmar/",
            {
                "lineas": [
                    {
                        "linea_id": linea1_id,
                        "peso_libras_recibido": "100.000",
                        "lote_recibido": "L-E2E-1",
                    }
                ],
                "nota_recepcion": "Recepción completa en buen estado",
            },
            format="json",
        )
        self.assertEqual(res_conf1.status_code, 200, res_conf1.data)
        compra1 = Compra.objects.get(pk=compra1_id)
        self.assertEqual(compra1.estado, EstadoCompra.CONFIRMADA)

        # Stock incrementado y CPP = 50.0000
        ex = Existencia.objects.get(producto=self.prod_isv15, ubicacion=self.bp, lote="L-E2E-1")
        self.assertEqual(ex.cantidad, Decimal("100.000"))
        self.assertEqual(ex.costo_unitario, Decimal("50.0000"))
        self.prod_isv15.refresh_from_db()
        self.assertEqual(self.prod_isv15.costo_promedio, Decimal("50.0000"))

        # Kárdex valorizado registrado
        kdx1 = KardexMovimiento.objects.filter(producto=self.prod_isv15).order_by("id").last()
        self.assertIsNotNone(kdx1)
        self.assertEqual(kdx1.tipo_movimiento, TipoKardex.COMPRA)
        self.assertEqual(kdx1.entrada_cantidad, Decimal("100.000"))
        self.assertEqual(kdx1.saldo_cantidad, Decimal("100.000"))
        self.assertEqual(kdx1.saldo_costo_promedio, Decimal("50.0000"))

        # Partida contable balanceada (Debe == Haber = 5,750.00)
        partidas_c1 = PartidaContable.objects.filter(referencia="010-001-01-00001001", estado=EstadoPartida.CONTABILIZADA)
        self.assertEqual(partidas_c1.count(), 1)
        self._assert_partida_balanceada(partidas_c1.first())
        self.assertEqual(partidas_c1.first().total_debe, Decimal("5750.00"))

        # 3. Segunda compra a distinto costo (100 u @ L 70.00) -> Nuevo CPP = (5000 + 7000)/200 = L 60.0000
        res_c2 = ger.post(
            "/api/compras/",
            {
                "proveedor_id": self.proveedor.id,
                "numero_factura": "010-001-01-00001002",
                "fecha": hoy,
                "condicion_pago": "credito",
                "ubicacion_destino_id": self.bp.id,
                "lineas": [
                    {
                        "producto_id": self.prod_isv15.id,
                        "cantidad": "100",
                        "peso_libras_facturado": "100",
                        "costo_unitario": "70.00",
                        "lote": "L-E2E-2",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(res_c2.status_code, 201, res_c2.data)
        c2_id = res_c2.data["compra"]["id"]
        l2_id = res_c2.data["compra"]["lineas"][0]["id"]
        res_conf2 = bod.post(
            f"/api/bodega/recepciones-pendientes/{c2_id}/confirmar/",
            {"lineas": [{"linea_id": l2_id, "peso_libras_recibido": "100.000", "lote_recibido": "L-E2E-2"}]},
            format="json",
        )
        self.assertEqual(res_conf2.status_code, 200, res_conf2.data)
        self.prod_isv15.refresh_from_db()
        self.assertEqual(self.prod_isv15.costo_promedio, Decimal("60.0000"))

    # =========================================================================
    # FLUJO 2: Traslados y Reabastecimiento POS
    # =========================================================================
    def test_2_traslados_y_reabastecimiento_pos_sin_alterar_costo(self):
        fac = self._api(self.facturacion)
        ger = self._api(self.gerencia)

        # Stock inicial en Bodega Principal con costo_unitario = 32.5000
        costo_original = Decimal("32.5000")
        self.prod_exento.costo_promedio = costo_original
        self.prod_exento.costo_ultimo = costo_original
        self.prod_exento.save(update_fields=["costo_promedio", "costo_ultimo"])

        ex_bp = Existencia.objects.create(
            ubicacion=self.bp,
            producto=self.prod_exento,
            lote="L-TRAS-1",
            cantidad=Decimal("50.000"),
            costo_unitario=costo_original,
        )

        # 1. POS solicita reabastecimiento de 20 lb
        res_sol = fac.post(
            "/api/bodega/reabastecimientos/",
            {
                "punto_id": self.punto_sala.id,
                "nota": "Reposición sala de ventas",
                "lineas": [{"producto_id": self.prod_exento.id, "cantidad": "20"}],
            },
            format="json",
        )
        self.assertEqual(res_sol.status_code, 201, res_sol.data)
        sol_id = res_sol.data["solicitud"]["id"]
        self.assertEqual(res_sol.data["solicitud"]["estado"], EstadoSolicitudReabastecimiento.PENDIENTE)

        # Facturación NO puede auto-aprobar
        res_forb = fac.post(
            f"/api/bodega/reabastecimientos/{sol_id}/decidir/",
            {"decision": "aprobar"},
            format="json",
        )
        self.assertEqual(res_forb.status_code, 403)

        # 2. Gerencia aprueba el traslado (20 lb)
        res_aprob = ger.post(
            f"/api/bodega/reabastecimientos/{sol_id}/decidir/",
            {"decision": "aprobar", "comentario": "Aprobado para Sala de Ventas"},
            format="json",
        )
        self.assertEqual(res_aprob.status_code, 200, res_aprob.data)
        self.assertEqual(res_aprob.data["estado"], EstadoSolicitudReabastecimiento.APROBADA)

        # 3. Verificar stock movido y costo unitario INTACTO
        ex_bp.refresh_from_db()
        self.assertEqual(ex_bp.cantidad, Decimal("30.000"))
        self.assertEqual(ex_bp.costo_unitario, costo_original)

        ex_pos = Existencia.objects.get(ubicacion=self.pos_sala, producto=self.prod_exento)
        self.assertEqual(ex_pos.cantidad, Decimal("20.000"))
        self.assertEqual(ex_pos.costo_unitario, costo_original)

        self.prod_exento.refresh_from_db()
        self.assertEqual(self.prod_exento.costo_promedio, costo_original)

    # =========================================================================
    # FLUJO 3: Facturación, Billetes y Vouchers
    # =========================================================================
    def test_3_facturacion_billetes_vouchers_libro_diario_y_kardex(self):
        fac = self._api(self.facturacion)
        cont = self._api(self.contador)
        hoy = timezone.localdate().isoformat()

        # Stock en POS Sala de Ventas: 10 unidades @ costo 60.0000, precio 100.00 + 15% ISV = 115.00 c/u
        self.prod_isv15.costo_promedio = Decimal("60.0000")
        self.prod_isv15.save(update_fields=["costo_promedio"])
        ex_pos = Existencia.objects.create(
            ubicacion=self.pos_sala,
            producto=self.prod_isv15,
            lote="L-POS-1",
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("60.0000"),
        )

        # 1. Apertura de caja con desglose de billetes
        # 2x100 + 2x50 + 5x20 + 5x10 + 5x5 + 5x2 + 5x1 = 490.00
        res_open = fac.post(
            "/api/caja/turnos/",
            {
                "punto_id": self.punto_sala.id,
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
        self.assertEqual(res_open.status_code, 201, res_open.data)
        turno_id = res_open.data["turno"]["id"]
        self.assertEqual(res_open.data["turno"]["monto_inicial"], "490.00")

        # 2. Emitir factura contado con ISV 15%:
        # 2 unidades * L 100.00 = L 200.00 gravada + L 30.00 ISV 15% = Total L 230.00
        # Pago mixto:
        # - Efectivo neto L 130.00 (cliente entrega 1 billete de L 200, vuelto = L 70: 1x50 + 1x20)
        # - Voucher bancario Banco BAC por L 100.00
        res_fac = fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto_sala.id,
                "cliente_id": self.cliente_credito.id,
                "fecha": hoy,
                "lleva_cai": False,
                "lineas": [{"existencia_id": ex_pos.id, "cantidad": "2"}],
                "pagos": [
                    {"forma": "efectivo", "monto": "130.00"},
                    {
                        "forma": "voucher",
                        "monto": "100.00",
                        "banco": "Banco BAC",
                        "referencia": "VCH-BAC-9001",
                    },
                ],
                "desglose_entrada": {"200": 1},
                "desglose_salida": {"50": 1, "20": 1},
            },
            format="json",
        )
        self.assertEqual(res_fac.status_code, 201, res_fac.data)
        factura_id = res_fac.data["factura_id"]
        factura = Factura.objects.get(pk=factura_id)
        self.assertEqual(factura.gravada_15, Decimal("200.00"))
        self.assertEqual(factura.isv_15, Decimal("30.00"))
        self.assertEqual(factura.total_documento, Decimal("230.00"))
        self.assertEqual(factura.saldo(), Decimal("0.00"))

        # 3. Verificar conteo de billetes en caja
        turno = TurnoCaja.objects.get(pk=turno_id)
        self.assertEqual(turno.desglose_actual["200"], 1)   # 0 + 1
        self.assertEqual(turno.desglose_actual["50"], 1)    # 2 - 1
        self.assertEqual(turno.desglose_actual["20"], 4)    # 5 - 1

        # Verificar voucher en endpoint de vouchers-clientes
        res_vch = fac.get("/api/caja/vouchers-clientes/")
        self.assertEqual(res_vch.status_code, 200)
        refs = [v["referencia"] for v in res_vch.data["items"]]
        self.assertIn("VCH-BAC-9001", refs)

        # 4. Verificar Kárdex (salida de 2 unidades @ costo 60.00 = 120.00)
        ex_pos.refresh_from_db()
        self.assertEqual(ex_pos.cantidad, Decimal("8.000"))
        kdx_vta = KardexMovimiento.objects.filter(producto=self.prod_isv15, tipo_movimiento=TipoKardex.VENTA).last()
        self.assertIsNotNone(kdx_vta)
        self.assertEqual(kdx_vta.salida_cantidad, Decimal("2.000"))
        self.assertEqual(kdx_vta.salida_costo_total, Decimal("120.00"))

        # 5. Verificar en Libro Diario y PartidaContable balanceada
        res_diario = cont.get("/api/contabilidad/libro-diario/")
        self.assertEqual(res_diario.status_code, 200)
        partidas_fac = PartidaContable.objects.filter(referencia=factura.codigo, estado=EstadoPartida.CONTABILIZADA)
        self.assertEqual(partidas_fac.count(), 1)
        partida = partidas_fac.first()
        self._assert_partida_balanceada(partida)
        # Venta total (230.00) + Costo de venta (120.00) = 350.00
        self.assertEqual(partida.total_debe, Decimal("350.00"))

    # =========================================================================
    # FLUJO 4: Anulación / Compensación
    # =========================================================================
    def test_4_nota_compensacion_y_anulacion_revierten_inventario_y_cuadran(self):
        fac = self._api(self.facturacion)
        ger = self._api(self.gerencia)
        hoy = timezone.localdate().isoformat()

        # Preparar stock POS y emitir 2 facturas (una para nota/compensación, otra para anulación)
        self.prod_exento.costo_promedio = Decimal("30.0000")
        self.prod_exento.save(update_fields=["costo_promedio"])
        ex_pos = Existencia.objects.create(
            ubicacion=self.pos_sala,
            producto=self.prod_exento,
            lote="L-ANU-1",
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("30.0000"),
        )

        # Abrir caja
        fac.post("/api/caja/turnos/", {"punto_id": self.punto_sala.id, "monto_inicial": "100.00"}, format="json")

        # Factura A (crédito, 4 lb @ 45.00 = 180.00) -> probar Nota de Crédito + Compensación
        res_fa = fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto_sala.id,
                "cliente_id": self.cliente_credito.id,
                "fecha": hoy,
                "lleva_cai": False,
                "lineas": [{"existencia_id": ex_pos.id, "cantidad": "4"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(res_fa.status_code, 201, res_fa.data)
        fa = Factura.objects.get(pk=res_fa.data["factura_id"])
        fa_linea_id = fa.lineas.first().id
        ex_pos.refresh_from_db()
        self.assertEqual(ex_pos.cantidad, Decimal("16.000"))

        # 4a. Nota de crédito parcial (devuelve 1 lb -> stock sube a 17.000)
        res_nc = fac.post(
            f"/api/facturacion/facturas/{fa.id}/notas/",
            {
                "fecha": hoy,
                "motivo": "Devolución parcial 1 lb",
                "lineas": [{"factura_linea_id": fa_linea_id, "cantidad": "1"}],
            },
            format="json",
        )
        self.assertEqual(res_nc.status_code, 201, res_nc.data)
        ex_pos.refresh_from_db()
        self.assertEqual(ex_pos.cantidad, Decimal("17.000"))
        partidas_nc = PartidaContable.objects.filter(
            estado=EstadoPartida.CONTABILIZADA,
            concepto__icontains=fa.codigo,
        ).order_by("id")
        self.assertGreaterEqual(partidas_nc.count(), 2)
        for p in partidas_nc:
            self._assert_partida_balanceada(p)

        # 4b. Compensación de la factura A (revierte las 3 lb restantes -> stock sube a 20.000)
        res_comp = ger.post(
            f"/api/facturacion/facturas/{fa.id}/anular/",
            {"motivo": "Compensación por error de facturación", "accion": "compensar"},
            format="json",
        )
        self.assertEqual(res_comp.status_code, 200, res_comp.data)
        fa.refresh_from_db()
        self.assertEqual(fa.saldo(), Decimal("0.00"))
        self.assertEqual(fa.notas_total(), Decimal("180.00"))
        ex_pos.refresh_from_db()
        self.assertEqual(ex_pos.cantidad, Decimal("20.000"))
        for p in PartidaContable.objects.filter(estado=EstadoPartida.CONTABILIZADA, concepto__icontains=fa.codigo):
            self._assert_partida_balanceada(p)

        # 4c. Factura B (2 lb @ 45.00 = 90.00) -> Anulación directa (stock baja a 18, luego vuelve a 20)
        res_fb = fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto_sala.id,
                "cliente_id": self.cliente_credito.id,
                "fecha": hoy,
                "lleva_cai": False,
                "lineas": [{"existencia_id": ex_pos.id, "cantidad": "2"}],
                "pagos": [{"forma": "efectivo", "monto": "90.00"}],
            },
            format="json",
        )
        self.assertEqual(res_fb.status_code, 201, res_fb.data)
        fb = Factura.objects.get(pk=res_fb.data["factura_id"])
        ex_pos.refresh_from_db()
        self.assertEqual(ex_pos.cantidad, Decimal("18.000"))

        res_anu = ger.post(
            f"/api/facturacion/facturas/{fb.id}/anular/",
            {"motivo": "Anulación de prueba E2E", "accion": "anular"},
            format="json",
        )
        self.assertEqual(res_anu.status_code, 200, res_anu.data)
        fb.refresh_from_db()
        self.assertEqual(fb.estado, EstadoFactura.ANULADA)
        ex_pos.refresh_from_db()
        self.assertEqual(ex_pos.cantidad, Decimal("20.000"))
        for p in PartidaContable.objects.filter(estado=EstadoPartida.CONTABILIZADA, concepto__icontains=fb.codigo):
            self._assert_partida_balanceada(p)

    # =========================================================================
    # FLUJO 5: Flota y Rutas
    # =========================================================================
    def test_5_flota_rutas_carga_aprobacion_cierre_y_mantenimiento(self):
        ven = self._api(self.vendedor)
        ger = self._api(self.gerencia)
        bod = self._api(self.bodega)
        bod.post("/api/bodega/jornada/abrir/", {}, format="json")
        hoy = timezone.localdate().isoformat()

        Existencia.objects.create(
            ubicacion=self.bp,
            producto=self.prod_exento,
            lote="L-FLOTA-1",
            cantidad=Decimal("50.000"),
            costo_unitario=Decimal("30.0000"),
        )

        # 0. Vehículo inicialmente Disponible
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "disponible")

        # 1. Creación de solicitud de carga de camión (móvil/vendedor)
        res_sol = ven.post(
            "/api/mobile/v1/requests/",
            {
                "mobile_uuid": str(uuid.uuid4()),
                "ruta_solicitada": "olanchito",
                "modalidad_jornada": "ruta_comercial",
                "fecha_solicitada": hoy,
                "observaciones": "Carga E2E",
                "items": [{"producto_id": self.prod_exento.id, "cantidad": "20"}],
            },
            format="json",
        )
        self.assertEqual(res_sol.status_code, 201, res_sol.data)
        sol_id = res_sol.data["request"]["id"]
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "pendiente_aprobacion")

        # 2. Aprobación de Gerencia
        res_aprob = ger.post(
            f"/api/distribucion/solicitudes/{sol_id}/decidir/",
            {
                "decision": "aprobar",
                "ruta_aprobada": "olanchito",
                "lineas": [{"producto_id": self.prod_exento.id, "cantidad_aprobada": "20"}],
            },
            format="json",
        )
        self.assertEqual(res_aprob.status_code, 200, res_aprob.data)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "aprobada_pendiente_bodega")

        # 3. Salida a ruta (Bodega chequea salida física)
        sol = SolicitudCarga.objects.get(pk=sol_id)
        linea_sol = sol.lineas.first()
        res_sal = bod.post(
            f"/api/distribucion/solicitudes/{sol_id}/chequear-salida/",
            {
                "lineas": [{"linea_id": linea_sol.id, "cantidad_preparada": "20"}],
                "notas_bodega": "Salida verificada en Bodega",
            },
            format="json",
        )
        self.assertEqual(res_sal.status_code, 200, res_sal.data)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "en_ruta")
        carga_id = res_sal.data["carga_id"]

        # 4. Finalizar ruta -> regreso_pendiente_chequeo
        res_fin = ven.post(f"/api/distribucion/cargas/{carga_id}/finalizar-ruta/", {}, format="json")
        self.assertEqual(res_fin.status_code, 200, res_fin.data)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "regreso_pendiente_chequeo")

        # 5. Chequeo físico de regreso y liquidación en Bodega -> pendiente_autorizacion_cierre
        carga = Carga.objects.get(pk=carga_id)
        cl = carga.lineas.first()
        res_liq = bod.post(
            f"/api/distribucion/cargas/{carga_id}/liquidar/",
            {
                "lineas": [{"linea_id": cl.id, "regresado": "20.000"}],
                "efectivo_entregado": "0.00",
                "transferencias_reportadas": "0.00",
                "observaciones": "Regreso completo sin ventas",
            },
            format="json",
        )
        self.assertEqual(res_liq.status_code, 201, res_liq.data)
        liq_id = res_liq.data["liquidacion_id"]
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "pendiente_autorizacion_cierre")

        # 6. Gerencia aprueba cierre -> estado Disponible
        res_cierre = ger.post(
            f"/api/distribucion/liquidaciones/{liq_id}/decidir/",
            {"decision": "aprobar", "motivo": "Cierre E2E aprobado"},
            format="json",
        )
        self.assertEqual(res_cierre.status_code, 200, res_cierre.data)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "disponible")

        # 7. Prueba de estado En mantenimiento y restablecimiento
        res_mant = ger.post(
            f"/api/distribucion/vehiculos/{self.vehiculo.id}/mantenimiento/",
            {"en_mantenimiento": True, "motivo": "Cambio de aceite y frenos"},
            format="json",
        )
        self.assertEqual(res_mant.status_code, 200, res_mant.data)
        self.assertEqual(res_mant.data["estado"]["codigo"], "en_mantenimiento")
        self.vehiculo.refresh_from_db()
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "en_mantenimiento")

        res_unmant = ger.post(
            f"/api/distribucion/vehiculos/{self.vehiculo.id}/mantenimiento/",
            {"en_mantenimiento": False},
            format="json",
        )
        self.assertEqual(res_unmant.status_code, 200, res_unmant.data)
        self.vehiculo.refresh_from_db()
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "disponible")
