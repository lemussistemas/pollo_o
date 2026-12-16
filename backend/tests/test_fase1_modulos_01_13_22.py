from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog, Role, RoleCode
from bodega.models import (
    Compra,
    CompraLinea,
    CondicionCompra,
    EstadoCompra,
    EstadoJornadaBodega,
    Existencia,
    JornadaBodega,
    KardexMovimiento,
    Movimiento,
    PagoProveedor,
    SolicitudAjusteInventario,
    SolicitudReabastecimiento,
    SolicitudReabastecimientoLinea,
    TipoKardex,
    TipoMovimiento,
    TipoRetencionFiscal,
)
from bodega.services import ubicacion_default
from clientes.models import Cliente, PuntoVenta, SolicitudCredito
from config.models_protection import NO_DELETE_TRANSACTIONAL_MSG
from distribucion.models import (
    Carga,
    EstadoCarga,
    EstadoSolicitudCarga,
    LiquidacionRuta,
    SolicitudCarga,
    Vehiculo,
)
from facturacion.models import (
    CanalFactura,
    EstadoTurnoCaja,
    Factura,
    FacturaLinea,
    FormaPago,
    MovimientoCaja,
    NotaCredito,
    Pago,
    TurnoCaja,
)
from facturacion.services import FacturaError, anular
from libros.models import CondicionProveedor, CuentaContable, PartidaContable, PartidaLinea, Proveedor
from libros.motor_contable import seed_catalogo_y_reglas
from productos.models import Producto

User = get_user_model()


