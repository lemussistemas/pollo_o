from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.models import Existencia, KardexMovimiento, Movimiento, TipoKardex, TipoMovimiento, TipoUbicacion, Ubicacion
from clientes.models import Cliente, PuntoVenta, Zona
from distribucion.models import (
    Carga,
    CargaLinea,
    GastoDirectoRuta,
    Ruta,
    TipoGastoRuta,
    TipoVehiculo,
    Vehiculo,
)
from facturacion.models import (
    CanalFactura,
    EstadoFactura,
    Factura,
    FacturaLinea,
    NotaCredito,
    NotaCreditoLinea,
    TipoPrecioLinea,
    TurnoCaja,
)
from productos.models import Categoria, Producto, UnidadMedida

User = get_user_model()


class RentabilidadModulo18Tests(TestCase):
    def setUp(self):
        self.hoy = date(2026, 12, 16)
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia", "summary": "Gerencia", "description": "Gerencia"},
        )
        self.role_vendedor, _ = Role.objects.get_or_create(
            code=RoleCode.VENDEDOR,
            defaults={"name": "Vendedor", "summary": "Vendedor", "description": "Vendedor"},
        )

        self.gerente = User.objects.create_user(
            username="gerente_rent",
            password="pass1234",
            role=self.role_gerencia,
            first_name="Laura",
            last_name="Gerente",
        )
        self.vendedor1 = User.objects.create_user(
            username="vend_rent_1",
            password="pass1234",
            role=self.role_vendedor,
            first_name="Mario",
            last_name="Ruta",
        )
        self.vendedor2 = User.objects.create_user(
            username="vend_rent_2",
            password="pass1234",
            role=self.role_vendedor,
            first_name="Pedro",
            last_name="Norte",
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.gerente)

        self.zona_centro = Zona.objects.create(codigo="centro", nombre="Centro")
        self.zona_norte = Zona.objects.create(codigo="norte", nombre="Norte")

        self.bodega_frio = Ubicacion.objects.create(
            codigo="CF-TEST",
            nombre="Cuarto Frío Central",
            tipo=TipoUbicacion.CUARTO_FRIO,
        )
        self.bodega_seca = Ubicacion.objects.create(
            codigo="BS-TEST",
            nombre="Bodega Seca",
            tipo=TipoUbicacion.BODEGA_SECA,
        )

        self.pdv_sala = PuntoVenta.objects.create(code="sala_test", name="Sala de Ventas")
        self.pdv_ruta = PuntoVenta.objects.create(code="ruta_test", name="Ruta Foránea")

        self.ruta_ol, _ = Ruta.objects.get_or_create(codigo="olanchito", defaults={"nombre": "Olanchito"})
        self.ruta_va, _ = Ruta.objects.get_or_create(codigo="valle_arriba", defaults={"nombre": "Valle Arriba"})

        self.vehiculo1 = Vehiculo.objects.create(
            codigo="CAM-R1",
            nombre="Camión 1",
            tipo=TipoVehiculo.CAMION,
            ruta_predeterminada="olanchito",
            vendedor=self.vendedor1,
        )
        self.vehiculo2 = Vehiculo.objects.create(
            codigo="CAM-R2",
            nombre="Camión 2",
            tipo=TipoVehiculo.CAMION,
            ruta_predeterminada="valle_arriba",
            vendedor=self.vendedor2,
        )

        self.cat_pollo = Categoria.objects.create(nombre="Pollo Fresco")
        self.prod_pollo = Producto.objects.create(
            codigo="POL-01",
            nombre="Pollo Entero",
            categoria=self.cat_pollo,
            unidad=UnidadMedida.LIBRA,
            costo_promedio=Decimal("30.0000"),
            precio_base=Decimal("50.00"),
            bodega_asignada=self.bodega_frio,
        )
        self.prod_alitas = Producto.objects.create(
            codigo="POL-02",
            nombre="Alitas Frescas",
            categoria=self.cat_pollo,
            unidad=UnidadMedida.LIBRA,
            costo_promedio=Decimal("40.0000"),
            precio_base=Decimal("60.00"),
            bodega_asignada=self.bodega_seca,
        )

        self.ex_pollo = Existencia.objects.create(
            ubicacion=self.bodega_frio,
            producto=self.prod_pollo,
            lote="L1",
            cantidad=Decimal("500.000"),
            costo_unitario=Decimal("30.0000"),
        )
        self.ex_alitas = Existencia.objects.create(
            ubicacion=self.bodega_seca,
            producto=self.prod_alitas,
            lote="L2",
            cantidad=Decimal("500.000"),
            costo_unitario=Decimal("40.0000"),
        )

        self.carga1 = Carga.objects.create(
            vehiculo=self.vehiculo1,
            fecha=self.hoy,
            ruta_autorizada="olanchito",
        )
        self.carga_linea1 = CargaLinea.objects.create(
            carga=self.carga1,
            producto=self.prod_pollo,
            cantidad=Decimal("100.000"),
        )

        self.cliente_normal = Cliente.objects.create(
            nombre="Pulpería El Sol",
            zona="centro",
            ruta="olanchito",
            punto=self.pdv_sala,
            vendedor=self.vendedor1,
            categoria_precio=1,
        )
        self.cliente_especial = Cliente.objects.create(
            nombre="Comedor La Palma",
            zona="norte",
            ruta="olanchito",
            punto=self.pdv_ruta,
            vendedor=self.vendedor1,
            categoria_precio=4,
        )

        # Factura 1 (PDV Sala): 10 lb Pollo Entero @ L 50 (costo L 30) -> Venta 500, Costo 300, Margen 200
        self.fac1 = Factura.objects.create(
            punto=self.pdv_sala,
            cliente=self.cliente_normal,
            canal=CanalFactura.PDV,
            fecha=self.hoy,
            estado=EstadoFactura.VIGENTE,
            exenta=Decimal("500.00"),
            total_documento=Decimal("500.00"),
            creado_por=self.vendedor1,
        )
        self.fl1 = FacturaLinea.objects.create(
            factura=self.fac1,
            existencia_pos=self.ex_pollo,
            cantidad=Decimal("10.000"),
            codigo_articulo=self.prod_pollo.codigo,
            descripcion=self.prod_pollo.nombre,
            precio=Decimal("50.00"),
            precio_lista=Decimal("50.00"),
            precio_aplicado=Decimal("50.00"),
            descuento_total=Decimal("0.00"),
            tipo_precio=TipoPrecioLinea.LISTA,
            base_imponible=Decimal("500.00"),
            importe=Decimal("500.00"),
            costo_unitario=Decimal("30.0000"),
            costo_total=Decimal("300.00"),
        )

        # Factura 2 (Ruta): 10 lb Pollo Entero con precio especial L 45 (lista L 50, costo L 30)
        # Venta 450, Costo 300, Margen 150, Descuento especial 50
        self.fac2 = Factura.objects.create(
            punto=self.pdv_ruta,
            cliente=self.cliente_especial,
            vehiculo=self.vehiculo1,
            canal=CanalFactura.RUTA,
            fecha=self.hoy,
            estado=EstadoFactura.VIGENTE,
            exenta=Decimal("450.00"),
            total_documento=Decimal("450.00"),
            creado_por=self.vendedor1,
        )
        self.fl2 = FacturaLinea.objects.create(
            factura=self.fac2,
            carga_linea=self.carga_linea1,
            cantidad=Decimal("10.000"),
            codigo_articulo=self.prod_pollo.codigo,
            descripcion=self.prod_pollo.nombre,
            precio=Decimal("45.00"),
            precio_lista=Decimal("50.00"),
            precio_aplicado=Decimal("45.00"),
            descuento_unitario=Decimal("5.00"),
            descuento_total=Decimal("50.00"),
            tipo_precio=TipoPrecioLinea.ESPECIAL_CLIENTE,
            uso_precio_especial=True,
            base_imponible=Decimal("450.00"),
            importe=Decimal("450.00"),
            costo_unitario=Decimal("30.0000"),
            costo_total=Decimal("300.00"),
        )

        # Factura 3 (PDV Sala): 5 lb Alitas @ L 60 (costo L 40) -> Venta 300, Costo 200, Margen 100
        self.fac3 = Factura.objects.create(
            punto=self.pdv_sala,
            cliente=self.cliente_normal,
            canal=CanalFactura.PDV,
            fecha=self.hoy,
            estado=EstadoFactura.VIGENTE,
            exenta=Decimal("300.00"),
            total_documento=Decimal("300.00"),
            creado_por=self.vendedor2,
        )
        self.fl3 = FacturaLinea.objects.create(
            factura=self.fac3,
            existencia_pos=self.ex_alitas,
            cantidad=Decimal("5.000"),
            codigo_articulo=self.prod_alitas.codigo,
            descripcion=self.prod_alitas.nombre,
            precio=Decimal("60.00"),
            precio_lista=Decimal("60.00"),
            precio_aplicado=Decimal("60.00"),
            base_imponible=Decimal("300.00"),
            importe=Decimal("300.00"),
            costo_unitario=Decimal("40.0000"),
            costo_total=Decimal("200.00"),
        )

        turno_sala = TurnoCaja.objects.create(punto=self.pdv_sala, usuario_apertura=self.gerente)
        # Simular apertura nocturna (22:00 hora local = 04:00 UTC del día siguiente) para validar filtro UTC-6
        TurnoCaja.objects.filter(pk=turno_sala.pk).update(
            fecha_apertura=timezone.make_aware(timezone.datetime(2026, 12, 16, 22, 0, 0))
        )

    def test_gasto_directo_ruta_creacion_autoresolucion_y_liquidacion(self):
        # Crear vía API usando solo carga (auto-resuelve vehículo, vendedor y ruta_codigo)
        resp = self.client.post(
            "/api/distribucion/gastos-ruta/",
            {
                "carga": self.carga1.id,
                "fecha": self.hoy.isoformat(),
                "tipo": TipoGastoRuta.COMBUSTIBLE,
                "monto": "80.00",
                "comprobante_ref": "COMB-001",
                "observaciones": "Diésel salida mañana",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["vehiculo"], self.vehiculo1.id)
        self.assertEqual(resp.data["vendedor"], self.vendedor1.id)
        self.assertEqual(resp.data["ruta_codigo"], "olanchito")

        # Verificar integración en CargaLiquidarView (con gerente que tenga permiso o superuser/inventario)
        self.gerente.is_superuser = True
        self.gerente.save(update_fields=["is_superuser"])
        liq_resp = self.client.get(f"/api/distribucion/cargas/{self.carga1.id}/liquidar/")
        self.assertEqual(liq_resp.status_code, 200)
        self.assertEqual(liq_resp.data["gastos_directos_total"], "80.00")
        self.assertEqual(len(liq_resp.data["gastos_directos"]), 1)

        # Validación de monto negativo / cero debe fallar
        bad = self.client.post(
            "/api/distribucion/gastos-ruta/",
            {"vehiculo": self.vehiculo1.id, "tipo": "peaje", "monto": "0"},
            format="json",
        )
        self.assertEqual(bad.status_code, 400)

    def test_rentabilidad_por_dimension_y_resta_gastos_ruta(self):
        GastoDirectoRuta.objects.create(
            carga=self.carga1,
            fecha=self.hoy,
            tipo=TipoGastoRuta.COMBUSTIBLE,
            monto=Decimal("70.00"),
            registrado_por=self.gerente,
        )
        GastoDirectoRuta.objects.create(
            vehiculo=self.vehiculo1,
            fecha=self.hoy,
            tipo=TipoGastoRuta.HIELO,
            monto=Decimal("30.00"),
            registrado_por=self.gerente,
        )
        # Gasto en ruta valle_arriba sin ventas para verificar que aparece con margen operativo negativo
        GastoDirectoRuta.objects.create(
            vehiculo=self.vehiculo2,
            fecha=self.hoy,
            tipo=TipoGastoRuta.PEAJE,
            monto=Decimal("25.00"),
            registrado_por=self.gerente,
        )

        resp = self.client.get(
            "/api/rentabilidad/resumen/",
            {"desde": self.hoy.isoformat(), "hasta": self.hoy.isoformat()},
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        kpis = resp.data["kpis"]

        # Ventas Netas: 500 + 450 + 300 = 1250.00
        # Costo Ventas: 300 + 300 + 200 = 800.00
        # Margen Bruto: 450.00 (36.00%)
        # Gastos Directos: 70 + 30 + 25 = 125.00
        # Margen Operativo: 450 - 125 = 325.00 (26.00%)
        self.assertEqual(kpis["ventas_netas"], "1250.00")
        self.assertEqual(kpis["costo_ventas"], "800.00")
        self.assertEqual(kpis["margen_bruto"], "450.00")
        self.assertEqual(kpis["margen_bruto_porcentaje"], "36.00")
        self.assertEqual(kpis["gastos_directos_ruta"], "125.00")
        self.assertEqual(kpis["margen_operativo"], "325.00")
        self.assertEqual(kpis["descuentos_cedidos"], "50.00")
        self.assertEqual(kpis["descuentos_precio_especial"], "50.00")

        # Por Producto
        prods = {p["codigo"]: p for p in resp.data["por_producto"]}
        self.assertEqual(prods["POL-01"]["ventas_netas"], "950.00")
        self.assertEqual(prods["POL-01"]["costo_ventas"], "600.00")
        self.assertEqual(prods["POL-01"]["margen_bruto"], "350.00")
        self.assertEqual(prods["POL-01"]["descuentos_cedidos"], "50.00")
        self.assertEqual(prods["POL-02"]["margen_bruto"], "100.00")

        # Por Cliente (descontando precio especial)
        clis = {c["nombre"]: c for c in resp.data["por_cliente"]}
        self.assertEqual(clis["Comedor La Palma"]["venta_lista"], "500.00")
        self.assertEqual(clis["Comedor La Palma"]["descuento_precio_especial"], "50.00")
        self.assertEqual(clis["Comedor La Palma"]["ventas_netas"], "450.00")
        self.assertEqual(clis["Comedor La Palma"]["margen_bruto"], "150.00")

        # Por Ruta / Vendedor (margen bruto - gastos directos)
        # Todas las 3 facturas tienen cliente.ruta="olanchito" y vendedor1 (cliente_normal.vendedor=vendedor1) -> margen bruto 450.00
        rutas = {(r["ruta_codigo"], r["vendedor_id"]): r for r in resp.data["por_ruta"]}
        r_ol = rutas[("olanchito", self.vendedor1.id)]
        self.assertEqual(r_ol["margen_bruto"], "450.00")
        self.assertEqual(r_ol["gastos_directos"], "100.00")
        self.assertEqual(r_ol["margen_operativo"], "350.00")

        r_va = rutas[("valle_arriba", self.vendedor2.id)]
        self.assertEqual(r_va["margen_bruto"], "0.00")
        self.assertEqual(r_va["gastos_directos"], "25.00")
        self.assertEqual(r_va["margen_operativo"], "-25.00")

        # Por Punto de Venta
        pdvs = {p["codigo"]: p for p in resp.data["por_punto_venta"]}
        self.assertEqual(pdvs["sala_test"]["ventas_netas"], "800.00")
        self.assertEqual(pdvs["sala_test"]["margen_bruto"], "300.00")
        self.assertEqual(pdvs["sala_test"]["turnos_caja_count"], 1)
        self.assertEqual(pdvs["ruta_test"]["margen_bruto"], "150.00")

    def test_nota_credito_y_filtros(self):
        # Nota de crédito por 2 lb de Pollo Entero en fac1 (L 100 venta, L 60 costo -> -40 margen)
        nc = NotaCredito.objects.create(
            factura=self.fac1,
            fecha=self.hoy,
            motivo="Devolución parcial",
            total=Decimal("100.00"),
            creado_por=self.gerente,
        )
        NotaCreditoLinea.objects.create(
            nota=nc,
            factura_linea=self.fl1,
            cantidad=Decimal("2.000"),
            importe=Decimal("100.00"),
            costo_unitario=Decimal("30.0000"),
            costo_total=Decimal("60.00"),
        )

        resp = self.client.get(
            "/api/rentabilidad/por-producto/",
            {"mes": "2026-12", "zona": "centro", "bodega": str(self.bodega_frio.id)},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["resultados"]), 1)
        pollo = resp.data["resultados"][0]
        # Solo fac1 coincide con zona=centro y bodega_frio: 8 lb netas, L 400 venta, L 240 costo -> L 160 margen
        self.assertEqual(pollo["unidades_vendidas"], "8.000")
        self.assertEqual(pollo["ventas_netas"], "400.00")
        self.assertEqual(pollo["costo_ventas"], "240.00")
        self.assertEqual(pollo["margen_bruto"], "160.00")

    def test_impacto_mermas_por_producto_y_bodega_sin_doble_conteo(self):
        dt = timezone.make_aware(timezone.datetime(2026, 12, 16, 11, 0, 0))
        # Movimiento en bodega_frio + su Kardex correspondiente (mismo doc/tupla -> NO debe duplicarse)
        mov1 = Movimiento.objects.create(
            ubicacion=self.bodega_frio,
            tipo=TipoMovimiento.SALIDA_DANADO,
            producto=self.prod_pollo,
            cantidad=Decimal("3.000"),
            costo_unitario=Decimal("30.0000"),
            costo_total=Decimal("90.00"),
            nota="Pollo golpeado",
            creado_por=self.gerente,
        )
        Movimiento.objects.filter(pk=mov1.pk).update(creado_en=dt)
        KardexMovimiento.objects.create(
            fecha=dt,
            producto=self.prod_pollo,
            ubicacion=self.bodega_frio,
            documento=f"MOV-{mov1.id}",
            tipo_movimiento=TipoKardex.MERMA,
            salida_cantidad=Decimal("3.000"),
            salida_costo_unitario=Decimal("30.0000"),
            salida_costo_total=Decimal("90.00"),
            nota="Pollo golpeado",
        )

        # Merma directa en bodega_seca sin Kardex (Movimiento SALIDA_DANADO puro)
        mov2 = Movimiento.objects.create(
            ubicacion=self.bodega_seca,
            tipo=TipoMovimiento.SALIDA_DANADO,
            producto=self.prod_alitas,
            cantidad=Decimal("1.000"),
            costo_unitario=Decimal("45.0000"),
            costo_total=Decimal("45.00"),
            nota="Empaque roto",
            creado_por=self.gerente,
        )
        Movimiento.objects.filter(pk=mov2.pk).update(creado_en=dt)

        resp = self.client.get(
            "/api/rentabilidad/impacto-mermas/",
            {"desde": self.hoy.isoformat(), "hasta": self.hoy.isoformat()},
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        imp = resp.data["impacto_mermas"]
        res = imp["resumen"]

        # Utilidad bruta total = 450.00; Merma total = 90 + 45 = 135.00
        # % perdido = 135 / 450 * 100 = 30.00%
        # Utilidad post-mermas = 450 - 135 = 315.00
        self.assertEqual(res["utilidad_bruta_total"], "450.00")
        self.assertEqual(res["costo_total_mermas"], "135.00")
        self.assertEqual(res["porcentaje_utilidad_perdida"], "30.00")
        self.assertEqual(res["utilidad_bruta_post_mermas"], "315.00")
        self.assertEqual(res["movimientos_count"], 2)

        por_bod = {b["ubicacion_nombre"]: b for b in imp["por_bodega"]}
        self.assertEqual(por_bod["Cuarto Frío Central"]["costo_merma"], "90.00")
        self.assertEqual(por_bod["Cuarto Frío Central"]["pct_utilidad_total_perdida"], "20.00")
        self.assertEqual(por_bod["Bodega Seca"]["costo_merma"], "45.00")
        self.assertEqual(por_bod["Bodega Seca"]["pct_utilidad_total_perdida"], "10.00")

        por_prod = {p["codigo"]: p for p in imp["por_producto"]}
        self.assertEqual(por_prod["POL-01"]["costo_merma"], "90.00")
        self.assertEqual(por_prod["POL-02"]["costo_merma"], "45.00")
        self.assertEqual(por_prod["POL-02"]["pct_utilidad_producto_perdida"], "45.00")

    def test_vendedor_sin_permiso_finanzas_no_accede_a_rentabilidad(self):
        vendedor_client = APIClient()
        vendedor_client.force_authenticate(user=self.vendedor1)
        resp = vendedor_client.get("/api/rentabilidad/resumen/")
        self.assertEqual(resp.status_code, 403)
