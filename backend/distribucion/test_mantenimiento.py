from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.models import Compra, TipoUbicacion, Ubicacion
from distribucion.models import (
    EstadoOrdenMantenimiento,
    OrdenMantenimiento,
    PlanMantenimientoPreventivo,
    RegistroKilometraje,
    TipoVehiculo,
    Vehiculo,
)
from libros.models import Proveedor

User = get_user_model()


class MantenimientoVehicularTests(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia", "summary": "Gerencia", "description": "Gerencia"},
        )
        self.gerente = User.objects.create_user(
            username="gerente_mant",
            password="pass1234",
            role=self.role_gerencia,
            first_name="Carlos",
            last_name="Gerente",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.gerente)

        self.camion1 = Vehiculo.objects.create(
            codigo="CAM-M01",
            nombre="Camión Hino 1",
            tipo=TipoVehiculo.CAMION,
            kilometraje_actual=10000,
            activo=True,
        )
        self.camion2 = Vehiculo.objects.create(
            codigo="CAM-M02",
            nombre="Camión Isuzu 2",
            tipo=TipoVehiculo.CAMION,
            kilometraje_actual=25000,
            activo=True,
        )
        self.taller = Proveedor.objects.create(nombre="Taller El Progreso", activo=True)
        self.ubicacion = Ubicacion.objects.create(
            codigo="BOD-MANT",
            nombre="Bodega Principal",
            tipo=TipoUbicacion.BODEGA_PRINCIPAL,
        )
        self.compra = Compra.objects.create(
            proveedor=self.taller,
            numero_factura="FAC-9901",
            fecha=self.hoy,
            ubicacion_destino=self.ubicacion,
            subtotal=Decimal("2500.00"),
            total=Decimal("2500.00"),
        )

    def test_registro_kilometraje_actualiza_vehiculo(self):
        resp_ruta = self.client.post(
            "/api/distribucion/mantenimiento/kilometraje/",
            {
                "vehiculo": self.camion1.id,
                "kilometraje": 10350,
                "origen": "ruta",
                "fecha": self.hoy.isoformat(),
                "observaciones": "Cierre de ruta Olanchito",
            },
            format="json",
        )
        self.assertEqual(resp_ruta.status_code, 201)
        self.camion1.refresh_from_db()
        self.assertEqual(self.camion1.kilometraje_actual, 10350)

        # Un registro manual menor no retrocede kilometraje_actual, pero uno mayor sí avanza
        resp_manual = self.client.post(
            "/api/distribucion/mantenimiento/kilometraje/",
            {
                "vehiculo": self.camion1.id,
                "kilometraje": 10500,
                "origen": "manual",
                "fecha": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(resp_manual.status_code, 201)
        self.camion1.refresh_from_db()
        self.assertEqual(self.camion1.kilometraje_actual, 10500)
        self.assertEqual(RegistroKilometraje.objects.filter(vehiculo=self.camion1).count(), 2)

    def test_planes_preventivos_y_alertas_km_fecha_en_gerencia(self):
        # Plan próximo por km (faltan 300 km <= alerta_km_previo 500)
        resp_p1 = self.client.post(
            "/api/distribucion/mantenimiento/planes/",
            {
                "vehiculo": self.camion1.id,
                "nombre_servicio": "Cambio de aceite",
                "cada_km": 5000,
                "cada_dias": 90,
                "ultimo_km": 5300,
                "ultima_fecha": (self.hoy - timedelta(days=30)).isoformat(),
                "alerta_km_previo": 500,
                "alerta_dias_previo": 7,
            },
            format="json",
        )
        self.assertEqual(resp_p1.status_code, 201)
        data_p1 = resp_p1.json()
        self.assertEqual(data_p1["proximo_km"], 10300)
        self.assertEqual(data_p1["estado_alerta"], "proximo")

        # Plan vencido por fecha
        resp_p2 = self.client.post(
            "/api/distribucion/mantenimiento/planes/",
            {
                "vehiculo": self.camion2.id,
                "nombre_servicio": "Revisión de frenos",
                "cada_dias": 30,
                "ultimo_km": 24000,
                "ultima_fecha": (self.hoy - timedelta(days=40)).isoformat(),
                "alerta_dias_previo": 7,
            },
            format="json",
        )
        self.assertEqual(resp_p2.status_code, 201)
        self.assertEqual(resp_p2.json()["estado_alerta"], "vencido")

        # Verificar endpoint de alertas
        resp_alertas = self.client.get("/api/distribucion/mantenimiento/alertas/")
        self.assertEqual(resp_alertas.status_code, 200)
        self.assertEqual(resp_alertas.json()["count"], 2)

        # Verificar que aparezcan en GerenciaPendientesView
        resp_gerencia = self.client.get("/api/gerencia/pendientes/")
        self.assertEqual(resp_gerencia.status_code, 200)
        tipos_mant = [
            it for it in resp_gerencia.json()["items"] if it["tipo"] == "mantenimiento_preventivo"
        ]
        self.assertEqual(len(tipos_mant), 2)

    def test_ordenes_sincronizan_vehiculo_compra_y_avanzan_plan(self):
        plan = PlanMantenimientoPreventivo.objects.create(
            vehiculo=self.camion1,
            nombre_servicio="Cambio de aceite",
            cada_km=5000,
            cada_dias=90,
            ultimo_km=5000,
            ultima_fecha=self.hoy - timedelta(days=95),
        )

        # Abrir orden 1 (preventiva, con proveedor y compra vinculada)
        resp_o1 = self.client.post(
            "/api/distribucion/mantenimiento/ordenes/",
            {
                "vehiculo": self.camion1.id,
                "tipo": "preventivo",
                "plan_preventivo": plan.id,
                "descripcion": "Cambio de aceite y filtros",
                "taller_proveedor": self.taller.id,
                "compra_vinculada": self.compra.id,
                "fecha_ingreso": self.hoy.isoformat(),
                "kilometraje_ingreso": 10200,
                "costo_mano_obra": "800.00",
                "costo_repuestos": "2500.00",
            },
            format="json",
        )
        self.assertEqual(resp_o1.status_code, 201)
        o1 = resp_o1.json()
        self.assertEqual(o1["costo_total"], "3300.00")
        self.assertEqual(o1["compra_vinculada"], self.compra.id)
        self.assertEqual(o1["taller_proveedor"], self.taller.id)

        self.camion1.refresh_from_db()
        self.assertTrue(self.camion1.en_mantenimiento)
        self.assertEqual(self.camion1.kilometraje_actual, 10200)

        # Abrir orden 2 sobre el mismo camión
        resp_o2 = self.client.post(
            "/api/distribucion/mantenimiento/ordenes/",
            {
                "vehiculo": self.camion1.id,
                "tipo": "correctivo",
                "descripcion": "Ajuste de suspensión",
                "costo_mano_obra": "500.00",
                "costo_repuestos": "0.00",
            },
            format="json",
        )
        self.assertEqual(resp_o2.status_code, 201)
        o2_id = resp_o2.json()["id"]

        # Completar orden 1: como sigue orden 2 abierta, vehículo sigue en mantenimiento
        resp_comp1 = self.client.patch(
            f"/api/distribucion/mantenimiento/ordenes/{o1['id']}/",
            {"estado": EstadoOrdenMantenimiento.COMPLETADA},
            format="json",
        )
        self.assertEqual(resp_comp1.status_code, 200)
        self.camion1.refresh_from_db()
        self.assertTrue(self.camion1.en_mantenimiento)

        # Plan preventivo debe haber avanzado su próximo servicio
        plan.refresh_from_db()
        self.assertEqual(plan.ultimo_km, 10200)
        self.assertEqual(plan.proximo_km, 15200)
        self.assertEqual(plan.proxima_fecha, self.hoy + timedelta(days=90))

        # Completar orden 2: ahora no quedan órdenes activas -> vehículo pasa a Disponible
        resp_comp2 = self.client.patch(
            f"/api/distribucion/mantenimiento/ordenes/{o2_id}/",
            {"estado": EstadoOrdenMantenimiento.COMPLETADA},
            format="json",
        )
        self.assertEqual(resp_comp2.status_code, 200)
        self.camion1.refresh_from_db()
        self.assertFalse(self.camion1.en_mantenimiento)
        self.assertEqual(self.camion1.motivo_mantenimiento, "")

    def test_reporte_costos_por_camion_y_costo_por_km(self):
        # Dos lecturas de kilometraje en enero 2026 -> 1000 km recorridos
        RegistroKilometraje.objects.create(
            vehiculo=self.camion1,
            fecha=date(2026, 1, 2),
            kilometraje=10000,
            origen="ruta",
            registrado_por=self.gerente,
        )
        RegistroKilometraje.objects.create(
            vehiculo=self.camion1,
            fecha=date(2026, 1, 28),
            kilometraje=11000,
            origen="ruta",
            registrado_por=self.gerente,
        )

        OrdenMantenimiento.objects.create(
            vehiculo=self.camion1,
            tipo="correctivo",
            descripcion="Frenos enero",
            fecha_ingreso=date(2026, 1, 15),
            estado=EstadoOrdenMantenimiento.COMPLETADA,
            costo_mano_obra=Decimal("1000.00"),
            costo_repuestos=Decimal("1500.00"),
            creado_por=self.gerente,
        )
        # Orden cancelada no debe sumarse
        OrdenMantenimiento.objects.create(
            vehiculo=self.camion1,
            tipo="correctivo",
            descripcion="Orden cancelada",
            fecha_ingreso=date(2026, 1, 20),
            estado=EstadoOrdenMantenimiento.CANCELADA,
            costo_mano_obra=Decimal("9999.00"),
            creado_por=self.gerente,
        )
        # Orden de otro mes no debe incluirse al filtrar mes=2026-01
        OrdenMantenimiento.objects.create(
            vehiculo=self.camion1,
            tipo="correctivo",
            descripcion="Servicio febrero",
            fecha_ingreso=date(2026, 2, 5),
            estado=EstadoOrdenMantenimiento.COMPLETADA,
            costo_mano_obra=Decimal("500.00"),
            creado_por=self.gerente,
        )

        resp = self.client.get("/api/distribucion/mantenimiento/reporte-costos/?mes=2026-01")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["totales"]["total_ordenes"], 1)
        self.assertEqual(data["totales"]["total_costo"], "2500.00")

        fila_camion1 = next(v for v in data["vehiculos"] if v["vehiculo_id"] == self.camion1.id)
        self.assertEqual(fila_camion1["km_recorridos"], 1000)
        self.assertEqual(fila_camion1["costo_total"], "2500.00")
        self.assertEqual(fila_camion1["costo_por_km"], "2.50")