class Fase1Modulos011322Tests(TestCase):
    def setUp(self):
        call_command("seed_roles")
        seed_catalogo_y_reglas()

        self.role_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        self.role_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)

        self.gerente_1 = User.objects.create_user(
            username="gerente_1",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.gerente_2 = User.objects.create_user(
            username="gerente_2",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.superuser = User.objects.create_user(
            username="super_admin",
            password="pass1234",
            role=self.role_gerencia,
            is_superuser=True,
        )
        self.vendedor = User.objects.create_user(
            username="vendedor_1",
            password="pass1234",
            role=self.role_vendedor,
        )

        self.punto = PuntoVenta.objects.create(code="sala_principal", name="Sala Principal", activo=True)
        self.ubicacion = ubicacion_default()
        self.producto = Producto.objects.create(
            codigo="POLLO-TEST",
            nombre="Pollo Entero Test",
            unidad="libra",
            precio_base=Decimal("50.00"),
            costo_promedio=Decimal("30.00"),
            costo_ultimo=Decimal("30.00"),
            tipo_impuesto="isv_15",
            activo=True,
        )
        self.cliente = Cliente.objects.create(
            nombre="Cliente Test",
            punto=self.punto,
            telefono="9999-0001",
            activo=True,
            creado_por=self.vendedor,
        )
        self.proveedor = Proveedor.objects.create(
            nombre="Consultora & Avícola S.A.",
            rtn="08019999000011",
            condicion_pago=CondicionProveedor.CREDITO,
            dias_credito=30,
            activo=True,
        )
        self.vehiculo = Vehiculo.objects.create(
            codigo="CAM-01",
            nombre="Camión 01",
            vendedor=self.vendedor,
            activo=True,
        )

        self.client = APIClient()

    # =========================================================================
    # MÓDULO 01: Blindaje de borrado físico en modelos transaccionales
    # =========================================================================
    def test_modulo01_bloquea_borrado_fisico_instancia_y_queryset(self):
        hoy = timezone.localdate()

        factura = Factura.objects.create(
            codigo="INT-00001",
            punto=self.punto,
            cliente=self.cliente,
            canal=CanalFactura.PDV,
            fecha=hoy,
            total_documento=Decimal("100.00"),
            creado_por=self.gerente_1,
        )
        ex_pos = Existencia.objects.create(
            ubicacion=self.ubicacion,
            producto=self.producto,
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("30.0000"),
        )
        f_linea = FacturaLinea.objects.create(
            factura=factura,
            existencia_pos=ex_pos,
            descripcion="Pollo Entero Test",
            cantidad=Decimal("2.000"),
            precio=Decimal("50.00"),
            importe=Decimal("100.00"),
        )
        pago = Pago.objects.create(
            factura=factura,
            forma=FormaPago.EFECTIVO,
            monto=Decimal("100.00"),
            creado_por=self.gerente_1,
        )
        nota = NotaCredito.objects.create(
            factura=factura,
            fecha=hoy,
            motivo="Compensación prueba",
            total=Decimal("10.00"),
            creado_por=self.gerente_1,
        )
        compra = Compra.objects.create(
            proveedor=self.proveedor,
            numero_factura="FAC-PROV-001",
            fecha=hoy,
            condicion_pago=CondicionCompra.CREDITO,
            ubicacion_destino=self.ubicacion,
            subtotal=Decimal("1000.00"),
            impuesto=Decimal("150.00"),
            total=Decimal("1150.00"),
            creado_por=self.gerente_1,
        )
        c_linea = CompraLinea.objects.create(
            compra=compra,
            producto=self.producto,
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("100.0000"),
            total_linea=Decimal("1000.00"),
        )
        pago_prov = PagoProveedor.objects.create(
            compra=compra,
            fecha=hoy,
            forma_pago="transferencia",
            monto=Decimal("500.00"),
            creado_por=self.gerente_1,
        )
        mov = Movimiento.objects.create(
            ubicacion=self.ubicacion,
            tipo=TipoMovimiento.INGRESO,
            producto=self.producto,
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("30.0000"),
            costo_total=Decimal("300.00"),
            creado_por=self.gerente_1,
        )
        kardex = KardexMovimiento.objects.create(
            producto=self.producto,
            ubicacion=self.ubicacion,
            tipo_movimiento=TipoKardex.COMPRA,
            documento="CMP-00001",
            entrada_cantidad=Decimal("10.000"),
            entrada_costo_unitario=Decimal("30.0000"),
            entrada_costo_total=Decimal("300.00"),
            saldo_cantidad=Decimal("10.000"),
            saldo_costo_promedio=Decimal("30.0000"),
            saldo_valor_total=Decimal("300.00"),
            creado_por=self.gerente_1,
        )
        cta = CuentaContable.objects.filter(es_movimiento=True).first()
        partida = PartidaContable.objects.create(
            fecha=hoy,
            concepto="Partida prueba",
            total_debe=Decimal("100.00"),
            total_haber=Decimal("100.00"),
            creado_por=self.gerente_1,
        )
        p_linea = PartidaLinea.objects.create(
            partida=partida,
            cuenta=cta,
            descripcion="Línea prueba",
            debe=Decimal("100.00"),
            haber=Decimal("0.00"),
        )
        turno = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerente_1,
            monto_inicial=Decimal("500.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )
        mov_caja = MovimientoCaja.objects.create(
            turno=turno,
            tipo="ingreso",
            forma=FormaPago.EFECTIVO,
            monto=Decimal("50.00"),
            creado_por=self.gerente_1,
        )
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=hoy,
            estado=EstadoCarga.EN_RUTA,
            creado_por=self.gerente_1,
        )
        liq = LiquidacionRuta.objects.create(
            carga=carga,
            efectivo_esperado=Decimal("100.00"),
            efectivo_entregado=Decimal("100.00"),
            creado_por=self.gerente_1,
        )

        modelos_y_instancias = [
            (Factura, factura),
            (FacturaLinea, f_linea),
            (NotaCredito, nota),
            (Compra, compra),
            (CompraLinea, c_linea),
            (Pago, pago),
            (PagoProveedor, pago_prov),
            (KardexMovimiento, kardex),
            (Movimiento, mov),
            (PartidaContable, partida),
            (PartidaLinea, p_linea),
            (TurnoCaja, turno),
            (MovimientoCaja, mov_caja),
            (LiquidacionRuta, liq),
        ]

        for model_cls, instance in modelos_y_instancias:
            with self.assertRaises(ValidationError) as ctx_inst:
                instance.delete()
            self.assertIn(NO_DELETE_TRANSACTIONAL_MSG, str(ctx_inst.exception))

            with self.assertRaises(ValidationError) as ctx_qs:
                model_cls.objects.filter(pk=instance.pk).delete()
            self.assertIn(NO_DELETE_TRANSACTIONAL_MSG, str(ctx_qs.exception))

        # También el servicio anular(..., modo="eliminar") debe estar bloqueado
        with self.assertRaises(FacturaError):
            anular(factura, self.gerente_1, "Intento eliminar", modo="eliminar")

    # =========================================================================
    # MÓDULO 22: Segregación estricta — Anti auto-aprobación (HTTP 403)
    # =========================================================================
    def test_modulo22_anti_auto_aprobacion_endpoints_y_emergencia(self):
        ex = Existencia.objects.create(
            ubicacion=self.ubicacion,
            producto=self.producto,
            cantidad=Decimal("50.000"),
            costo_unitario=Decimal("30.0000"),
        )
        sol_ajuste = SolicitudAjusteInventario.objects.create(
            existencia=ex,
            cantidad_actual=Decimal("50.000"),
            cantidad_propuesta=Decimal("45.000"),
            motivo="Diferencia física en conteo",
            solicitado_por=self.gerente_1,
        )
        sol_credito = SolicitudCredito.objects.create(
            cliente=self.cliente,
            monto_solicitado=Decimal("5000.00"),
            motivo="Ampliación de línea",
            solicitado_por=self.gerente_1,
        )
        sol_reb = SolicitudReabastecimiento.objects.create(
            punto=self.punto,
            nota="Reposición sala",
            solicitado_por=self.gerente_1,
        )
        SolicitudReabastecimientoLinea.objects.create(
            solicitud=sol_reb,
            producto=self.producto,
            cantidad_solicitada=Decimal("5.000"),
        )
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
            creado_por=self.gerente_1,
        )
        liq = LiquidacionRuta.objects.create(
            carga=carga,
            efectivo_esperado=Decimal("200.00"),
            efectivo_entregado=Decimal("180.00"),
            diferencia_monetaria=Decimal("-20.00"),
            creado_por=self.gerente_1,
        )
        sol_carga = SolicitudCarga.objects.create(
            vendedor=self.gerente_1,
            vehiculo=self.vehiculo,
            fecha_solicitada=timezone.localdate(),
            estado=EstadoSolicitudCarga.PENDIENTE_APROBACION,
        )
        turno = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerente_1,
            monto_inicial=Decimal("500.00"),
            estado=EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE,
        )

        # Auto-aprobación con gerente_1 debe devolver 403 en todos los flujos
        self.client.force_authenticate(user=self.gerente_1)
        for url, payload in [
            (f"/api/bodega/ajustes-solicitud/{sol_ajuste.id}/decidir/", {"decision": "aprobar"}),
            (f"/api/clientes/creditos/solicitudes/{sol_credito.id}/resolver/", {"decision": "aprobada", "monto_aprobado": "5000.00"}),
            (f"/api/clientes/solicitudes-credito/{sol_credito.id}/decidir/", {"decision": "aprobar", "monto_aprobado": "5000.00"}),
            (f"/api/bodega/reabastecimientos/{sol_reb.id}/decidir/", {"decision": "aprobar"}),
            (f"/api/distribucion/liquidaciones/{liq.id}/decidir/", {"decision": "aprobar"}),
            (f"/api/distribucion/solicitudes/{sol_carga.id}/decidir/", {"decision": "aprobar"}),
            (f"/api/distribucion/cargas/{carga.id}/decidir-salida/", {"decision": "aprobar"}),
            (f"/api/caja/turnos/{turno.id}/conciliar/", {"efectivo_contado": "480.00", "notas_cierre": "Faltante"}),
        ]:
            resp = self.client.post(url, payload, format="json")
            self.assertEqual(resp.status_code, 403, f"Se esperaba 403 en {url}, llegó {resp.status_code}: {resp.data}")
            self.assertIn("Segregación", str(resp.data))

        # GerenciaPendientesView marca es_propia=True para gerente_1
        resp_pend = self.client.get("/api/gerencia/pendientes/")
        self.assertEqual(resp_pend.status_code, 200)
        self.assertTrue(any(item.get("es_propia") is True for item in resp_pend.data["items"]))

        # Aprobación por otro usuario autorizado (gerente_2) debe funcionar (200)
        self.client.force_authenticate(user=self.gerente_2)
        resp_ok_aj = self.client.post(
            f"/api/bodega/ajustes-solicitud/{sol_ajuste.id}/decidir/",
            {"decision": "aprobar", "comentario": "Verificado en bodega"},
            format="json",
        )
        self.assertEqual(resp_ok_aj.status_code, 200, resp_ok_aj.data)

        resp_ok_cr = self.client.post(
            f"/api/clientes/solicitudes-credito/{sol_credito.id}/decidir/",
            {"decision": "aprobar", "monto_aprobado": "5000.00", "comentario_gerencia": "Aprobado"},
            format="json",
        )
        self.assertEqual(resp_ok_cr.status_code, 200, resp_ok_cr.data)

        resp_ok_caja = self.client.post(
            f"/api/caja/turnos/{turno.id}/conciliar/",
            {"efectivo_contado": "480.00", "notas_cierre": "Faltante validado por segundo gerente"},
            format="json",
        )
        self.assertEqual(resp_ok_caja.status_code, 200, resp_ok_caja.data)

        # Superusuario sin modo_emergencia tampoco puede auto-aprobar (403)
        sol_super = SolicitudAjusteInventario.objects.create(
            existencia=ex,
            cantidad_actual=Decimal("45.000"),
            cantidad_propuesta=Decimal("44.000"),
            motivo="Prueba superusuario",
            solicitado_por=self.superuser,
        )
        self.client.force_authenticate(user=self.superuser)
        resp_sup_block = self.client.post(
            f"/api/bodega/ajustes-solicitud/{sol_super.id}/decidir/",
            {"decision": "aprobar"},
            format="json",
        )
        self.assertEqual(resp_sup_block.status_code, 403)

        # Superusuario con modo_emergencia=True y motivo >= 10 chars sí puede y deja auditoría
        resp_sup_emg = self.client.post(
            f"/api/bodega/ajustes-solicitud/{sol_super.id}/decidir/",
            {
                "decision": "aprobar",
                "modo_emergencia": True,
                "comentario": "Emergencia operativa documentada por único gerente en sitio",
            },
            format="json",
        )
        self.assertEqual(resp_sup_emg.status_code, 200, resp_sup_emg.data)
        self.assertTrue(
            AuditLog.objects.filter(accion="SEGREGACION_EMERGENCIA_SUPERUSER", usuario=self.superuser).exists()
        )

    # =========================================================================
    # MÓDULO 13: Retenciones Fiscales en Compras/Servicios (Honduras SAR)
    # =========================================================================
    def test_modulo13_retenciones_fiscales_compra_contabilidad_cxp_y_libro_sar(self):
        self.client.force_authenticate(user=self.gerente_1)
        JornadaBodega.objects.get_or_create(
            fecha=timezone.localdate(),
            defaults={"estado": EstadoJornadaBodega.ABIERTA, "abierta_por": self.gerente_1},
        )
        hoy = timezone.localdate().isoformat()

        # 1. Crear compra al crédito con ISR 12.5% (10 x 100 = 1000 subtotal + 150 ISV = 1150 total; ret = 125.00)
        resp_create = self.client.post(
            "/api/compras/",
            {
                "proveedor_id": self.proveedor.id,
                "numero_factura": "FAC-SERV-001",
                "fecha": hoy,
                "condicion_pago": "credito",
                "ubicacion_destino_id": self.ubicacion.id,
                "tipo_retencion": TipoRetencionFiscal.ISR_12_5,
                "numero_comprobante_retencion": "RET-001-0001",
                "lineas": [
                    {
                        "producto_id": self.producto.id,
                        "cantidad": "10.000",
                        "costo_unitario": "100.0000",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(resp_create.status_code, 201, resp_create.data)
        compra_data = resp_create.data["compra"]
        self.assertEqual(compra_data["tipo_retencion"], TipoRetencionFiscal.ISR_12_5)
        self.assertEqual(compra_data["porcentaje_retencion"], "12.50")
        self.assertEqual(compra_data["monto_retencion"], "125.00")
        self.assertEqual(compra_data["neto_a_pagar"], "1025.00")
        self.assertEqual(compra_data["saldo_pendiente"], "1025.00")

        # 2. Confirmar recepción en Bodega -> genera asiento balanceado con 2102.02 (Retenciones ISR por Pagar)
        compra = Compra.objects.get(pk=compra_data["id"])
        linea = compra.lineas.first()
        resp_rec = self.client.post(
            f"/api/bodega/recepciones-pendientes/{compra.id}/confirmar/",
            {
                "cestas_recibidas": 0,
                "lineas": [{"id": linea.id, "cantidad_recibida": "10.000"}],
            },
            format="json",
        )
        self.assertEqual(resp_rec.status_code, 200, resp_rec.data)

        partida = PartidaContable.objects.get(clave_unica=f"compra:{compra.id}")
        self.assertEqual(partida.total_debe, Decimal("1150.00"))
        self.assertEqual(partida.total_haber, Decimal("1150.00"))
        self.assertEqual(
            partida.lineas.get(cuenta__codigo="2102.02").haber,
            Decimal("125.00"),
        )
        self.assertEqual(
            partida.lineas.get(cuenta__codigo="2101.01").haber,
            Decimal("1025.00"),
        )

        # 3. Segunda compra sin retención en factura, aplicando ISV retenido al momento de pagar CxP
        resp_c2 = self.client.post(
            "/api/compras/",
            {
                "proveedor_id": self.proveedor.id,
                "numero_factura": "FAC-SERV-002",
                "fecha": hoy,
                "condicion_pago": "credito",
                "ubicacion_destino_id": self.ubicacion.id,
                "lineas": [
                    {
                        "producto_id": self.producto.id,
                        "cantidad": "10.000",
                        "costo_unitario": "100.0000",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(resp_c2.status_code, 201, resp_c2.data)
        c2_id = resp_c2.data["compra"]["id"]
        c2 = Compra.objects.get(pk=c2_id)
        l2 = c2.lineas.first()
        self.client.post(
            f"/api/bodega/recepciones-pendientes/{c2.id}/confirmar/",
            {"cestas_recibidas": 0, "lineas": [{"id": l2.id, "cantidad_recibida": "10.000"}]},
            format="json",
        )

        # Abono CxP con retención ISV 100% (L 150.00) + pago efectivo L 1000.00 = L 1150.00
        resp_abono = self.client.post(
            f"/api/cxp/{c2.id}/abonos/",
            {
                "monto": "1000.00",
                "forma_pago": "efectivo",
                "tipo_retencion": TipoRetencionFiscal.ISV_RETENIDO,
                "porcentaje_retencion": "100.00",
                "numero_comprobante_retencion": "RET-ISV-0002",
            },
            format="json",
        )
        self.assertEqual(resp_abono.status_code, 201, resp_abono.data)
        self.assertEqual(resp_abono.data["compra"]["saldo_pendiente"], "0.00")

        pago_c2 = PagoProveedor.objects.get(compra=c2)
        partida_pago = PartidaContable.objects.get(clave_unica=f"pago_proveedor:{pago_c2.id}")
        self.assertEqual(partida_pago.total_debe, Decimal("1150.00"))
        self.assertEqual(partida_pago.total_haber, Decimal("1150.00"))
        self.assertEqual(partida_pago.lineas.get(cuenta__codigo="2101.01").debe, Decimal("1150.00"))
        self.assertEqual(partida_pago.lineas.get(cuenta__codigo="2102.03").haber, Decimal("150.00"))
        self.assertEqual(partida_pago.lineas.get(cuenta__codigo="1101.01").haber, Decimal("1000.00"))

        # 4. Libro de Compras SAR refleja retenciones y neto a pagar
        resp_sar = self.client.get(f"/api/contabilidad/libro-compras-sar/?desde={hoy}&hasta={hoy}")
        self.assertEqual(resp_sar.status_code, 200, resp_sar.data)
        self.assertEqual(resp_sar.data["totales"]["monto_retencion"], "275.00")
        self.assertEqual(resp_sar.data["totales"]["neto_pagar"], "2025.00")
        self.assertEqual(resp_sar.data["totales"]["total"], "2300.00")
