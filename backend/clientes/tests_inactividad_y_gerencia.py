from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from accounts.seed import seed as seed_accounts
from clientes.inactividad import asegurar_evaluacion_inactividad_al_dia, evaluar_inactividad_clientes
from clientes.models import (
    Cliente,
    ClienteHistorial,
    InactividadEjecucionDiaria,
    PuntoVenta,
    RutaCliente,
    TipoHistorialCliente,
    ZonaCliente,
)
from facturacion.models import EstadoFactura, Factura, FacturaLinea
from productos.models import PrecioCliente, PrecioEspecialCliente, Producto, TipoImpuesto, UnidadMedida

User = get_user_model()


class ClientesInactividadYGerenciaTests(TestCase):
    def setUp(self):
        seed_accounts()
        self.role_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        self.role_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)
        self.gerente = User.objects.create_user(
            username="gerente_test",
            password="x",
            first_name="Ana",
            last_name="Gerente",
            role=self.role_gerencia,
            is_active=True,
        )
        self.vendedor1 = User.objects.create_user(
            username="vend_test_1",
            password="x",
            first_name="Carlos",
            last_name="Ruta",
            role=self.role_vendedor,
            is_active=True,
        )
        self.vendedor2 = User.objects.create_user(
            username="vend_test_2",
            password="x",
            first_name="Luis",
            last_name="Ruta",
            role=self.role_vendedor,
            is_active=True,
        )
        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="olanchito",
            defaults={"name": "Olanchito", "sort_order": 1, "activo": True},
        )
        self.producto = Producto.objects.create(
            codigo="POLLO-01",
            nombre="Pollo Entero",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("45.00"),
            precio_minimo=Decimal("38.00"),
            activo=True,
        )

    def test_regla_inactividad_30_dias_desactiva_descuentos_y_regresa_cat_1(self):
        hoy = timezone.localdate()

        # 1. Cliente inactivo (> 30 días sin compras), Cat 3, con PrecioEspecialCliente y PrecioCliente
        cli_inactivo = Cliente.objects.create(
            nombre="Cliente Inactivo Viejo",
            telefono="9900-1111",
            zona=ZonaCliente.VEINTICUATRO_DE_MAYO,
            ruta=RutaCliente.OLANCHITO,
            punto=self.punto,
            vendedor=self.vendedor1,
            categoria_precio=3,
        )
        Factura.objects.create(
            punto=self.punto,
            cliente=cli_inactivo,
            fecha=hoy - timedelta(days=40),
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("500.00"),
        )
        especial = PrecioEspecialCliente.objects.create(
            cliente=cli_inactivo,
            producto=self.producto,
            precio_especial=Decimal("40.00"),
            activo=True,
        )
        PrecioCliente.objects.create(
            cliente=cli_inactivo,
            producto=self.producto,
            precio=Decimal("41.00"),
        )

        # 2. Cliente activo (compra hace 10 días), Cat 4, con PrecioEspecialCliente
        cli_activo = Cliente.objects.create(
            nombre="Cliente Activo Reciente",
            telefono="9900-2222",
            zona=ZonaCliente.TIERRA_BLANCA,
            ruta=RutaCliente.VALLE_ARRIBA,
            punto=self.punto,
            vendedor=self.vendedor2,
            categoria_precio=4,
        )
        Factura.objects.create(
            punto=self.punto,
            cliente=cli_activo,
            fecha=hoy - timedelta(days=10),
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("800.00"),
        )
        especial_activo = PrecioEspecialCliente.objects.create(
            cliente=cli_activo,
            producto=self.producto,
            precio_especial=Decimal("39.00"),
            activo=True,
        )

        # 3. Cliente nuevo (creado hoy, sin compras aún, Cat 2) -> NO debe degradarse
        cli_nuevo = Cliente.objects.create(
            nombre="Cliente Nuevo Hoy",
            telefono="9900-3333",
            zona=ZonaCliente.VEINTICUATRO_DE_MAYO,
            ruta=RutaCliente.OLANCHITO,
            punto=self.punto,
            vendedor=self.vendedor1,
            categoria_precio=2,
        )

        # Ejecutar dry-run primero
        dry = evaluar_inactividad_clientes(dias=30, dry_run=True)
        self.assertEqual(dry["afectados_count"], 1)
        cli_inactivo.refresh_from_db()
        self.assertEqual(cli_inactivo.categoria_precio, 3)

        # Ejecutar comando real
        call_command("evaluar_inactividad_clientes", dias=30)

        cli_inactivo.refresh_from_db()
        especial.refresh_from_db()
        self.assertEqual(cli_inactivo.categoria_precio, 1)
        self.assertFalse(especial.activo)
        self.assertFalse(PrecioCliente.objects.filter(cliente=cli_inactivo).exists())

        historial = ClienteHistorial.objects.filter(
            cliente=cli_inactivo,
            tipo=TipoHistorialCliente.INACTIVIDAD,
        ).first()
        self.assertIsNotNone(historial)
        self.assertEqual(historial.motivo, "Inactividad > 1 mes")
        self.assertEqual(historial.categoria_anterior, 3)
        self.assertEqual(historial.categoria_nueva, 1)
        self.assertTrue(historial.notificado_gerencia)

        # Cliente activo y cliente nuevo intactos
        cli_activo.refresh_from_db()
        especial_activo.refresh_from_db()
        cli_nuevo.refresh_from_db()
        self.assertEqual(cli_activo.categoria_precio, 4)
        self.assertTrue(especial_activo.activo)
        self.assertEqual(cli_nuevo.categoria_precio, 2)

        # Verificar notificación en resumen de Gerencia (/api/gerencia/operacion-vivo/)
        client = APIClient()
        client.force_authenticate(user=self.gerente)
        InactividadEjecucionDiaria.objects.get_or_create(fecha=hoy)
        resp = client.get("/api/gerencia/operacion-vivo/")
        self.assertEqual(resp.status_code, 200)
        alert_ids = [a["id"] for a in resp.data["alertas_operativas"]]
        self.assertIn("clientes_inactividad_1_mes", alert_ids)
        self.assertEqual(len(resp.data["clientes_inactividad_recientes"]), 1)
        self.assertEqual(resp.data["clientes_inactividad_recientes"][0]["motivo"], "Inactividad > 1 mes")

    def test_validacion_programada_diaria_corre_una_vez_al_dia(self):
        hoy = timezone.localdate()
        res1 = asegurar_evaluacion_inactividad_al_dia(usuario=self.gerente)
        self.assertIsNotNone(res1)
        self.assertTrue(InactividadEjecucionDiaria.objects.filter(fecha=hoy).exists())
        res2 = asegurar_evaluacion_inactividad_al_dia(usuario=self.gerente)
        self.assertIsNone(res2)

    def test_panel_clientes_gerencia_filtros_mensuales_y_kpis(self):
        hoy = timezone.localdate()
        mes_actual = hoy.month
        anio_actual = hoy.year
        mes_anterior_fecha = hoy.replace(day=1) - timedelta(days=5)

        c1 = Cliente.objects.create(
            nombre="Alpha Tienda",
            telefono="9911-0001",
            zona=ZonaCliente.VEINTICUATRO_DE_MAYO,
            ruta=RutaCliente.OLANCHITO,
            punto=self.punto,
            vendedor=self.vendedor1,
            categoria_precio=2,
        )
        c2 = Cliente.objects.create(
            nombre="Beta Comedor",
            telefono="9911-0002",
            zona=ZonaCliente.TIERRA_BLANCA,
            ruta=RutaCliente.VALLE_ARRIBA,
            punto=self.punto,
            vendedor=self.vendedor2,
            categoria_precio=3,
        )
        c3 = Cliente.objects.create(
            nombre="Gamma Inactivo Mes",
            telefono="9911-0003",
            zona=ZonaCliente.VEINTICUATRO_DE_MAYO,
            ruta=RutaCliente.OLANCHITO,
            punto=self.punto,
            vendedor=self.vendedor1,
            categoria_precio=1,
        )

        # 2 facturas en mes actual para c1
        Factura.objects.create(
            punto=self.punto,
            cliente=c1,
            fecha=hoy,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("1000.00"),
            descuento=Decimal("50.00"),
        )
        Factura.objects.create(
            punto=self.punto,
            cliente=c1,
            fecha=hoy,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("500.00"),
        )

        # 1 factura en mes actual para c2
        Factura.objects.create(
            punto=self.punto,
            cliente=c2,
            fecha=hoy,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("700.00"),
        )

        # 1 factura en mes anterior para c3 (inactivo en mes actual)
        Factura.objects.create(
            punto=self.punto,
            cliente=c3,
            fecha=mes_anterior_fecha,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("300.00"),
        )

        client = APIClient()
        client.force_authenticate(user=self.gerente)

        # Sin filtros extra: mes actual -> 2 activos (c1, c2), 1 inactivo (c3)
        resp = client.get("/api/gerencia/clientes/", {"mes": mes_actual, "anio": anio_actual})
        self.assertEqual(resp.status_code, 200)
        kpis = resp.data["kpis"]
        self.assertEqual(kpis["total_clientes"], 3)
        self.assertEqual(kpis["clientes_activos_mes"], 2)
        self.assertEqual(kpis["clientes_inactivos_mes"], 1)
        self.assertEqual(kpis["monto_total_mes"], "2200.00")
        self.assertEqual(kpis["descuentos_otorgados_mes"], "50.00")
        self.assertEqual(kpis["total_compras_mes"], 3)

        # Filtro por zona 24_de_mayo -> c1 (activo) y c3 (inactivo)
        resp_zona = client.get(
            "/api/gerencia/clientes/",
            {"mes": mes_actual, "anio": anio_actual, "zona": ZonaCliente.VEINTICUATRO_DE_MAYO},
        )
        self.assertEqual(resp_zona.status_code, 200)
        self.assertEqual(resp_zona.data["kpis"]["total_clientes"], 2)
        self.assertEqual(resp_zona.data["kpis"]["clientes_activos_mes"], 1)
        self.assertEqual(resp_zona.data["kpis"]["clientes_inactivos_mes"], 1)
        self.assertEqual(resp_zona.data["kpis"]["monto_total_mes"], "1500.00")

        # Filtro por vendedor2 -> solo c2
        resp_vend = client.get(
            "/api/gerencia/clientes/",
            {"mes": mes_actual, "anio": anio_actual, "vendedor_id": self.vendedor2.id},
        )
        self.assertEqual(resp_vend.status_code, 200)
        self.assertEqual(resp_vend.data["kpis"]["total_clientes"], 1)
        self.assertEqual(resp_vend.data["clientes"][0]["nombre"], "Beta Comedor")

        # Filtro por categoría 2 -> solo c1
        resp_cat = client.get(
            "/api/gerencia/clientes/",
            {"mes": mes_actual, "anio": anio_actual, "categoria": "2"},
        )
        self.assertEqual(resp_cat.status_code, 200)
        self.assertEqual(resp_cat.data["kpis"]["total_clientes"], 1)
        self.assertEqual(resp_cat.data["clientes"][0]["categoria_label"], "Cat 2")

    def test_gps_web_movil_y_mapa_clientes(self):
        client_vend = APIClient()
        client_vend.force_authenticate(user=self.vendedor1)

        # Crear cliente desde endpoint móvil con coordenadas GPS
        resp_mob = client_vend.post(
            "/api/mobile/v1/customers/",
            {
                "nombre": "Cliente GPS Móvil",
                "telefono": "9988-7766",
                "zona": ZonaCliente.VEINTICUATRO_DE_MAYO,
                "ruta": RutaCliente.OLANCHITO,
                "direccion": "Centro Olanchito",
                "latitud": "15.481234",
                "longitud": "-86.571234",
            },
            format="json",
        )
        self.assertEqual(resp_mob.status_code, 201, resp_mob.data)
        self.assertEqual(resp_mob.data["cliente"]["latitud"], "15.481234")
        self.assertEqual(resp_mob.data["cliente"]["longitud"], "-86.571234")
        cli_id = resp_mob.data["cliente"]["id"]

        # Actualizar coordenadas desde endpoint móvil PATCH
        resp_patch = client_vend.patch(
            f"/api/mobile/v1/customers/{cli_id}/",
            {"latitud": "15.490000", "longitud": "-86.580000"},
            format="json",
        )
        self.assertEqual(resp_patch.status_code, 200)
        self.assertEqual(resp_patch.data["cliente"]["latitud"], "15.490000")

        # Consultar mapa de clientes con filtros
        client_ger = APIClient()
        client_ger.force_authenticate(user=self.gerente)
        resp_mapa = client_ger.get(
            "/api/clientes/mapa/",
            {"zona": ZonaCliente.VEINTICUATRO_DE_MAYO, "vendedor_id": self.vendedor1.id},
        )
        self.assertEqual(resp_mapa.status_code, 200)
        self.assertEqual(resp_mapa.data["con_gps"], 1)
        pin = resp_mapa.data["results"][0]
        self.assertEqual(pin["nombre"], "Cliente GPS Móvil")
        self.assertAlmostEqual(pin["latitud"], 15.49, places=4)
        self.assertAlmostEqual(pin["longitud"], -86.58, places=4)
