from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccessLevel, Permission, Role, RoleCode, RolePermission
from clientes.models import Cliente, PuntoVenta, Zona
from distribucion.models import (
    Carga,
    CargaLinea,
    ConfiguracionRutaVendedor,
    EstadoCarga,
    Retorno,
    RetornoLinea,
    TipoVehiculo,
    Vehiculo,
)
from facturacion.models import CanalFactura, EstadoFactura, Factura, FacturaLinea
from productos.models import Categoria, Producto, UnidadMedida

User = get_user_model()


class RutasInteligentesTests(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()

        self.perm_ruta, _ = Permission.objects.get_or_create(
            code="facturacion.ruta",
            defaults={"module": "facturacion", "name": "Facturar en ruta"},
        )
        self.perm_clientes_ver, _ = Permission.objects.get_or_create(
            code="clientes.ver",
            defaults={"module": "clientes", "name": "Ver clientes"},
        )
        self.perm_rep_op, _ = Permission.objects.get_or_create(
            code="reportes.operacion",
            defaults={"module": "reportes", "name": "Reportes operación"},
        )

        self.role_vendedor, _ = Role.objects.get_or_create(
            code=RoleCode.VENDEDOR,
            defaults={"name": "Vendedor", "summary": "Vendedor", "description": "Vendedor"},
        )
        RolePermission.objects.update_or_create(
            role=self.role_vendedor,
            permission=self.perm_ruta,
            defaults={"level": AccessLevel.OWN},
        )
        RolePermission.objects.update_or_create(
            role=self.role_vendedor,
            permission=self.perm_clientes_ver,
            defaults={"level": AccessLevel.OWN},
        )

        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia", "summary": "Gerencia", "description": "Gerencia"},
        )
        RolePermission.objects.update_or_create(
            role=self.role_gerencia,
            permission=self.perm_rep_op,
            defaults={"level": AccessLevel.FULL},
        )

        self.vendedor = User.objects.create_user(
            username="vendedor_ruta_test",
            password="Password123!",
            first_name="Carlos",
            last_name="Ruta",
            role=self.role_vendedor,
        )
        self.gerente = User.objects.create_user(
            username="gerente_ruta_test",
            password="Password123!",
            first_name="Ana",
            last_name="Gerente",
            role=self.role_gerencia,
        )

        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="ruta_foranea",
            defaults={"name": "Ruta foránea", "activo": True},
        )
        self.zona_mayo, _ = Zona.objects.get_or_create(
            codigo="24_de_mayo",
            defaults={"nombre": "24 de Mayo", "activa": True},
        )
        self.zona_tierra, _ = Zona.objects.get_or_create(
            codigo="tierra_blanca",
            defaults={"nombre": "Tierra Blanca", "activa": True},
        )

        self.vehiculo = Vehiculo.objects.create(
            codigo="CAM-TEST-01",
            nombre="Camión Test 1",
            tipo=TipoVehiculo.CAMION,
            vendedor=self.vendedor,
            activo=True,
        )

        self.categoria = Categoria.objects.create(nombre="Avícola Test")
        self.producto = Producto.objects.create(
            codigo="0001",
            nombre="Pollo Entero",
            categoria=self.categoria,
            unidad=UnidadMedida.LIBRA,
            precio_base=Decimal("50.00"),
            activo=True,
        )

        self.cli_top = Cliente.objects.create(
            nombre="Pulpería El Rey",
            telefono="99001101",
            zona="24_de_mayo",
            ruta="olanchito",
            punto=self.punto,
            vendedor=self.vendedor,
            activo=True,
        )
        self.cli_medio = Cliente.objects.create(
            nombre="Mercadito La Esperanza",
            telefono="99001102",
            zona="24_de_mayo",
            ruta="olanchito",
            punto=self.punto,
            vendedor=self.vendedor,
            activo=True,
        )
        self.cli_viejo = Cliente.objects.create(
            nombre="Tienda Antigua",
            telefono="99001103",
            zona="24_de_mayo",
            ruta="olanchito",
            punto=self.punto,
            vendedor=self.vendedor,
            activo=True,
        )
        self.cli_otra_zona = Cliente.objects.create(
            nombre="Bodega Tierra Blanca",
            telefono="99001104",
            zona="tierra_blanca",
            ruta="olanchito",
            punto=self.punto,
            vendedor=self.vendedor,
            activo=True,
        )

    def _crear_factura(self, cliente, fecha, carga_linea, cantidad, precio, descuento_total=Decimal("0.00")):
        importe = (Decimal(cantidad) * Decimal(precio) - Decimal(descuento_total)).quantize(Decimal("0.01"))
        fac = Factura.objects.create(
            punto=self.punto,
            cliente=cliente,
            vehiculo=self.vehiculo,
            canal=CanalFactura.RUTA,
            fecha=fecha,
            estado=EstadoFactura.VIGENTE,
            descuento=descuento_total,
            total_documento=importe,
            creado_por=self.vendedor,
        )
        FacturaLinea.objects.create(
            factura=fac,
            carga_linea=carga_linea,
            cantidad=Decimal(cantidad),
            precio=Decimal(precio),
            precio_lista=Decimal(precio),
            precio_aplicado=Decimal(precio),
            descuento_total=Decimal(descuento_total),
            importe=importe,
        )
        return fac

    def test_configuracion_ruta_por_zona_web_y_movil(self):
        client = APIClient()
        client.force_authenticate(user=self.vendedor)

        res_put = client.put(
            "/api/distribucion/mi-ruta/",
            {"zona_codigo": "24_de_mayo", "dias_ventana": 30},
            format="json",
        )
        self.assertEqual(res_put.status_code, 200, res_put.data)
        self.assertEqual(res_put.data["zona_codigo"], "24_de_mayo")
        self.assertEqual(res_put.data["dias_ventana"], 30)

        cfg = ConfiguracionRutaVendedor.objects.get(vendedor=self.vendedor)
        self.assertEqual(cfg.zona_codigo, "24_de_mayo")
        self.assertEqual(cfg.dias_ventana, 30)

        res_mobile = client.patch(
            "/api/mobile/v1/route/config/",
            {"zona_codigo": "tierra_blanca", "dias_ventana": 60},
            format="json",
        )
        self.assertEqual(res_mobile.status_code, 200, res_mobile.data)
        self.assertEqual(res_mobile.data["zona_codigo"], "tierra_blanca")
        self.assertEqual(res_mobile.data["dias_ventana"], 60)

        res_invalid = client.put(
            "/api/mobile/v1/route/config/",
            {"zona_codigo": "zona_inexistente"},
            format="json",
        )
        self.assertEqual(res_invalid.status_code, 400)

    def test_priorizacion_clientes_por_volumen_y_monto_web_y_movil(self):
        ConfiguracionRutaVendedor.objects.create(
            vendedor=self.vendedor,
            zona_codigo="24_de_mayo",
            dias_ventana=45,
        )
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=self.hoy - timedelta(days=5),
            estado=EstadoCarga.EN_RUTA,
            zona_codigo="24_de_mayo",
        )
        cl = CargaLinea.objects.create(carga=carga, producto=self.producto, cantidad=Decimal("500.000"))

        # cli_top: 2 compras en últimos 15 días -> total 4000 (prom 2000)
        self._crear_factura(self.cli_top, self.hoy - timedelta(days=10), cl, "40", "50.00")
        self._crear_factura(self.cli_top, self.hoy - timedelta(days=3), cl, "40", "50.00")
        # cli_medio: 1 compra en últimos 15 días -> total 1000 (prom 1000)
        self._crear_factura(self.cli_medio, self.hoy - timedelta(days=8), cl, "20", "50.00")
        # cli_viejo: compra hace 75 días (fuera de ventana 45 días) -> no debe sumar
        self._crear_factura(self.cli_viejo, self.hoy - timedelta(days=75), cl, "200", "50.00")

        client = APIClient()
        client.force_authenticate(user=self.vendedor)

        # 1. Endpoint Web /api/facturacion/ruta/
        res_web = client.get(f"/api/facturacion/ruta/?vehiculo={self.vehiculo.id}")
        self.assertEqual(res_web.status_code, 200, res_web.data)
        self.assertEqual(res_web.data["zona_activa"], "24_de_mayo")
        clientes_web = res_web.data["clientes"]
        # Solo los 3 clientes de 24_de_mayo (excluye tierra_blanca)
        self.assertEqual([c["id"] for c in clientes_web], [self.cli_top.id, self.cli_medio.id, self.cli_viejo.id])
        self.assertTrue(clientes_web[0]["es_top_cliente"])
        self.assertEqual(clientes_web[0]["etiqueta_prioridad"], "Top cliente")
        self.assertEqual(clientes_web[0]["monto_promedio"], "2000.00")
        self.assertEqual(clientes_web[2]["monto_ultimos_dias"], "0.00")

        # 2. Endpoint Móvil /api/mobile/v1/customers/?usar_zona_configurada=1
        res_mob = client.get("/api/mobile/v1/customers/?usar_zona_configurada=1")
        self.assertEqual(res_mob.status_code, 200, res_mob.data)
        self.assertEqual(res_mob.data["zona_configurada"], "24_de_mayo")
        results_mob = res_mob.data["results"]
        self.assertEqual([c["id"] for c in results_mob], [self.cli_top.id, self.cli_medio.id, self.cli_viejo.id])
        self.assertTrue(results_mob[0]["es_top_cliente"])
        self.assertEqual(results_mob[0]["etiqueta_prioridad"], "Top cliente")
        self.assertEqual(results_mob[0]["monto_promedio"], "2000.00")

    def test_analisis_historial_rutas_detecta_desviaciones(self):
        # 2 jornadas históricas normales en zona 24_de_mayo
        for idx, days_ago in enumerate([14, 7]):
            c_hist = Carga.objects.create(
                vehiculo=self.vehiculo,
                fecha=self.hoy - timedelta(days=days_ago),
                estado=EstadoCarga.CERRADA,
                zona_codigo="24_de_mayo",
            )
            cl_hist = CargaLinea.objects.create(carga=c_hist, producto=self.producto, cantidad=Decimal("50.000"))
            # Ambos clientes frecuentes compran 20 lb cada uno -> 40 lb total, ticket prom = 1000
            self._crear_factura(self.cli_top, c_hist.fecha, cl_hist, "20", "50.00")
            self._crear_factura(self.cli_medio, c_hist.fecha, cl_hist, "20", "50.00")
            ret = Retorno.objects.create(carga=c_hist)
            RetornoLinea.objects.create(
                retorno=ret,
                linea=cl_hist,
                regresado=Decimal("10.000"),
                danado=Decimal("0.000"),
            )

        # Jornada de hoy: diferente!
        # - cli_medio NO compró (cliente frecuente omitido)
        # - cli_top solo compró 10 lb (volumen total 10 vs 40 = -75%, ticket < promedio)
        # - Se otorgó 20% de descuento (descuento_total = 100 sobre 500 bruto)
        # - Retornó 40 de 50 lb (80% retorno vs 20% histórico)
        c_hoy = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=self.hoy,
            estado=EstadoCarga.CERRADA,
            zona_codigo="24_de_mayo",
        )
        cl_hoy = CargaLinea.objects.create(carga=c_hoy, producto=self.producto, cantidad=Decimal("50.000"))
        self._crear_factura(self.cli_top, self.hoy, cl_hoy, "10", "50.00", descuento_total=Decimal("100.00"))
        ret_hoy = Retorno.objects.create(carga=c_hoy)
        RetornoLinea.objects.create(
            retorno=ret_hoy,
            linea=cl_hoy,
            regresado=Decimal("35.000"),
            danado=Decimal("5.000"),
        )

        # Vendedor no puede ver análisis de gerencia
        client_vend = APIClient()
        client_vend.force_authenticate(user=self.vendedor)
        res_forbidden = client_vend.get("/api/distribucion/rutas/analisis/")
        self.assertEqual(res_forbidden.status_code, 403)

        # Gerencia sí puede y debe ver los hallazgos
        client_ger = APIClient()
        client_ger.force_authenticate(user=self.gerente)
        res = client_ger.get("/api/distribucion/rutas/analisis/?zona=24_de_mayo")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["resumen_global"]["total_jornadas"], 3)

        jornada_hoy = next(j for j in res.data["jornadas"] if j["carga_id"] == c_hoy.id)
        self.assertTrue(jornada_hoy["es_diferente"])
        tipos = {h["tipo"] for h in jornada_hoy["hallazgos"]}
        self.assertIn("clientes_omitidos", tipos)
        self.assertIn("volumen_variacion", tipos)
        self.assertIn("ticket_variacion", tipos)
        self.assertIn("exceso_descuentos", tipos)
        self.assertIn("exceso_devoluciones", tipos)

        omitidos_card = next(h for h in jornada_hoy["hallazgos"] if h["tipo"] == "clientes_omitidos")
        self.assertEqual([c["id"] for c in omitidos_card["clientes"]], [self.cli_medio.id])
