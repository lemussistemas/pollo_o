from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import seed
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega, Movimiento, TipoMovimiento
from bodega.services import aplicar_movimiento, asegurar_tres_bodegas, ubicacion_default
from clientes.models import Cliente, PuntoVenta
from facturacion.models import BancoHonduras, CuentaBancaria, Factura, FormaPago, Pago, TurnoCaja
from libros.models import CuentaContable, NaturalezaCuenta, PartidaContable, TipoCuenta
from libros.motor_contable import seed_catalogo_y_reglas
from productos.models import Categoria, Producto

User = get_user_model()


class EstadoCuentaCuentasBancariasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        asegurar_tres_bodegas()
        seed_catalogo_y_reglas()
        cls.gerencia = User.objects.get(username="gerencia")
        cls.facturacion = User.objects.get(username="facturacion")
        cls.vendedor = User.objects.get(username="vendedor")

        cls.punto = PuntoVenta.objects.filter(activo=True).exclude(code="ruta_foranea").first() or PuntoVenta.objects.first()
        cls.ub_punto = ubicacion_default()

        # Asegurar existencia en el punto de venta para facturación POS directa
        cls.cat = Categoria.objects.create(nombre="CXC_BANCOS", activa=True)
        cls.producto = Producto.objects.create(
            codigo="CXB-001",
            nombre="Pollo Entero CxC",
            categoria=cls.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            costo_ultimo=Decimal("35.0000"),
            costo_promedio=Decimal("35.0000"),
            precio_base=Decimal("50.00"),
            precio_minimo=Decimal("40.00"),
            activo=True,
        )

        from bodega.kardex import ubicacion_de_punto

        cls.ub_pos = ubicacion_de_punto(cls.punto)
        mov = Movimiento.objects.create(
            ubicacion=cls.ub_pos,
            tipo=TipoMovimiento.INGRESO,
            producto=cls.producto,
            cantidad=Decimal("500.000"),
            costo_unitario=Decimal("35.0000"),
            lote="L-CXB-1",
            fecha_vencimiento=timezone.localdate() + timedelta(days=30),
            nota="Stock inicial CxC bancos",
            creado_por=cls.gerencia,
        )
        aplicar_movimiento(mov)
        cls.existencia_pos = Existencia.objects.get(producto=cls.producto, ubicacion=cls.ub_pos, lote="L-CXB-1")

        cls.cliente = Cliente.objects.create(
            nombre="Supermercado El Ahorro",
            telefono="99887766",
            punto=cls.punto,
            credito_habilitado=True,
            limite_credito=Decimal("50000.00"),
            dias_credito=15,
            activo=True,
        )

        cls.cuenta_bac_contable = CuentaContable.objects.create(
            codigo="1102.99",
            nombre="BAC Cuenta Empresarial Test",
            tipo=TipoCuenta.ACTIVO,
            naturaleza=NaturalezaCuenta.DEUDORA,
            es_movimiento=True,
            nivel=4,
            activo=True,
        )

    def setUp(self):
        cache.clear()
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)

    def _api(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_crud_cuentas_bancarias_permisos_y_listado(self):
        cli_ger = self._api(self.gerencia)
        cli_fac = self._api(self.facturacion)

        # Facturación no puede crear cuenta bancaria
        res_denied = cli_fac.post(
            "/api/cuentas-bancarias/",
            {
                "nombre": "BAC Principal",
                "banco": BancoHonduras.BAC,
                "numero_cuenta": "7410001234",
            },
            format="json",
        )
        self.assertEqual(res_denied.status_code, 403)

        # Gerencia crea cuenta activa e inactiva
        res_create = cli_ger.post(
            "/api/cuentas-bancarias/",
            {
                "nombre": "BAC Lempiras Principal",
                "banco": BancoHonduras.BAC,
                "numero_cuenta": "7410001234",
                "moneda": "HNL",
                "cuenta_contable_id": self.cuenta_bac_contable.id,
            },
            format="json",
        )
        self.assertEqual(res_create.status_code, 201, res_create.data)
        cb_id = res_create.data["id"]
        self.assertEqual(res_create.data["cuenta_contable_codigo"], "1102.99")

        res_inactiva = cli_ger.post(
            "/api/cuentas-bancarias/",
            {
                "nombre": "Occidente Vieja",
                "banco": BancoHonduras.OCCIDENTE,
                "numero_cuenta": "21-000-99",
                "activa": False,
            },
            format="json",
        )
        self.assertEqual(res_inactiva.status_code, 201)

        # GET lista solo activas para usuarios autenticados
        res_list = cli_fac.get("/api/cuentas-bancarias/")
        self.assertEqual(res_list.status_code, 200)
        nombres = [c["nombre"] for c in res_list.data["cuentas"]]
        self.assertEqual(nombres, ["BAC Lempiras Principal"])

        # PATCH actualiza nombre
        res_patch = cli_ger.patch(
            f"/api/cuentas-bancarias/{cb_id}/",
            {"nombre": "BAC Lempiras Operaciones"},
            format="json",
        )
        self.assertEqual(res_patch.status_code, 200)
        self.assertEqual(res_patch.data["nombre"], "BAC Lempiras Operaciones")

    def test_pagos_transferencia_cuenta_cheque_contabilidad_y_cierres(self):
        cli_ger = self._api(self.gerencia)
        cli_fac = self._api(self.facturacion)

        cuenta_bac = CuentaBancaria.objects.create(
            nombre="BAC Lempiras Principal",
            banco=BancoHonduras.BAC,
            numero_cuenta="7410001234",
            moneda="HNL",
            cuenta_contable=self.cuenta_bac_contable,
            activa=True,
        )
        cuenta_occ = CuentaBancaria.objects.create(
            nombre="Occidente Operaciones",
            banco=BancoHonduras.OCCIDENTE,
            numero_cuenta="11-202-3030",
            moneda="HNL",
            activa=True,
        )

        # Abrir turno de caja hoy
        res_caja = cli_fac.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "500.00"},
            format="json",
        )
        self.assertEqual(res_caja.status_code, 201, res_caja.data)
        turno_id = res_caja.data["turno"]["id"]

        hoy = timezone.localdate()

        # Factura 1: 10 lb x L 50 = L 500.00 -> L 200 efectivo + L 300 transferencia a cuenta_bac
        res_fac1 = cli_fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy.isoformat(),
                "lineas": [{"existencia_id": self.existencia_pos.id, "cantidad": "10.000"}],
                "pagos": [
                    {"forma": FormaPago.EFECTIVO, "monto": "200.00"},
                    {
                        "forma": FormaPago.TRANSFERENCIA,
                        "monto": "300.00",
                        "cuenta_bancaria_id": cuenta_bac.id,
                        "referencia": "TRF-9001",
                    },
                ],
            },
            format="json",
        )
        self.assertEqual(res_fac1.status_code, 201, res_fac1.data)

        fac1 = Factura.objects.order_by("-id").first()
        pago_trf = fac1.pagos.get(forma=FormaPago.TRANSFERENCIA)
        self.assertEqual(pago_trf.cuenta_bancaria_id, cuenta_bac.id)
        self.assertEqual(pago_trf.banco, BancoHonduras.BAC)
        self.assertTrue(pago_trf.numero_recibo.startswith("REC-"))

        # Verificar que el motor contable usó la cuenta contable asociada a cuenta_bac (1102.99)
        partida_fac1 = PartidaContable.objects.get(origen_evento="venta_emitida", object_id=fac1.id)
        self.assertTrue(
            partida_fac1.lineas.filter(cuenta=self.cuenta_bac_contable, debe=Decimal("300.00")).exists()
        )

        # Factura 2 al crédito: 8 lb x L 50 = L 400.00
        res_fac2 = cli_fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy.isoformat(),
                "lineas": [{"existencia_id": self.existencia_pos.id, "cantidad": "8.000"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(res_fac2.status_code, 201, res_fac2.data)
        fac2 = Factura.objects.order_by("-id").first()

        # Abono a Factura 2 con CHEQUE depositado a cuenta_occ
        res_abono = cli_fac.post(
            f"/api/facturacion/facturas/{fac2.id}/abonos/",
            {
                "forma": FormaPago.CHEQUE,
                "monto": "250.00",
                "cuenta_bancaria_id": cuenta_occ.id,
                "numero_cheque": "CHQ-4455",
                "banco_emisor_cheque": "Banco Ficohsa",
                "referencia": "DEP-CHQ-4455",
            },
            format="json",
        )
        self.assertEqual(res_abono.status_code, 201, res_abono.data)

        pago_chq = Pago.objects.get(factura=fac2, forma=FormaPago.CHEQUE)
        self.assertEqual(pago_chq.numero_cheque, "CHQ-4455")
        self.assertEqual(pago_chq.banco_emisor_cheque, "Banco Ficohsa")
        self.assertEqual(pago_chq.cuenta_bancaria_id, cuenta_occ.id)
        self.assertEqual(pago_chq.banco, BancoHonduras.OCCIDENTE)
        self.assertTrue(pago_chq.numero_recibo.startswith("REC-"))

        # Verificar partida contable del abono CxC con cheque (fallback a regla Banco de Occidente 1102.02)
        partida_abono = PartidaContable.objects.get(origen_evento="cobro_cxc", object_id=pago_chq.id)
        self.assertTrue(
            partida_abono.lineas.filter(cuenta__codigo="1102.02", debe=Decimal("250.00")).exists()
        )

        # Verificar serializer de pagos en respuesta de factura
        fac2_ser = next(f for f in res_abono.data["facturas"] if f["id"] == fac2.id)
        self.assertEqual(len(fac2_ser["pagos"]), 1)
        self.assertEqual(fac2_ser["pagos"][0]["numero_cheque"], "CHQ-4455")
        self.assertEqual(fac2_ser["pagos"][0]["banco_emisor_cheque"], "Banco Ficohsa")
        self.assertEqual(fac2_ser["pagos"][0]["cuenta_bancaria_id"], cuenta_occ.id)
        self.assertEqual(fac2_ser["pagos"][0]["numero_recibo"], pago_chq.numero_recibo)

        # Verificar desglose en cierre de caja
        res_cerrar = cli_fac.post(
            f"/api/caja/turnos/{turno_id}/cerrar/",
            {"efectivo_contado": "700.00", "notas_cierre": "Cuadre perfecto"},
            format="json",
        )
        self.assertEqual(res_cerrar.status_code, 200, res_cerrar.data)
        turno_data = res_cerrar.data["turno"]
        self.assertEqual(turno_data["desglose_medios"]["efectivo"], "200.00")
        self.assertEqual(turno_data["desglose_medios"]["transferencia"], "300.00")
        self.assertEqual(turno_data["desglose_medios"]["cheque"], "250.00")
        self.assertEqual(turno_data["desglose_medios"]["deposito"], "0.00")
        self.assertEqual(turno_data["desglose_medios"]["voucher"], "0.00")

        cuentas_caja = {c["cuenta_bancaria_id"]: c for c in turno_data["ingresos_por_cuenta"]}
        self.assertEqual(cuentas_caja[cuenta_bac.id]["total"], "300.00")
        self.assertEqual(cuentas_caja[cuenta_bac.id]["cantidad_pagos"], 1)
        self.assertEqual(cuentas_caja[cuenta_occ.id]["total"], "250.00")
        self.assertEqual(cuentas_caja[cuenta_occ.id]["cantidad_pagos"], 1)

        # Verificar desglose en /api/contabilidad/cierre-dia/
        res_cierre_dia = cli_ger.get(f"/api/contabilidad/cierre-dia/?fecha={hoy.isoformat()}")
        self.assertEqual(res_cierre_dia.status_code, 200, res_cierre_dia.data)
        finanzas = res_cierre_dia.data["finanzas_cajas"]
        self.assertEqual(finanzas["ingresos_por_medio"]["efectivo"], "200.00")
        self.assertEqual(finanzas["ingresos_por_medio"]["transferencia"], "300.00")
        self.assertEqual(finanzas["ingresos_por_medio"]["cheque"], "250.00")
        cuentas_dia = {c["cuenta_bancaria_id"]: c for c in finanzas["ingresos_por_cuenta_bancaria"]}
        self.assertEqual(cuentas_dia[cuenta_bac.id]["total"], "300.00")
        self.assertEqual(cuentas_dia[cuenta_occ.id]["total"], "250.00")

    def test_estado_cuenta_cliente_kardex_y_filtros(self):
        cli_ger = self._api(self.gerencia)
        cli_fac = self._api(self.facturacion)

        cuenta_bac = CuentaBancaria.objects.create(
            nombre="BAC Principal",
            banco=BancoHonduras.BAC,
            numero_cuenta="7410001234",
            activa=True,
        )
        TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.facturacion,
            monto_inicial=Decimal("100.00"),
        )

        hoy = timezone.localdate()
        hace_20_dias = hoy - timedelta(days=20)
        hace_5_dias = hoy - timedelta(days=5)

        # 1) Factura pagada completamente hace 20 días: L 500.00
        res_f1 = cli_fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hace_20_dias.isoformat(),
                "lineas": [{"existencia_id": self.existencia_pos.id, "cantidad": "10.000"}],
                "pagos": [
                    {
                        "forma": FormaPago.TRANSFERENCIA,
                        "monto": "500.00",
                        "cuenta_bancaria_id": cuenta_bac.id,
                        "referencia": "TRF-01",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(res_f1.status_code, 201, res_f1.data)
        fac1 = Factura.objects.order_by("-id").first()
        # Ajustar fecha de pago de fac1 a hace 20 días para probar rango desde/hasta
        Pago.objects.filter(factura=fac1).update(creado_en=timezone.now() - timedelta(days=20))

        # 2) Factura vencida hace 20 días (vencimiento hace 5 días): L 300.00, abono parcial L 100.00 en cheque hoy
        res_f2 = cli_fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hace_20_dias.isoformat(),
                "fecha_vencimiento": hace_5_dias.isoformat(),
                "lineas": [{"existencia_id": self.existencia_pos.id, "cantidad": "6.000"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(res_f2.status_code, 201, res_f2.data)
        fac2 = Factura.objects.order_by("-id").first()

        res_ab2 = cli_fac.post(
            f"/api/facturacion/facturas/{fac2.id}/abonos/",
            {
                "forma": FormaPago.CHEQUE,
                "monto": "100.00",
                "numero_cheque": "CHQ-889",
                "banco_emisor_cheque": "Banco Atlántida",
                "cuenta_bancaria_id": cuenta_bac.id,
            },
            format="json",
        )
        self.assertEqual(res_ab2.status_code, 201, res_ab2.data)

        # 3) Factura pendiente vigente (no vencida) hoy: L 200.00
        res_f3 = cli_fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy.isoformat(),
                "fecha_vencimiento": (hoy + timedelta(days=10)).isoformat(),
                "lineas": [{"existencia_id": self.existencia_pos.id, "cantidad": "4.000"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(res_f3.status_code, 201, res_f3.data)

        # A) Historial completo: 3 FAC + 2 pagos = 5 movimientos, saldo final = 400.00, vencido = 200.00
        res_all = cli_ger.get(f"/api/clientes/{self.cliente.id}/estado-cuenta/")
        self.assertEqual(res_all.status_code, 200, res_all.data)
        self.assertEqual(res_all.data["saldo_anterior"], "0.00")
        self.assertEqual(res_all.data["saldo_actual"], "400.00")
        self.assertEqual(res_all.data["monto_vencido"], "200.00")
        self.assertEqual(res_all.data["total_facturas"], 3)
        self.assertEqual(res_all.data["total_recibos"], 2)
        self.assertEqual(res_all.data["total_cargos"], "1000.00")
        self.assertEqual(res_all.data["total_abonos"], "600.00")
        movs = res_all.data["movimientos"]
        self.assertEqual(len(movs), 5)
        self.assertEqual([m["tipo"] for m in movs], ["FAC", "TRANSF", "FAC", "CHQ", "FAC"])
        # Verificar saldo acumulado paso a paso: +500 -> 0 -> +300 -> 200 (chq) -> 400 (fac3)
        self.assertEqual(
            [m["saldo_acumulado"] for m in movs],
            ["500.00", "0.00", "300.00", "200.00", "400.00"],
        )
        self.assertEqual(movs[3]["numero_cheque"], "CHQ-889")
        self.assertEqual(movs[3]["cuenta_bancaria_nombre"], "BAC Principal")

        # B) Filtro solo_pendientes=true: excluye fac1 y su transferencia; quedan fac2, chq, fac3
        res_pend = cli_ger.get(f"/api/clientes/{self.cliente.id}/estado-cuenta/?solo_pendientes=true")
        self.assertEqual(res_pend.status_code, 200)
        self.assertEqual(res_pend.data["total_facturas"], 2)
        self.assertEqual(res_pend.data["total_recibos"], 1)
        self.assertEqual(res_pend.data["saldo_actual"], "400.00")

        # C) Filtro vencidas=true: solo fac2 (L 300) y su abono en cheque (L 100) => saldo 200.00
        res_venc = cli_ger.get(f"/api/clientes/{self.cliente.id}/estado-cuenta/?vencidas=true")
        self.assertEqual(res_venc.status_code, 200)
        self.assertEqual(res_venc.data["total_facturas"], 1)
        self.assertEqual(res_venc.data["total_recibos"], 1)
        self.assertEqual(res_venc.data["saldo_actual"], "200.00")

        # D) Filtro desde=hoy&hasta=hoy:
        # Previos a hoy: fac1 (+500), pago1 (-500), fac2 (+300) => saldo_anterior = 300.00
        # En hoy: abono_cheque (-100 => 200.00), fac3 (+200 => 400.00)
        res_rango = cli_ger.get(
            f"/api/clientes/{self.cliente.id}/estado-cuenta/?desde={hoy.isoformat()}&hasta={hoy.isoformat()}"
        )
        self.assertEqual(res_rango.status_code, 200)
        self.assertEqual(res_rango.data["saldo_anterior"], "300.00")
        self.assertEqual(res_rango.data["saldo_actual"], "400.00")
        self.assertEqual(len(res_rango.data["movimientos"]), 2)
        self.assertEqual([m["saldo_acumulado"] for m in res_rango.data["movimientos"]], ["200.00", "400.00"])
