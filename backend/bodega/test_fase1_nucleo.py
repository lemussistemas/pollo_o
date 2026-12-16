from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.seed import seed
from bodega.models import Compra, Existencia, TipoUbicacion, Ubicacion
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, EstadoCarga, TipoVehiculo, Vehiculo
from distribucion.services import agregar_linea, despachar
from distribucion.workflow import estado_unico_vehiculo
from facturacion.models import Factura
from productos.models import Producto, TipoImpuesto

User = get_user_model()


class Fase1NucleoOperativoFiscalTests(TestCase):
    def setUp(self):
        seed()
        self.gerencia = User.objects.get(username="gerencia")
        self.bodega = User.objects.get(username="inventario")
        self.vendedor = User.objects.get(username="vendedor")
        self.punto, _ = PuntoVenta.objects.get_or_create(code="sala_ventas", defaults={"name": "Sala de ventas", "sort_order": 2})
        self.bp, _ = Ubicacion.objects.get_or_create(
            codigo="bodega-principal",
            defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL},
        )
        self.cf, _ = Ubicacion.objects.get_or_create(
            codigo="cuarto-frio",
            defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO},
        )
        self.prod_exento = Producto.objects.create(
            codigo="F1-001",
            nombre="Pollo Entero Fresco",
            unidad="libra",
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("40.00"),
            activo=True,
        )
        self.prod_isv15 = Producto.objects.create(
            codigo="F1-002",
            nombre="Chorizo Empacado Toledo",
            unidad="unidad",
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("100.00"),
            activo=True,
        )
        self.prod_isv18 = Producto.objects.create(
            codigo="F1-003",
            nombre="Producto Especial 18%",
            unidad="unidad",
            tipo_impuesto=TipoImpuesto.ISV_18,
            precio_base=Decimal("200.00"),
            activo=True,
        )
        self.cliente = Cliente.objects.create(
            codigo="C-F1-01",
            nombre="Supermercado Olanchito",
            punto=self.punto,
            telefono="9988-7766",
            zona="centro",
            ruta="olanchito",
            credito_habilitado=True,
            limite_credito=Decimal("5000.00"),
            dias_credito=30,
            activo=True,
        )
        self.vehiculo = Vehiculo.objects.create(
            codigo="cam-f1",
            nombre="Camión F1",
            tipo=TipoVehiculo.CAMION,
            vendedor=self.vendedor,
            activo=True,
        )

    def _api(self, user):
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def test_compras_duplicado_cxp_y_ubicaciones(self):
        ger = self._api(self.gerencia)
        bod = self._api(self.bodega)
        # 1. Crear proveedor completo
        res_p = ger.post(
            "/api/proveedores/",
            {
                "nombre": "CADECA Prueba",
                "rtn": "08019003259634",
                "contacto": "Juan Pérez",
                "telefono": "2275-3000",
                "condicion_pago": "credito",
                "dias_credito": 15,
            },
            format="json",
        )
        self.assertEqual(res_p.status_code, 201, res_p.data)
        prov_id = res_p.data["proveedor"]["id"]

        # 2. Registrar compra a crédito recibida en Cuarto Frío con ISV 15%
        res_c = ger.post(
            "/api/compras/",
            {
                "proveedor_id": prov_id,
                "numero_factura": "010-001-01-99990001",
                "fecha": "2026-12-07",
                "condicion_pago": "credito",
                "ubicacion_destino_id": self.cf.id,
                "lineas": [
                    {
                        "producto_id": self.prod_isv15.id,
                        "cantidad": "10",
                        "costo_unitario": "60.00",
                        "lote": "CF-01",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(res_c.status_code, 201, res_c.data)
        compra_id = res_c.data["compra"]["id"]
        # Base 600 + ISV 15% (90) = 690
        self.assertEqual(res_c.data["compra"]["subtotal"], "600.00")
        self.assertEqual(res_c.data["compra"]["impuesto"], "90.00")
        self.assertEqual(res_c.data["compra"]["total"], "690.00")
        self.assertEqual(res_c.data["compra"]["saldo_pendiente"], "690.00")

        # Confirmar recepción física en Cuarto Frío (requiere jornada abierta)
        bod.post("/api/bodega/jornada/abrir/", {}, format="json")
        linea_id = res_c.data["compra"]["lineas"][0]["id"]
        res_conf = bod.post(
            f"/api/bodega/recepciones-pendientes/{compra_id}/confirmar/",
            {
                "lineas": [{"linea_id": linea_id, "peso_libras_recibido": "10.000", "lote_recibido": "CF-01"}],
                "nota_recepcion": "Recepción en Cuarto Frío",
            },
            format="json",
        )
        self.assertEqual(res_conf.status_code, 200, res_conf.data)

        # Verificar recepción en Cuarto Frío y actualización de costo_ultimo
        ex_cf = Existencia.objects.get(producto=self.prod_isv15, ubicacion=self.cf, lote="CF-01")
        self.assertEqual(ex_cf.cantidad, Decimal("10.000"))
        self.assertEqual(ex_cf.costo_unitario, Decimal("60.0000"))
        self.prod_isv15.refresh_from_db()
        self.assertEqual(self.prod_isv15.costo_ultimo, Decimal("60.0000"))

        # 3. Bloquear factura duplicada del mismo proveedor
        res_dup = ger.post(
            "/api/compras/",
            {
                "proveedor_id": prov_id,
                "numero_factura": "010-001-01-99990001",
                "fecha": "2026-12-07",
                "ubicacion_destino_id": self.cf.id,
                "lineas": [{"producto_id": self.prod_isv15.id, "cantidad": "5", "costo_unitario": "60.00"}],
            },
            format="json",
        )
        self.assertEqual(res_dup.status_code, 400)

        # 4. Traslado de Cuarto Frío a Bodega Principal (bloquea si supera disponible)
        res_bad_tr = bod.post(
            "/api/bodega/traslados/",
            {"existencia_id": ex_cf.id, "ubicacion_destino_id": self.bp.id, "cantidad": "25"},
            format="json",
        )
        self.assertEqual(res_bad_tr.status_code, 400)
        res_ok_tr = bod.post(
            "/api/bodega/traslados/",
            {"existencia_id": ex_cf.id, "ubicacion_destino_id": self.bp.id, "cantidad": "4"},
            format="json",
        )
        self.assertEqual(res_ok_tr.status_code, 201, res_ok_tr.data)
        ex_cf.refresh_from_db()
        self.assertEqual(ex_cf.cantidad, Decimal("6.000"))

        # 5. CxP: abono parcial y bloqueo de sobrepago
        res_over = ger.post(
            f"/api/cxp/{compra_id}/abonos/",
            {"monto": "700.00", "forma_pago": "transferencia"},
            format="json",
        )
        self.assertEqual(res_over.status_code, 400)
        res_ab = ger.post(
            f"/api/cxp/{compra_id}/abonos/",
            {"monto": "200.00", "forma_pago": "transferencia", "referencia": "TRF-001"},
            format="json",
        )
        self.assertEqual(res_ab.status_code, 201, res_ab.data)
        self.assertEqual(res_ab.data["compra"]["saldo_pendiente"], "490.00")

    def test_isv_real_caja_operativa_y_cxc(self):
        ger = self._api(self.gerencia)
        # Abrir caja en Sala de ventas
        res_open = ger.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "500.00"},
            format="json",
        )
        self.assertEqual(res_open.status_code, 201, res_open.data)
        turno_id = res_open.data["turno"]["id"]

        # Bloquear segunda apertura simultánea en el mismo punto
        res_open_2 = ger.post("/api/caja/turnos/", {"punto_id": self.punto.id, "monto_inicial": "100.00"}, format="json")
        self.assertEqual(res_open_2.status_code, 400)

        # Preparar stock y despacho para facturar productos Exento + ISV 15% + ISV 18%
        ex0 = Existencia.objects.create(ubicacion=self.bp, producto=self.prod_exento, lote="L0", cantidad=Decimal("20"))
        ex15 = Existencia.objects.create(ubicacion=self.bp, producto=self.prod_isv15, lote="L15", cantidad=Decimal("20"))
        ex18 = Existencia.objects.create(ubicacion=self.bp, producto=self.prod_isv18, lote="L18", cantidad=Decimal("20"))
        carga = Carga.objects.create(vehiculo=self.vehiculo, fecha=date(2026, 12, 7), estado=EstadoCarga.EN_RUTA)
        cl0 = agregar_linea(carga, ex0.id, Decimal("5"), self.bodega)
        cl15 = agregar_linea(carga, ex15.id, Decimal("5"), self.bodega)
        cl18 = agregar_linea(carga, ex18.id, Decimal("5"), self.bodega)
        d = despachar(carga, self.punto, cl0.id, Decimal("5"), self.bodega)
        despachar(carga, self.punto, cl15.id, Decimal("5"), self.bodega)
        despachar(carga, self.punto, cl18.id, Decimal("5"), self.bodega)
        dls = {dl.linea.producto_id: dl.id for dl in d.lineas.select_related("linea").all()}

        # Facturar: 2x40 exento (80) + 1x100 ISV 15% (100+15=115) + 1x200 ISV 18% (200+36=236) = Total 431.00
        # Pagar 100 efectivo + 131 transferencia -> Saldo crédito 200.00 (CxC)
        res_f = ger.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": "2026-12-07",
                "lleva_cai": False,
                "lineas": [
                    {"despacho_linea_id": dls[self.prod_exento.id], "cantidad": "2"},
                    {"despacho_linea_id": dls[self.prod_isv15.id], "cantidad": "1"},
                    {"despacho_linea_id": dls[self.prod_isv18.id], "cantidad": "1"},
                ],
                "pagos": [
                    {"forma": "efectivo", "monto": "100.00"},
                    {"forma": "transferencia", "monto": "131.00", "referencia": "BAC-99"},
                ],
            },
            format="json",
        )
        self.assertEqual(res_f.status_code, 201, res_f.data)
        fac = Factura.objects.get(pk=res_f.data["factura_id"])
        self.assertEqual(fac.exenta, Decimal("80.00"))
        self.assertEqual(fac.gravada_15, Decimal("100.00"))
        self.assertEqual(fac.isv_15, Decimal("15.00"))
        self.assertEqual(fac.gravada_18, Decimal("200.00"))
        self.assertEqual(fac.isv_18, Decimal("36.00"))
        self.assertEqual(fac.total_documento, Decimal("431.00"))
        self.assertEqual(fac.saldo(), Decimal("200.00"))
        self.assertIsNotNone(fac.fecha_vencimiento)

        # Verificar CxC refleja el saldo de 200.00
        res_cxc = ger.get("/api/cxc/")
        self.assertEqual(res_cxc.status_code, 200)
        self.assertEqual(res_cxc.data["total_cartera"], "200.00")

        # Cerrar caja con arqueo (500 inicial + 100 efectivo = 600 esperado; transferencias = 131)
        res_close = ger.post(
            f"/api/caja/turnos/{turno_id}/cerrar/",
            {"efectivo_contado": "595.00", "notas_cierre": "Faltante de 5 L"},
            format="json",
        )
        self.assertEqual(res_close.status_code, 200, res_close.data)
        self.assertEqual(res_close.data["turno"]["efectivo_esperado"], "600.00")
        self.assertEqual(res_close.data["turno"]["transferencias_verificadas"], "131.00")
        self.assertEqual(res_close.data["turno"]["diferencia_efectivo"], "-5.00")

    def test_liquidacion_ruta_y_modal_bloqueante_gerencia(self):
        bod = self._api(self.bodega)
        ger = self._api(self.gerencia)
        ex = Existencia.objects.create(ubicacion=self.bp, producto=self.prod_exento, lote="LR", cantidad=Decimal("10"))
        carga = Carga.objects.create(vehiculo=self.vehiculo, fecha=date(2026, 12, 7), estado=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO)
        cl = agregar_linea(carga, ex.id, Decimal("5"), self.bodega)

        # Bodega envía liquidación física y monetaria -> camión NO queda Disponible hasta Gerencia
        res_liq = bod.post(
            f"/api/distribucion/cargas/{carga.id}/liquidar/",
            {
                "lineas": [{"linea_id": cl.id, "regresado": "4.000"}],
                "efectivo_entregado": "0.00",
                "transferencias_reportadas": "0.00",
                "observaciones": "1 LB dañada en ruta",
            },
            format="json",
        )
        self.assertEqual(res_liq.status_code, 201, res_liq.data)
        liq_id = res_liq.data["liquidacion_id"]
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "pendiente_autorizacion_cierre")

        # Bodega NO ve pendientes en /api/gerencia/pendientes/
        res_p_bod = bod.get("/api/gerencia/pendientes/")
        self.assertEqual(res_p_bod.data["count"], 0)

        # Gerencia SÍ recibe el pendiente para su Modal Bloqueante
        res_p_ger = ger.get("/api/gerencia/pendientes/")
        self.assertEqual(res_p_ger.data["count"], 1)
        self.assertEqual(res_p_ger.data["items"][0]["tipo"], "liquidacion_ruta")

        # Gerencia aprueba el cierre -> camión finalmente pasa a Disponible y count=0
        res_dec = ger.post(
            f"/api/distribucion/liquidaciones/{liq_id}/decidir/",
            {"decision": "aprobar", "motivo": "Revisado y aprobado"},
            format="json",
        )
        self.assertEqual(res_dec.status_code, 200, res_dec.data)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "disponible")
        res_p_after = ger.get("/api/gerencia/pendientes/")
        self.assertEqual(res_p_after.data["count"], 0)
