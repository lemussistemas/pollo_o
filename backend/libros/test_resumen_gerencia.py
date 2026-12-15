from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.models import Existencia, TipoUbicacion, Ubicacion
from clientes.models import Cliente, PuntoVenta
from facturacion.models import CanalFactura, EstadoFactura, Factura, FacturaLinea
from libros.models import CierreDiario, SnapshotInventarioDiario
from libros.resumen_gerencia import calcular_metricas_ganancia_dia, capturar_snapshot_inventario_diario
from productos.models import Categoria, Producto, UnidadMedida

User = get_user_model()


class ResumenGerenciaTests(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.ayer = self.hoy - timedelta(days=1)

        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia"},
        )
        self.user_gerencia = User.objects.create_user(
            username="gerente_test",
            password="pass1234",
            role=self.role_gerencia,
            is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user_gerencia)

        self.categoria = Categoria.objects.create(nombre="Pollo")
        self.ubicacion = Ubicacion.objects.create(
            nombre="Bodega Central",
            tipo=TipoUbicacion.BODEGA_PRINCIPAL,
        )
        self.producto1 = Producto.objects.create(
            codigo="POL-001",
            nombre="Pollo Entero",
            categoria=self.categoria,
            costo_promedio=Decimal("30.0000"),
            costo_ultimo=Decimal("30.0000"),
            precio_base=Decimal("45.00"),
        )
        self.producto2 = Producto.objects.create(
            codigo="POL-002",
            nombre="Pechuga",
            categoria=self.categoria,
            costo_promedio=Decimal("50.0000"),
            costo_ultimo=Decimal("50.0000"),
            precio_base=Decimal("70.00"),
        )
        self.ex1 = Existencia.objects.create(
            ubicacion=self.ubicacion,
            producto=self.producto1,
            clave="POL-001|L1",
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("30.0000"),
        )
        self.ex2 = Existencia.objects.create(
            ubicacion=self.ubicacion,
            producto=self.producto2,
            clave="POL-002|L1",
            cantidad=Decimal("5.000"),
            costo_unitario=Decimal("50.0000"),
        )

    def test_snapshot_unicidad_e_inmutabilidad(self):
        snap1 = capturar_snapshot_inventario_diario(self.hoy)
        self.assertEqual(snap1.total_productos_skus, 2)
        self.assertEqual(snap1.total_unidades_iniciales, Decimal("15.000"))
        # 10*30 + 5*50 = 300 + 250 = 550.00
        self.assertEqual(snap1.costo_total_inventario, Decimal("550.00"))
        # 10*45 + 5*70 = 450 + 350 = 800.00
        self.assertEqual(snap1.valor_venta_esperado, Decimal("800.00"))
        self.assertEqual(snap1.ganancia_esperada_sin_descuento, Decimal("250.00"))

        # Modificamos inventario después de capturar el snapshot
        self.ex1.cantidad = Decimal("100.000")
        self.ex1.save()

        # Llamar de nuevo no debe recalcular
        snap2 = capturar_snapshot_inventario_diario(self.hoy)
        self.assertEqual(snap2.id, snap1.id)
        self.assertEqual(snap2.total_unidades_iniciales, Decimal("15.000"))
        self.assertEqual(snap2.costo_total_inventario, Decimal("550.00"))

        # Unicidad por fecha en BD
        with self.assertRaises(IntegrityError):
            SnapshotInventarioDiario.objects.create(fecha=self.hoy)

    def test_calculo_ganancia_bruta_y_division_por_cero(self):
        # Día sin ventas -> margen 0.00 sin ZeroDivisionError
        metricas_vacio = calcular_metricas_ganancia_dia(self.ayer)
        self.assertEqual(metricas_vacio["ventas_totales_netas"], Decimal("0.00"))
        self.assertEqual(metricas_vacio["costo_de_lo_vendido"], Decimal("0.00"))
        self.assertEqual(metricas_vacio["ganancia_bruta"], Decimal("0.00"))
        self.assertEqual(metricas_vacio["margen_bruto_porcentaje"], Decimal("0.00"))
        self.assertEqual(metricas_vacio["total_descuentos_otorgados"], Decimal("0.00"))

        # Día con factura vigente
        punto = PuntoVenta.objects.create(name="Caja 1", activo=True)
        cliente = Cliente.objects.create(nombre="Cliente Test", punto=punto)
        factura = Factura.objects.create(
            numero="001-001-01-00000001",
            fecha=self.hoy,
            punto=punto,
            cliente=cliente,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("400.00"),
        )
        FacturaLinea.objects.create(
            factura=factura,
            existencia_pos=self.ex1,
            cantidad=Decimal("10.000"),
            precio=Decimal("40.00"),
            descuento_total=Decimal("50.00"),
            importe=Decimal("400.00"),
            costo_unitario=Decimal("30.0000"),
            costo_total=Decimal("300.00"),
        )

        metricas = calcular_metricas_ganancia_dia(self.hoy)
        self.assertEqual(metricas["ventas_totales_netas"], Decimal("400.00"))
        self.assertEqual(metricas["costo_de_lo_vendido"], Decimal("300.00"))
        self.assertEqual(metricas["ganancia_bruta"], Decimal("100.00"))
        self.assertEqual(metricas["margen_bruto_porcentaje"], Decimal("25.00"))
        self.assertEqual(metricas["total_descuentos_otorgados"], Decimal("50.00"))

    def test_endpoints_gerencia_en_vivo_y_bitacora(self):
        # 1. En Vivo
        resp_vivo = self.client.get("/api/gerencia/operacion-vivo/")
        self.assertEqual(resp_vivo.status_code, 200)
        self.assertIn("inicio_dia", resp_vivo.data)
        self.assertIsNotNone(resp_vivo.data["inicio_dia"])
        self.assertEqual(resp_vivo.data["inicio_dia"]["total_productos_skus"], 2)
        self.assertIn("ganancia_bruta_acumulada", resp_vivo.data)
        self.assertIn("resumen_dia", resp_vivo.data)

        # 2. Bitácora / Historial de cierres
        CierreDiario.objects.update_or_create(
            fecha=self.ayer,
            defaults={
                "concepto": f"Cierre {self.ayer:%Y-%m-%d}",
                "total": Decimal("500.00"),
                "ventas_totales_netas": Decimal("500.00"),
                "costo_de_lo_vendido": Decimal("350.00"),
                "ganancia_bruta": Decimal("150.00"),
                "margen_bruto_porcentaje": Decimal("30.00"),
                "total_descuentos_otorgados": Decimal("20.00"),
            },
        )
        CierreDiario.objects.create(
            fecha=self.hoy - timedelta(days=20),
            concepto="Cierre antiguo",
            total=Decimal("100.00"),
        )

        resp_7 = self.client.get("/api/libros/cierres/?dias=7")
        self.assertEqual(resp_7.status_code, 200)
        self.assertEqual(len(resp_7.data["cierres"]), 1)
        cierre_item = resp_7.data["cierres"][0]
        self.assertEqual(cierre_item["fecha"], self.ayer.isoformat())
        self.assertEqual(cierre_item["ganancia_bruta"], "150.00")
        self.assertEqual(cierre_item["margen_bruto_porcentaje"], "30.00")
        self.assertIsNone(cierre_item["inicio_dia"])

        resp_30 = self.client.get("/api/libros/cierres/?dias=30")
        self.assertEqual(resp_30.status_code, 200)
        self.assertEqual(len(resp_30.data["cierres"]), 2)
