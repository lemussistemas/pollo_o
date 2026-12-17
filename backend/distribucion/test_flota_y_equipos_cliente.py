from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from accounts.seed import seed
from clientes.models import AsignacionEquipo, Cliente, PuntoVenta, TomaFisica
from distribucion.models import Carga, TipoVehiculo, Vehiculo

User = get_user_model()


class FlotaYEquiposClienteTests(TestCase):
    def setUp(self):
        seed()
        self.hoy = timezone.localdate()
        self.role_admin, _ = Role.objects.get_or_create(
            code=RoleCode.ADMIN,
            defaults={"name": "Administrador", "summary": "Admin", "description": "Admin"},
        )
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia", "summary": "Gerencia", "description": "Gerencia"},
        )
        self.role_vendedor, _ = Role.objects.get_or_create(
            code=RoleCode.VENDEDOR,
            defaults={"name": "Vendedor", "summary": "Vendedor", "description": "Vendedor"},
        )
        self.role_bodega, _ = Role.objects.get_or_create(
            code=RoleCode.INVENTARIO,
            defaults={"name": "Inventario", "summary": "Inventario", "description": "Inventario"},
        )

        self.admin_user = User.objects.create_user(
            username="admin_test_flota", password="pass1234", role=self.role_admin
        )
        self.gerencia_user = User.objects.create_user(
            username="gerencia_test_flota", password="pass1234", role=self.role_gerencia
        )
        self.vendedor_user = User.objects.create_user(
            username="vendedor_test_flota", password="pass1234", role=self.role_vendedor
        )
        self.bodega_user = User.objects.create_user(
            username="bodega_test_flota", password="pass1234", role=self.role_bodega
        )

        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="pdv_1",
            defaults={"name": "Sala de Ventas 1", "activo": True},
        )
        self.client = APIClient()

    def test_alta_cliente_sin_equipo_flujo_normal(self):
        self.client.force_authenticate(user=self.gerencia_user)
        res = self.client.post(
            "/api/clientes/",
            {
                "nombre": "Pulpería La Esperanza",
                "telefono": "9988-1122",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": self.punto.id,
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        cliente = Cliente.objects.get(pk=res.data["id"])
        self.assertEqual(cliente.equipos_asignados.count(), 0)
        self.assertEqual(res.data["equipos_asignados"], [])

    def test_alta_cliente_con_equipo_asignado_nuevo_y_perfil(self):
        self.client.force_authenticate(user=self.gerencia_user)
        res = self.client.post(
            "/api/clientes/",
            {
                "nombre": "Comedor El Buen Gusto",
                "telefono": "9911-2233",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": self.punto.id,
                "equipo_asignado": {
                    "tipo": "congelador",
                    "descripcion": "Congelador Horizontal 15p",
                    "serie": "SN-9001",
                    "sku": "EQ-TEST-9001",
                    "toma": TomaFisica.CONFIRMADO,
                    "latitud": "15.481200",
                    "longitud": "-86.571200",
                },
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        cliente_id = res.data["id"]
        self.assertEqual(len(res.data["equipos_asignados"]), 1)
        self.assertEqual(res.data["equipos_asignados"][0]["sku"], "EQ-TEST-9001")

        # Verificar que aparece en /api/equipo/ con cliente_id y cliente_resumen
        eq_res = self.client.get("/api/equipo/")
        self.assertEqual(eq_res.status_code, 200)
        grupos = eq_res.data["grupos"]
        grupo = next((g for g in grupos if g["cliente_id"] == cliente_id), None)
        self.assertIsNotNone(grupo)
        self.assertEqual(grupo["cliente_resumen"]["nombre"], "Comedor El Buen Gusto")
        self.assertEqual(grupo["equipos"][0]["cliente_id"], cliente_id)

        # Verificar perfil del cliente
        perfil_res = self.client.get(f"/api/clientes/{cliente_id}/perfil/")
        self.assertEqual(perfil_res.status_code, 200)
        self.assertEqual(perfil_res.data["nombre"], "Comedor El Buen Gusto")
        self.assertEqual(len(perfil_res.data["equipos_asignados"]), 1)
        self.assertIn("saldo_pendiente", perfil_res.data)

    def test_asignar_equipo_existente_y_ubicacion_interna_sin_cliente_id(self):
        self.client.force_authenticate(user=self.gerencia_user)
        libre = AsignacionEquipo.objects.create(
            sku="EQ-LIBRE-01",
            serie="SER-LIBRE-01",
            descripcion="Vitrina disponible",
            nombre="Vitrina disponible",
            tipo="vitrina",
            cliente_final="",
        )
        AsignacionEquipo.objects.create(
            sku="EQ-INTERNO-01",
            serie="SER-INT-01",
            descripcion="Congelador Sala de Ventas",
            nombre="Congelador Sala de Ventas",
            tipo="congelador",
            cliente_final="Sala de ventas",
        )

        res = self.client.post(
            "/api/clientes/",
            {
                "nombre": "Mini Super Olanchito",
                "telefono": "9900-4455",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": self.punto.id,
                "equipo_asignado": {
                    "asignacion_id": libre.id,
                    "toma": TomaFisica.PENDIENTE,
                },
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        libre.refresh_from_db()
        self.assertEqual(libre.cliente_id, res.data["id"])
        self.assertEqual(libre.cliente_final, "Mini Super Olanchito")

        eq_res = self.client.get("/api/equipo/")
        self.assertEqual(eq_res.status_code, 200)
        interno = next((g for g in eq_res.data["grupos"] if g["cliente"] == "Sala de ventas"), None)
        self.assertIsNotNone(interno)
        self.assertIsNone(interno["cliente_id"])
        self.assertIsNone(interno["cliente_resumen"])

    def test_flota_crud_permisos_operativos_rechazados(self):
        veh = Vehiculo.objects.create(
            codigo="cam-perm-1", nombre="Camión Prueba Perm", tipo=TipoVehiculo.CAMION
        )
        for user in (self.vendedor_user, self.bodega_user):
            self.client.force_authenticate(user=user)
            post_res = self.client.post(
                "/api/distribucion/vehiculos/",
                {"nombre": "Camión No Permitido", "tipo": "camion"},
                format="json",
            )
            self.assertEqual(post_res.status_code, 403)

            del_res = self.client.delete(f"/api/distribucion/vehiculos/{veh.id}/")
            self.assertEqual(del_res.status_code, 403)

    def test_flota_crear_varios_tipos_por_admin_y_gerencia(self):
        self.client.force_authenticate(user=self.admin_user)
        r1 = self.client.post(
            "/api/distribucion/vehiculos/",
            {"nombre": "Camión 4", "tipo": "camion", "placa": "HAA-4040"},
            format="json",
        )
        self.assertEqual(r1.status_code, 201, r1.data)
        self.assertEqual(r1.data["tipo"], "camion")
        self.assertEqual(r1.data["placa"], "HAA-4040")

        self.client.force_authenticate(user=self.gerencia_user)
        r2 = self.client.post(
            "/api/distribucion/vehiculos/",
            {"nombre": "Montacargas Bodega", "tipo": "montacargas"},
            format="json",
        )
        self.assertEqual(r2.status_code, 201, r2.data)
        self.assertEqual(r2.data["tipo"], "montacargas")
        self.assertEqual(r2.data["tipo_label"], "Montacargas")

        r3 = self.client.post(
            "/api/distribucion/vehiculos/",
            {"nombre": "Furgón Auxiliar", "tipo": "otro", "tipo_personalizado": "Furgoneta"},
            format="json",
        )
        self.assertEqual(r3.status_code, 201, r3.data)
        self.assertEqual(r3.data["tipo"], "Furgoneta")

    def test_flota_eliminar_sin_historial_vs_baja_logica_con_historial(self):
        self.client.force_authenticate(user=self.admin_user)
        sin_hist = Vehiculo.objects.create(
            codigo="monta-sin-hist",
            nombre="Montacargas Nuevo",
            tipo=TipoVehiculo.MONTACARGAS,
            activo=True,
        )
        con_hist = Vehiculo.objects.create(
            codigo="cam-con-hist",
            nombre="Camión Histórico",
            tipo=TipoVehiculo.CAMION,
            vendedor=self.vendedor_user,
            activo=True,
        )
        Carga.objects.create(vehiculo=con_hist, fecha=self.hoy, creado_por=self.admin_user)

        # Sin historial -> eliminación física
        del_fisica = self.client.delete(f"/api/distribucion/vehiculos/{sin_hist.id}/")
        self.assertEqual(del_fisica.status_code, 200, del_fisica.data)
        self.assertTrue(del_fisica.data["eliminado_fisicamente"])
        self.assertFalse(Vehiculo.objects.filter(pk=sin_hist.id).exists())

        # Con historial -> baja lógica
        del_logica = self.client.delete(f"/api/distribucion/vehiculos/{con_hist.id}/")
        self.assertEqual(del_logica.status_code, 200, del_logica.data)
        self.assertFalse(del_logica.data["eliminado_fisicamente"])
        self.assertFalse(del_logica.data["activo"])
        con_hist.refresh_from_db()
        self.assertFalse(con_hist.activo)
        self.assertIsNone(con_hist.vendedor)

        # No aparece en flota activa ni en chequeos
        list_res = self.client.get("/api/distribucion/vehiculos/")
        self.assertEqual(list_res.status_code, 200)
        ids_activos = {v["id"] for v in list_res.data["vehiculos"]}
        self.assertNotIn(con_hist.id, ids_activos)

        cheq_res = self.client.get("/api/distribucion/chequeos/")
        self.assertEqual(cheq_res.status_code, 200)
        ids_flota = {v["id"] for v in cheq_res.data["flota"]}
        self.assertNotIn(con_hist.id, ids_flota)

    def test_smoke_listados_principales_erp_responden_200(self):
        veh = Vehiculo.objects.create(
            codigo="furgon-smoke-1",
            nombre="Furgón Smoke",
            tipo="Furgoneta",
            placa="HAA-9001",
            vendedor=self.vendedor_user,
            activo=True,
        )
        self.vendedor_user.vehiculo_asignado = veh
        self.vendedor_user.save(update_fields=["vehiculo_asignado"])

        cliente = Cliente.objects.create(
            codigo="CLI-SMOKE-01",
            nombre="Cliente Smoke Test",
            telefono="9988-0011",
            zona="24_de_mayo",
            ruta="olanchito",
            punto=self.punto,
        )
        AsignacionEquipo.objects.create(
            cliente=cliente,
            sku="EQ-SMOKE-01",
            serie="SER-SMOKE-01",
            descripcion="Congelador Smoke",
            nombre="Congelador Smoke",
            tipo="congelador",
            cliente_final=cliente.nombre,
        )

        self.client.force_authenticate(user=self.admin_user)
        endpoints = [
            "/api/auth/me/",
            "/api/productos/",
            "/api/productos/opciones/",
            "/api/bodega/existencias/",
            "/api/bodega/opciones/",
            "/api/bodega/movimientos/",
            "/api/bodega/mermas-danados/",
            "/api/clientes/",
            "/api/clientes/opciones/",
            "/api/clientes/creditos/solicitudes/",
            "/api/equipo/",
            "/api/distribucion/vehiculos/",
            "/api/distribucion/chequeos/",
            "/api/distribucion/rutas/",
            "/api/distribucion/cargas/",
            "/api/distribucion/despachos/",
            "/api/distribucion/retornos/",
            "/api/distribucion/mantenimiento/resumen/",
            "/api/facturacion/facturas/",
            "/api/facturacion/historico/",
            "/api/alertas/centro/",
        ]
        for ep in endpoints:
            res = self.client.get(ep)
            self.assertEqual(res.status_code, 200, f"{ep} respondió {res.status_code}: {getattr(res, 'data', None)}")

        self.client.force_authenticate(user=self.vendedor_user)
        mob_res = self.client.get("/api/mobile/v1/vehicles/assigned/")
        self.assertEqual(mob_res.status_code, 200, mob_res.data)
        self.assertEqual(mob_res.data["vehiculo"]["tipo_label"], "Furgoneta")
