from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode

from .models import ConfiguracionRRHH, Empleado, EstadoVacacion, Vacacion
from .services import (
    calcular_antiguedad,
    calcular_cesantia_referencial,
    dias_vacaciones_segun_antiguedad,
)
from .views import obtener_dashboard_rrhh

User = get_user_model()


class RrhhCalculosTests(TestCase):
    def test_calcular_antiguedad_exacta_y_bordes(self):
        # 1 año exacto
        res = calcular_antiguedad(date(2025, 3, 15), date(2026, 3, 15))
        self.assertEqual((res["anios"], res["meses"], res["dias"]), (1, 0, 0))

        # 2 años, 5 meses, 10 días
        res2 = calcular_antiguedad(date(2024, 1, 5), date(2026, 6, 15))
        self.assertEqual((res2["anios"], res2["meses"], res2["dias"]), (2, 5, 10))

        # Fin de mes: 31 enero -> 1 marzo (año no bisiesto) = 1 mes, 1 día
        res3 = calcular_antiguedad(date(2025, 1, 31), date(2025, 3, 1))
        self.assertEqual((res3["anios"], res3["meses"], res3["dias"]), (0, 1, 1))

        # Fecha de ingreso futura
        res4 = calcular_antiguedad(date(2027, 1, 1), date(2026, 12, 15))
        self.assertEqual((res4["anios"], res4["meses"], res4["dias"], res4["total_dias"]), (0, 0, 0, 0))

    def test_dias_vacaciones_codigo_trabajo_honduras(self):
        self.assertEqual(dias_vacaciones_segun_antiguedad(0), 0)
        self.assertEqual(dias_vacaciones_segun_antiguedad(1), 10)
        self.assertEqual(dias_vacaciones_segun_antiguedad(2), 12)
        self.assertEqual(dias_vacaciones_segun_antiguedad(3), 15)
        self.assertEqual(dias_vacaciones_segun_antiguedad(4), 20)
        self.assertEqual(dias_vacaciones_segun_antiguedad(10), 20)

    def test_vacaciones_resumen_empleado(self):
        emp = Empleado.objects.create(
            nombre_completo="María López",
            identidad="1804-1990-00123",
            puesto="Contadora",
            sueldo_base=Decimal("18000.00"),
            fecha_ingreso=date(2024, 1, 10),
        )
        # Al 2026-06-01 tiene 2 años cumplidos -> 12 días correspondientes
        # Período actual: 2026-01-10 a 2027-01-09
        Vacacion.objects.create(
            empleado=emp,
            fecha_inicio=date(2026, 3, 2),
            fecha_fin=date(2026, 3, 6),
            estado=EstadoVacacion.COMPLETADA,
        )
        Vacacion.objects.create(
            empleado=emp,
            fecha_inicio=date(2026, 4, 1),
            fecha_fin=date(2026, 4, 3),
            estado=EstadoVacacion.CANCELADA,
        )
        resumen = emp.get_resumen_vacaciones(date(2026, 6, 1))
        self.assertEqual(resumen["dias_correspondientes"], 12)
        self.assertEqual(resumen["dias_tomados"], 5)
        self.assertEqual(resumen["dias_disponibles"], 7)
        self.assertFalse(resumen["en_vacaciones_hoy"])

    def test_calculo_cesantia_referencial_y_tope(self):
        # 2 años, 6 meses exactos -> 2.5 meses de sueldo
        res = calcular_cesantia_referencial(
            sueldo_base=Decimal("12000.00"),
            fecha_ingreso=date(2024, 6, 15),
            tope_meses=Decimal("25.00"),
            fecha_referencia=date(2026, 12, 15),
        )
        self.assertEqual(res["etiqueta"], "Cálculo referencial")
        self.assertEqual(res["anios_equivalentes"], Decimal("2.5000"))
        self.assertFalse(res["tope_aplicado"])
        self.assertEqual(res["monto_estimado"], Decimal("30000.00"))

        # Con tope de 5 años para empleado con 10 años
        res_tope = calcular_cesantia_referencial(
            sueldo_base=Decimal("10000.00"),
            fecha_ingreso=date(2016, 12, 15),
            tope_meses=Decimal("5.00"),
            fecha_referencia=date(2026, 12, 15),
        )
        self.assertTrue(res_tope["tope_aplicado"])
        self.assertEqual(res_tope["anios_computables"], Decimal("5.0000"))
        self.assertEqual(res_tope["monto_estimado"], Decimal("50000.00"))

        # Sin tope (tope_meses = 0)
        res_sin_tope = calcular_cesantia_referencial(
            sueldo_base=Decimal("10000.00"),
            fecha_ingreso=date(2016, 12, 15),
            tope_meses=Decimal("0.00"),
            fecha_referencia=date(2026, 12, 15),
        )
        self.assertFalse(res_sin_tope["tope_aplicado"])
        self.assertEqual(res_sin_tope["monto_estimado"], Decimal("100000.00"))


