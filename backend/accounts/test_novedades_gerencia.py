from datetime import datetime, time as dt_time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.models import (
    AlertaStockMinimo,
    EstadoJornadaBodega,
    Existencia,
    JornadaBodega,
    Movimiento,
    TipoMovimiento,
    TipoUbicacion,
    Ubicacion,
)
from clientes.models import Cliente, PuntoVenta
from facturacion.models import (
    CondicionDocumento,
    EstadoFactura,
    EstadoTurnoCaja,
    Factura,
    FacturaLinea,
    FormaPago,
    MovimientoCaja,
    RangoFiscal,
    TipoFiscal,
    TurnoCaja,
)
from libros.models import CierreDiario
from productos.models import Categoria, Producto

User = get_user_model()


class NovedadesGerenciaTests(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.ayer = self.hoy - timedelta(days=1)
        tz = timezone.get_current_timezone()
        self.ayer_mediodia = timezone.make_aware(datetime.combine(self.ayer, dt_time(12, 0)), tz)

        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia"},
        )
        self.gerente = User.objects.create_user(
            username="gerente_nov",
            password="pass1234",
            role=self.role_gerencia,
            first_name="Ana",
            last_name="Gerencia",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.gerente)

        self.punto = PuntoVenta.objects.create(code="pdv_1", name="Tienda Central", activo=True)
        self.ubicacion = Ubicacion.objects.create(
            codigo="BOD-01",
            nombre="Bodega Principal",
            tipo=TipoUbicacion.BODEGA_PRINCIPAL,
        )
        self.categoria = Categoria.objects.create(nombre="Pollo")
        self.producto = Producto.objects.create(
            codigo="POL-100",
            nombre="Pollo Fresco",
            categoria=self.categoria,
            costo_promedio=Decimal("35.0000"),
            costo_ultimo=Decimal("35.0000"),
            precio_base=Decimal("55.00"),
            stock_minimo=Decimal("20.00"),
        )
        self.cliente = Cliente.objects.create(
            nombre="Restaurante El Sol",
            punto=self.punto,
            credito_habilitado=True,
            limite_credito=Decimal("1000.00"),
        )

    def test_novedades_operacion_cerrada_y_resumen_ayer_nulo_si_sin_actividad(self):
        resp = self.client.get("/api/gerencia/operacion-vivo/")
        self.assertEqual(resp.status_code, 200)
        nov = resp.data["novedades_gerencia"]
        ids = [it["id"] for it in nov["items"]]
        self.assertIn("abrir_caja", ids)
        self.assertIn("abrir_bodega", ids)
        self.assertIsNone(nov["resumen_ayer"])
        self.assertIn("caja_transferencias_cheques", resp.data["resumen_ejecutivo_hoy"])
        self.assertIn("facturas_hoy_count", resp.data["resumen_ejecutivo_hoy"])

    def test_novedades_completas_inventario_clientes_control_y_resumen_ayer(self):
        # 1. Abrir bodega y caja hoy (con transferencia y factura hoy)
        JornadaBodega.objects.create(
            fecha=self.hoy,
            abierta_por=self.gerente,
            estado=EstadoJornadaBodega.ABIERTA,
        )
        turno_hoy = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerente,
            monto_inicial=Decimal("500.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )
        MovimientoCaja.objects.create(
            turno=turno_hoy,
            tipo="ingreso_venta",
            forma=FormaPago.TRANSFERENCIA,
            monto=Decimal("250.00"),
            creado_por=self.gerente,
        )

        # 2. Existencia próxima a vencer (<= 7 días) + AlertaStockMinimo
        ex = Existencia.objects.create(
            ubicacion=self.ubicacion,
            producto=self.producto,
            lote="LOTE-V1",
            fecha_vencimiento=self.hoy + timedelta(days=3),
            cantidad=Decimal("5.000"),
            costo_unitario=Decimal("35.0000"),
        )
        AlertaStockMinimo.objects.create(
            producto=self.producto,
            ubicacion=self.ubicacion,
            existencia_actual=Decimal("5.000"),
            stock_minimo=Decimal("20.000"),
            mensaje="Stock bajo",
        )

        # 3. Factura vencida (credito, 90% del límite de crédito 1000 -> 900)
        fac_vencida = Factura.objects.create(
            codigo="FAC-VENC-1",
            punto=self.punto,
            cliente=self.cliente,
            fecha=self.hoy - timedelta(days=20),
            fecha_vencimiento=self.hoy - timedelta(days=2),
            condicion=CondicionDocumento.CREDITO,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("900.00"),
            creado_por=self.gerente,
        )
        FacturaLinea.objects.create(
            factura=fac_vencida,
            existencia_pos=ex,
            cantidad=Decimal("10.000"),
            precio=Decimal("90.00"),
            importe=Decimal("900.00"),
            costo_unitario=Decimal("35.0000"),
            costo_total=Decimal("350.00"),
        )

        # 4. Factura anulada hoy
        Factura.objects.create(
            codigo="FAC-ANUL-HOY",
            punto=self.punto,
            cliente=self.cliente,
            fecha=self.hoy,
            condicion=CondicionDocumento.CONTADO,
            estado=EstadoFactura.ANULADA,
            total_documento=Decimal("150.00"),
            motivo_anulacion="Error de digitación",
            anulado_por=self.gerente,
            anulado_en=timezone.now(),
            creado_por=self.gerente,
        )

        # 5. CAI próximo a agotarse (< 50)
        RangoFiscal.objects.create(
            punto=self.punto,
            tipo=TipoFiscal.FACTURA,
            serie="001-001-01",
            cai="CAI-TEST-1234",
            fecha_limite=self.hoy + timedelta(days=3),
            desde=1,
            hasta=20,
            siguiente=5,
            activo=True,
        )

        # 6. Eventos de ayer: venta, anulación, merma, diferencia en arqueo y cierre automático
        Factura.objects.create(
            codigo="FAC-AYER-1",
            punto=self.punto,
            cliente=self.cliente,
            fecha=self.ayer,
            condicion=CondicionDocumento.CONTADO,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("1200.00"),
            creado_por=self.gerente,
        )
        Factura.objects.create(
            codigo="FAC-AYER-ANUL",
            punto=self.punto,
            cliente=self.cliente,
            fecha=self.ayer,
            condicion=CondicionDocumento.CONTADO,
            estado=EstadoFactura.ANULADA,
            total_documento=Decimal("80.00"),
            motivo_anulacion="Cliente canceló",
            anulado_por=self.gerente,
            anulado_en=self.ayer_mediodia,
            creado_por=self.gerente,
        )
        mov_merma = Movimiento.objects.create(
            ubicacion=self.ubicacion,
            tipo=TipoMovimiento.SALIDA_DANADO,
            producto=self.producto,
            cantidad=Decimal("2.000"),
            costo_unitario=Decimal("35.0000"),
            costo_total=Decimal("70.00"),
            creado_por=self.gerente,
        )
        Movimiento.objects.filter(pk=mov_merma.pk).update(creado_en=self.ayer_mediodia)

        turno_ayer = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.gerente,
            monto_inicial=Decimal("300.00"),
            estado=EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE,
            cierre_automatico=True,
            efectivo_esperado=Decimal("1500.00"),
            efectivo_contado=Decimal("1450.00"),
            diferencia_efectivo=Decimal("-50.00"),
            usuario_cierre=self.gerente,
        )
        TurnoCaja.objects.filter(pk=turno_ayer.pk).update(
            fecha_apertura=self.ayer_mediodia,
            fecha_cierre=self.ayer_mediodia,
        )
        CierreDiario.objects.update_or_create(
            fecha=self.ayer,
            defaults={
                "concepto": f"Cierre {self.ayer:%Y-%m-%d}",
                "total": Decimal("1200.00"),
                "cierre_automatico": True,
                "requiere_revision": True,
            },
        )

        resp = self.client.get("/api/gerencia/operacion-vivo/")
        self.assertEqual(resp.status_code, 200)

        res_hoy = resp.data["resumen_ejecutivo_hoy"]
        self.assertEqual(res_hoy["caja_transferencias_cheques"], "250.00")

        nov = resp.data["novedades_gerencia"]
        ids = [it["id"] for it in nov["items"]]
        self.assertNotIn("abrir_caja", ids)
        self.assertNotIn("abrir_bodega", ids)
        self.assertIn("stock_bajo", ids)
        self.assertIn("proximos_vencer", ids)
        self.assertIn("pagos_vencidos", ids)
        self.assertIn("clientes_cerca_limite_credito", ids)
        self.assertIn("facturas_anuladas_hoy", ids)
        self.assertIn("cai_alerta", ids)

        res_ayer = nov["resumen_ayer"]
        self.assertIsNotNone(res_ayer)
        self.assertEqual(res_ayer["ventas_totales"], "1200.00")
        self.assertEqual(res_ayer["ventas_contado"], "1200.00")
        self.assertTrue(res_ayer["tuvo_cierre_automatico"])
        self.assertEqual(len(res_ayer["cajas_auto_cerradas"]), 1)
        self.assertEqual(len(res_ayer["diferencias_arqueo_caja"]), 1)
        self.assertEqual(len(res_ayer["facturas_anuladas"]), 1)
        self.assertEqual(res_ayer["mermas_valor"], "70.00")
        self.assertIn("cierre", res_ayer["resumen_linea"].lower())
        self.assertIn("mermas", res_ayer["resumen_linea"].lower())
