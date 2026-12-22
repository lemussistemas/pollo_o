import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega, Movimiento, TipoMovimiento
from bodega.services import aplicar_movimiento, asegurar_tres_bodegas, ubicacion_default
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, EstadoCarga, Vehiculo
from distribucion.services import agregar_linea, despachar
from facturacion.models import (
    EstadoTurnoCaja,
    Factura,
    FormaPago,
    MovimientoCaja,
    Pago,
    TurnoCaja,
)
from facturacion.services import FacturaError, _calcular_impuesto_linea
from productos.models import Categoria, Producto

User = get_user_model()


class BlindajeFacturacionYCajaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        asegurar_tres_bodegas()
        cls.gerencia = User.objects.get(username="gerencia")
        cls.admin = User.objects.get(username="admin")
        cls.facturacion = User.objects.get(username="facturacion")
        cls.vendedor = User.objects.get(username="vendedor")

        cls.punto = PuntoVenta.objects.filter(activo=True).exclude(code="ruta_foranea").first() or PuntoVenta.objects.first()
        cls.punto_ruta = PuntoVenta.objects.filter(code="ruta_foranea").first() or cls.punto

        cls.vehiculo = Vehiculo.objects.get(codigo="camion-1")
        cls.vehiculo.vendedor = cls.vendedor
        cls.vehiculo.save(update_fields=["vendedor"])

        cls.cliente_pdv = Cliente.objects.create(
            nombre="Cliente Blindaje PDV",
            telefono="99112233",
            punto=cls.punto,
            credito_habilitado=True,
            limite_credito=Decimal("50000.00"),
            activo=True,
        )
        cls.cliente_ruta = Cliente.objects.create(
            nombre="Cliente Blindaje Ruta",
            telefono="99445566",
            punto=cls.punto_ruta,
            vendedor=cls.vendedor,
            zona="24_de_mayo",
            ruta="olanchito",
            credito_habilitado=False,
            activo=True,
        )

        cls.cat = Categoria.objects.create(nombre="BLINDAJE", activa=True)
        cls.producto = Producto.objects.create(
            codigo="BLD-001",
            nombre="Pechuga Blindaje",
            categoria=cls.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            costo_ultimo=Decimal("40.0000"),
            costo_promedio=Decimal("40.0000"),
            precio_base=Decimal("60.00"),
            precio_minimo=Decimal("48.00"),
            activo=True,
        )

        mov = Movimiento.objects.create(
            ubicacion=ubicacion_default(),
            tipo=TipoMovimiento.INGRESO,
            producto=cls.producto,
            cantidad=Decimal("500.000"),
            costo_unitario=Decimal("40.0000"),
            lote="L-BLD-1",
            fecha_vencimiento=timezone.localdate() + timedelta(days=30),
            nota="Stock inicial blindaje",
            creado_por=cls.gerencia,
        )
        aplicar_movimiento(mov)
        cls.existencia_bp = Existencia.objects.get(producto=cls.producto, lote="L-BLD-1")

    def setUp(self):
        cache.clear()
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)

    def tearDown(self):
        cache.clear()

    def _login(self, username):
        client = APIClient()
        res = client.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def _mobile_login(self, username="vendedor"):
        client = APIClient()
        res = client.post(
            "/api/mobile/v1/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def _crear_despacho_pdv(self, cantidad=Decimal("50.000")):
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            creado_por=self.gerencia,
        )
        linea = agregar_linea(carga, self.existencia_bp.id, cantidad, self.gerencia)
        desp = despachar(carga, self.punto, linea.id, cantidad, self.gerencia)
        return desp.lineas.first()

    # ------------------------------------------------------------------
    # BLOQUE 3.1: Bloquear venta por debajo del costo promedio
    # ------------------------------------------------------------------

    def test_b3_pdv_bloquea_venta_bajo_costo_y_permite_autorizada_por_gerencia(self):
        desp_linea = self._crear_despacho_pdv()
        TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.facturacion,
            monto_inicial=Decimal("500.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )

        # 1. Sin confirmación -> 400 (incluso para Gerencia)
        ger = self._login("gerencia")
        r_no_conf = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "2.000", "precio_unitario": "35.00"}],
                "pagos": [{"forma": "efectivo", "monto": "70.00"}],
            },
            format="json",
        )
        self.assertEqual(r_no_conf.status_code, 400, r_no_conf.content)

        # 2. Cajero (rol facturacion) intenta confirmar con motivo -> 400 (rol no autorizado)
        caj = self._login("facturacion")
        r_rol = caj.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "confirmar_venta_bajo_costo": True,
                "motivo_venta_bajo_costo": "Liquidación autorizada por caja",
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "2.000", "precio_unitario": "35.00"}],
                "pagos": [{"forma": "efectivo", "monto": "70.00"}],
            },
            format="json",
        )
        self.assertEqual(r_rol.status_code, 400, r_rol.content)

        # 3. Gerencia con confirmación pero SIN motivo -> 400
        r_sin_motivo = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "confirmar_venta_bajo_costo": True,
                "motivo_venta_bajo_costo": "   ",
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "2.000", "precio_unitario": "35.00"}],
                "pagos": [{"forma": "efectivo", "monto": "70.00"}],
            },
            format="json",
        )
        self.assertEqual(r_sin_motivo.status_code, 400, r_sin_motivo.content)

        # 4. Gerencia con confirmación + motivo -> 201 y registra AuditLog
        r_ok = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "confirmar_venta_bajo_costo": True,
                "motivo_venta_bajo_costo": "Liquidación de lote próximo a vencer",
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "2.000", "precio_unitario": "35.00"}],
                "pagos": [{"forma": "efectivo", "monto": "70.00"}],
            },
            format="json",
        )
        self.assertEqual(r_ok.status_code, 201, r_ok.content)
        self.assertTrue(
            AuditLog.objects.filter(
                modulo="FACTURACION",
                accion="VENTA_BAJO_COSTO_AUTORIZADA",
                detalle__icontains="Liquidación de lote próximo a vencer",
            ).exists()
        )

    def test_b3_ruta_y_movil_bloquean_venta_bajo_costo(self):
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            creado_por=self.gerencia,
        )
        cl = agregar_linea(carga, self.existencia_bp.id, Decimal("20.000"), self.gerencia)
        TurnoCaja.objects.create(
            punto=self.punto_ruta,
            usuario_apertura=self.gerencia,
            monto_inicial=Decimal("100.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )

        # Ruta web: vendedor bloqueado (400)
        ven = self._login("vendedor")
        r_ruta_bad = ven.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": self.cliente_ruta.id,
                "confirmar_venta_bajo_costo": True,
                "motivo_venta_bajo_costo": "Intento vendedor",
                "lineas": [{"carga_linea_id": cl.id, "cantidad": "2.000", "precio_unitario": "30.00"}],
                "pagos": [{"forma": "efectivo", "monto": "60.00"}],
            },
            format="json",
        )
        self.assertEqual(r_ruta_bad.status_code, 400, r_ruta_bad.content)

        # Ruta web: admin autoriza con motivo -> 201 + AuditLog
        adm = self._login("admin")
        r_ruta_ok = adm.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": self.cliente_ruta.id,
                "confirmar_venta_bajo_costo": True,
                "motivo_venta_bajo_costo": "Autorizado por administración en ruta",
                "lineas": [{"carga_linea_id": cl.id, "cantidad": "2.000", "precio_unitario": "30.00"}],
                "pagos": [{"forma": "efectivo", "monto": "60.00"}],
            },
            format="json",
        )
        self.assertEqual(r_ruta_ok.status_code, 201, r_ruta_ok.content)
        self.assertTrue(
            AuditLog.objects.filter(
                modulo="FACTURACION",
                accion="VENTA_BAJO_COSTO_AUTORIZADA",
                detalle__icontains="Autorizado por administración en ruta",
            ).exists()
        )

        # Móvil: vendedor bloqueado (400) incluso con descuento que baje el precio neto debajo del costo
        mob = self._mobile_login("vendedor")
        r_mob_bad = mob.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "transfer_id": carga.id,
                "cliente_id": self.cliente_ruta.id,
                "forma_pago": "efectivo",
                "lineas": [
                    {
                        "producto_id": self.producto.id,
                        "cantidad": "2.000",
                        "libras": "2.000",
                        "unidad_medida": "LB",
                        "precio_unitario": "50.00",
                        "descuento": "30.00",  # precio aplicado = 35.00 < costo 40.00
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r_mob_bad.status_code, 400, r_mob_bad.content)
        self.assertEqual(r_mob_bad.data["status"], "rejected")
        self.assertEqual(r_mob_bad.data["reason"], "venta_bajo_costo")

    # ------------------------------------------------------------------
    # BLOQUE 3.2: Bloquear descuentos inválidos (> 100% o negativos)
    # ------------------------------------------------------------------

    def test_b3_descuentos_invalidos_bloqueados_en_servicio_pdv_y_movil(self):
        # Servicio _calcular_impuesto_linea
        with self.assertRaises(FacturaError):
            _calcular_impuesto_linea(self.producto, Decimal("2"), Decimal("50.00"), descuento=Decimal("-1.00"))
        with self.assertRaises(FacturaError):
            _calcular_impuesto_linea(self.producto, Decimal("2"), Decimal("50.00"), descuento=Decimal("100.01"))

        # PDV API
        desp_linea = self._crear_despacho_pdv()
        ger = self._login("gerencia")
        for bad_desc in ("-5.00", "150.00"):
            r_pdv = ger.post(
                "/api/facturacion/facturas/",
                {
                    "punto_id": self.punto.id,
                    "cliente_id": self.cliente_pdv.id,
                    "lineas": [
                        {
                            "despacho_linea_id": desp_linea.id,
                            "cantidad": "2.000",
                            "precio_unitario": "60.00",
                            "descuento": bad_desc,
                        }
                    ],
                    "pagos": [],
                },
                format="json",
            )
            self.assertEqual(r_pdv.status_code, 400, r_pdv.content)

        # Móvil API
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            creado_por=self.gerencia,
        )
        agregar_linea(carga, self.existencia_bp.id, Decimal("10.000"), self.gerencia)
        mob = self._mobile_login("vendedor")
        for bad_desc in ("-1.00", "121.00"):
            r_mob = mob.post(
                "/api/mobile/v1/invoices/",
                {
                    "uuid": str(uuid.uuid4()),
                    "transfer_id": carga.id,
                    "cliente_id": self.cliente_ruta.id,
                    "forma_pago": "efectivo",
                    "lineas": [
                        {
                            "producto_id": self.producto.id,
                            "cantidad": "2.000",
                            "libras": "2.000",
                            "unidad_medida": "LB",
                            "precio_unitario": "60.00",
                            "descuento": bad_desc,
                        }
                    ],
                },
                format="json",
            )
            self.assertEqual(r_mob.status_code, 400, r_mob.content)
            self.assertEqual(r_mob.data["status"], "rejected")

    # ------------------------------------------------------------------
    # BLOQUE 4.1: Caja obligatoria en efectivo, atomicidad, egresos y concurrencia
    # ------------------------------------------------------------------

    def test_b4_abono_efectivo_exige_caja_y_abonos_multiples_son_atomicos(self):
        desp_linea = self._crear_despacho_pdv()
        ger = self._login("gerencia")

        # Crear factura al crédito (sin turno de caja abierto)
        r_fac = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "5.000", "precio_unitario": "60.00"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(r_fac.status_code, 201, r_fac.content)
        fac = Factura.objects.get(pk=r_fac.data["factura_id"])

        # 1. Abono en efectivo sin turno abierto -> 400
        r_ab_ef = ger.post(
            f"/api/facturacion/facturas/{fac.id}/abonos/",
            {"forma": "efectivo", "monto": "100.00"},
            format="json",
        )
        self.assertEqual(r_ab_ef.status_code, 400, r_ab_ef.content)
        self.assertEqual(Pago.objects.filter(factura=fac).count(), 0)

        # 2. Abono múltiple donde el 1ro (transferencia) es válido y el 2do (efectivo sin caja) falla -> ROLLBACK total
        cache.clear()
        r_multi_fail = ger.post(
            f"/api/facturacion/facturas/{fac.id}/abonos/",
            {
                "pagos": [
                    {"forma": "transferencia", "monto": "100.00", "referencia": "TR-1"},
                    {"forma": "efectivo", "monto": "100.00"},
                ]
            },
            format="json",
        )
        self.assertEqual(r_multi_fail.status_code, 400, r_multi_fail.content)
        self.assertEqual(Pago.objects.filter(factura=fac).count(), 0)

        # 3. Abrir turno -> abono múltiple ahora sí pasa (201) y registra movimiento en caja
        turno = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerencia,
            monto_inicial=Decimal("200.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )
        cache.clear()
        r_multi_ok = ger.post(
            f"/api/facturacion/facturas/{fac.id}/abonos/",
            {
                "pagos": [
                    {"forma": "transferencia", "monto": "100.00", "referencia": "TR-1"},
                    {"forma": "efectivo", "monto": "100.00"},
                ]
            },
            format="json",
        )
        self.assertEqual(r_multi_ok.status_code, 201, r_multi_ok.content)
        self.assertEqual(Pago.objects.filter(factura=fac).count(), 2)
        self.assertTrue(MovimientoCaja.objects.filter(turno=turno, tipo="abono_cxc", forma=FormaPago.EFECTIVO).exists())

    def test_b4_devolucion_reembolso_efectivo_exige_caja_abierta(self):
        desp_linea = self._crear_despacho_pdv()
        ger = self._login("gerencia")

        # Factura pagada por transferencia (sin turno abierto)
        r_fac = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "2.000", "precio_unitario": "60.00"}],
                "pagos": [{"forma": "transferencia", "monto": "120.00", "referencia": "TR-DEV"}],
            },
            format="json",
        )
        self.assertEqual(r_fac.status_code, 201, r_fac.content)
        fac = Factura.objects.get(pk=r_fac.data["factura_id"])
        fl = fac.lineas.first()

        # Solicitar devolución
        r_sol = ger.post(
            "/api/facturacion/devoluciones-clientes/",
            {
                "factura_id": fac.id,
                "motivo": "Producto con empaque roto",
                "lineas": [{"factura_linea_id": fl.id, "cantidad": "1.000"}],
            },
            format="json",
        )
        self.assertEqual(r_sol.status_code, 201, r_sol.content)
        dev_id = r_sol.data["devolucion"]["id"]

        # Resolver reembolso en efectivo SIN caja abierta -> 400
        r_fail = ger.post(
            f"/api/facturacion/devoluciones-clientes/{dev_id}/decidir/",
            {
                "decision": "devolver_dinero",
                "destino_producto": "perdida_merma",
                "forma_reembolso": "efectivo",
            },
            format="json",
        )
        self.assertEqual(r_fail.status_code, 400, r_fail.content)

        # Abrir turno de caja -> ahora sí resuelve (200) y registra egreso en caja
        turno = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerencia,
            monto_inicial=Decimal("500.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )
        r_ok = ger.post(
            f"/api/facturacion/devoluciones-clientes/{dev_id}/decidir/",
            {
                "decision": "devolver_dinero",
                "destino_producto": "perdida_merma",
                "forma_reembolso": "efectivo",
            },
            format="json",
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.content)
        self.assertTrue(
            MovimientoCaja.objects.filter(
                turno=turno, tipo="egreso", forma=FormaPago.EFECTIVO, monto=Decimal("60.00")
            ).exists()
        )

    def test_b4_egreso_no_excede_efectivo_y_unique_constraint_y_bloqueo_auto_pendiente(self):
        ger = self._login("gerencia")

        # 1. Abrir turno con L 300.00
        r_open = ger.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "300.00"},
            format="json",
        )
        self.assertEqual(r_open.status_code, 201, r_open.content)
        turno_id = r_open.data["turno"]["id"]

        # 2. UniqueConstraint parcial impide dos turnos abiertos en el mismo punto a nivel BD
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TurnoCaja.objects.create(
                    punto=self.punto,
                    usuario_apertura=self.admin,
                    monto_inicial=Decimal("100.00"),
                    estado=EstadoTurnoCaja.ABIERTA,
                )

        # 3. Egreso que excede efectivo disponible (350 > 300) -> 400
        r_eg_bad = ger.post(
            f"/api/caja/turnos/{turno_id}/egresos/",
            {"monto": "350.00", "nota": "Compra de hielo excedida"},
            format="json",
        )
        self.assertEqual(r_eg_bad.status_code, 400, r_eg_bad.content)

        # 4. Egreso válido (200 <= 300) -> 201; siguiente egreso de 150 > 100 restante -> 400
        r_eg_ok = ger.post(
            f"/api/caja/turnos/{turno_id}/egresos/",
            {"monto": "200.00", "nota": "Pago de combustible"},
            format="json",
        )
        self.assertEqual(r_eg_ok.status_code, 201, r_eg_ok.content)
        cache.clear()
        r_eg_bad2 = ger.post(
            f"/api/caja/turnos/{turno_id}/egresos/",
            {"monto": "150.00", "nota": "Segundo gasto excesivo"},
            format="json",
        )
        self.assertEqual(r_eg_bad2.status_code, 400, r_eg_bad2.content)

        # 5. Turno en cierre_auto_pendiente bloquea nueva apertura (400) hasta conciliar
        TurnoCaja.objects.filter(pk=turno_id).update(estado=EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE)
        r_open_blocked = ger.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "100.00"},
            format="json",
        )
        self.assertEqual(r_open_blocked.status_code, 400, r_open_blocked.content)

        # Conciliar turno auto-pendiente (otro usuario por segregación) -> ahora sí deja abrir nuevo turno
        adm = self._login("admin")
        r_conc = adm.post(
            f"/api/caja/turnos/{turno_id}/conciliar/",
            {"efectivo_contado": "100.00", "notas_cierre": "Arqueo conciliado"},
            format="json",
        )
        self.assertEqual(r_conc.status_code, 200, r_conc.content)

        r_open_ok = ger.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "150.00"},
            format="json",
        )
        self.assertEqual(r_open_ok.status_code, 201, r_open_ok.content)

    def test_b4_anular_factura_contado_revierte_efectivo_esperado_en_caja(self):
        desp_linea = self._crear_despacho_pdv()
        ger = self._login("gerencia")

        # 1. Abrir turno con L 2,000.00
        r_open = ger.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "2000.00"},
            format="json",
        )
        self.assertEqual(r_open.status_code, 201, r_open.content)
        turno_id = r_open.data["turno"]["id"]

        # 2. Emitir 2 facturas de contado en efectivo (L 120.00 y L 180.00) -> Esperado L 2,300.00
        r_f1 = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "2.000", "precio_unitario": "60.00"}],
                "pagos": [{"forma": "efectivo", "monto": "120.00"}],
            },
            format="json",
        )
        self.assertEqual(r_f1.status_code, 201, r_f1.content)
        f1_id = r_f1.data["factura_id"]

        r_f2 = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente_pdv.id,
                "lineas": [{"despacho_linea_id": desp_linea.id, "cantidad": "3.000", "precio_unitario": "60.00"}],
                "pagos": [{"forma": "efectivo", "monto": "180.00"}],
            },
            format="json",
        )
        self.assertEqual(r_f2.status_code, 201, r_f2.content)

        r_caja_mid = ger.get("/api/caja/turnos/")
        turno_mid = next(t for t in r_caja_mid.data["turnos"] if t["id"] == turno_id)
        self.assertEqual(turno_mid["efectivo_esperado"], "2300.00")

        # 3. Anular la segunda factura (L 180.00) -> debe crear egreso y bajar efectivo_esperado a L 2,120.00
        f2_id = r_f2.data["factura_id"]
        r_anul = ger.post(
            f"/api/facturacion/facturas/{f2_id}/anular/",
            {"motivo": "Error en pedido del cliente en mostrador"},
            format="json",
        )
        self.assertEqual(r_anul.status_code, 200, r_anul.content)

        r_caja_after = ger.get("/api/caja/turnos/")
        turno_after = next(t for t in r_caja_after.data["turnos"] if t["id"] == turno_id)
        self.assertEqual(turno_after["ingresos_efectivo"], "300.00")
        self.assertEqual(turno_after["egresos_efectivo"], "180.00")
        self.assertEqual(turno_after["efectivo_esperado"], "2120.00")
        self.assertTrue(
            MovimientoCaja.objects.filter(
                turno_id=turno_id,
                factura_id=f2_id,
                tipo="egreso",
                forma=FormaPago.EFECTIVO,
                monto=Decimal("180.00"),
            ).exists()
        )
        # Factura 1 sigue vigente y su cobro permanece en caja
        self.assertEqual(Factura.objects.get(pk=f1_id).estado, "vigente")