class RrhhAlertasYDashboardTests(TestCase):
    def test_alertas_vacaciones_15_y_3_dias_en_curso_y_aniversario(self):
        hoy = date(2026, 12, 15)

        emp_en_curso = Empleado.objects.create(
            nombre_completo="Carlos En Curso",
            identidad="1804-1988-00001",
            puesto="Chofer",
            sueldo_base=Decimal("10000.00"),
            fecha_ingreso=date(2023, 5, 1),
            activo=True,
        )
        emp_urgente = Empleado.objects.create(
            nombre_completo="Ana Urgente",
            identidad="1804-1992-00002",
            puesto="Bodega",
            sueldo_base=Decimal("10000.00"),
            fecha_ingreso=date(2022, 12, 15),  # Aniversario HOY (4 años)
            activo=True,
        )
        emp_proximo = Empleado.objects.create(
            nombre_completo="Luis Próximo",
            identidad="1804-1995-00003",
            puesto="Vendedor",
            sueldo_base=Decimal("10000.00"),
            fecha_ingreso=date(2024, 12, 25),  # Aniversario en 10 días
            activo=True,
        )
        emp_inactivo = Empleado.objects.create(
            nombre_completo="Pedro Inactivo",
            identidad="1804-1980-00004",
            puesto="Ex-chofer",
            sueldo_base=Decimal("9000.00"),
            fecha_ingreso=date(2020, 12, 15),
            activo=False,
        )

        # En vacaciones hoy (10 dic a 18 dic)
        Vacacion.objects.create(
            empleado=emp_en_curso,
            fecha_inicio=date(2026, 12, 10),
            fecha_fin=date(2026, 12, 18),
            estado=EstadoVacacion.EN_CURSO,
        )
        # Sale en 3 días (18 dic) -> urgente_3_dias
        Vacacion.objects.create(
            empleado=emp_urgente,
            fecha_inicio=date(2026, 12, 18),
            fecha_fin=date(2026, 12, 22),
            estado=EstadoVacacion.PROGRAMADA,
        )
        # Sale en 15 días (30 dic) -> anticipada_15_dias
        Vacacion.objects.create(
            empleado=emp_proximo,
            fecha_inicio=date(2026, 12, 30),
            fecha_fin=date(2027, 1, 3),
            estado=EstadoVacacion.PROGRAMADA,
        )
        # Sale en 25 días (fuera de ventana)
        Vacacion.objects.create(
            empleado=emp_en_curso,
            fecha_inicio=date(2027, 1, 9),
            fecha_fin=date(2027, 1, 12),
            estado=EstadoVacacion.PROGRAMADA,
        )
        # Inactivo no debe aparecer
        Vacacion.objects.create(
            empleado=emp_inactivo,
            fecha_inicio=date(2026, 12, 16),
            fecha_fin=date(2026, 12, 20),
            estado=EstadoVacacion.PROGRAMADA,
        )

        dash = obtener_dashboard_rrhh(hoy)
        self.assertEqual(dash["resumen"]["empleados_activos"], 3)
        self.assertEqual(dash["resumen"]["empleados_inactivos"], 1)
        self.assertEqual(dash["resumen"]["planilla_mensual"], "30000.00")
        self.assertEqual(dash["resumen"]["en_vacaciones_ahora_count"], 1)
        self.assertEqual(dash["resumen"]["proximos_vacaciones_count"], 2)
        self.assertEqual(dash["resumen"]["aniversarios_proximos_count"], 2)

        en_curso = dash["alertas"]["en_vacaciones_ahora"]
        self.assertEqual(len(en_curso), 1)
        self.assertEqual(en_curso[0]["nombre_completo"], "Carlos En Curso")

        proximas = dash["alertas"]["proximas_vacaciones"]
        self.assertEqual(proximas[0]["nombre_completo"], "Ana Urgente")
        self.assertEqual(proximas[0]["urgencia"], "urgente_3_dias")
        self.assertEqual(proximas[0]["dias_para_salir"], 3)

        self.assertEqual(proximas[1]["nombre_completo"], "Luis Próximo")
        self.assertEqual(proximas[1]["urgencia"], "anticipada_15_dias")
        self.assertEqual(proximas[1]["dias_para_salir"], 15)

        aniversarios = dash["alertas"]["aniversarios_laborales"]
        self.assertEqual(aniversarios[0]["nombre_completo"], "Ana Urgente")
        self.assertTrue(aniversarios[0]["es_hoy"])
        self.assertEqual(aniversarios[1]["nombre_completo"], "Luis Próximo")
        self.assertEqual(aniversarios[1]["dias_restantes"], 10)


class RrhhApiPermissionsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia"},
        )
        self.role_vendedor, _ = Role.objects.get_or_create(
            code=RoleCode.VENDEDOR,
            defaults={"name": "Vendedor"},
        )
        self.gerente = User.objects.create_user(
            username="gerente_rrhh",
            password="Password123!",
            role=self.role_gerencia,
        )
        self.vendedor = User.objects.create_user(
            username="vendedor_rrhh",
            password="Password123!",
            role=self.role_vendedor,
        )

    def test_acceso_exclusivo_gerencia_admin(self):
        # Sin autenticar -> 401
        res_anon = self.client.get("/api/rrhh/dashboard/")
        self.assertEqual(res_anon.status_code, status.HTTP_401_UNAUTHORIZED)

        # Vendedor -> 403
        self.client.force_authenticate(user=self.vendedor)
        res_vend = self.client.get("/api/rrhh/empleados/")
        self.assertEqual(res_vend.status_code, status.HTTP_403_FORBIDDEN)

        # Gerencia -> 200 y CRUD completo
        self.client.force_authenticate(user=self.gerente)
        res_create = self.client.post(
            "/api/rrhh/empleados/",
            {
                "nombre_completo": "José Martínez",
                "identidad": "1804-1991-00555",
                "puesto": "Despachador",
                "telefono": "9988-7766",
                "sueldo_base": "11500.00",
                "fecha_ingreso": "2024-06-01",
                "activo": True,
                "notas": "Turno mañana",
            },
            format="json",
        )
        self.assertEqual(res_create.status_code, status.HTTP_201_CREATED)
        emp_id = res_create.data["id"]
        self.assertIn("antiguedad", res_create.data)
        self.assertIn("cesantia", res_create.data)
        self.assertEqual(res_create.data["cesantia"]["etiqueta"], "Cálculo referencial")

        # Crear vacación
        res_vac = self.client.post(
            "/api/rrhh/vacaciones/",
            {
                "empleado": emp_id,
                "fecha_inicio": "2026-12-20",
                "fecha_fin": "2026-12-24",
                "estado": "programada",
            },
            format="json",
        )
        self.assertEqual(res_vac.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res_vac.data["dias_tomados"], 5)

        # Traslape debe fallar con 400
        res_overlap = self.client.post(
            "/api/rrhh/vacaciones/",
            {
                "empleado": emp_id,
                "fecha_inicio": "2026-12-22",
                "fecha_fin": "2026-12-26",
                "estado": "programada",
            },
            format="json",
        )
        self.assertEqual(res_overlap.status_code, status.HTTP_400_BAD_REQUEST)

        # Actualizar configuración de tope de cesantía
        res_cfg = self.client.patch(
            "/api/rrhh/configuracion/",
            {"tope_cesantia_meses": "15.00"},
            format="json",
        )
        self.assertEqual(res_cfg.status_code, status.HTTP_200_OK)
        self.assertEqual(ConfiguracionRRHH.get_solo().tope_cesantia_meses, Decimal("15.00"))
