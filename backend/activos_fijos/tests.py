from datetime import date
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from activos_fijos.models import (
    ActivoFijo,
    BajaActivoFijo,
    CategoriaActivo,
    DepreciacionMensual,
    EstadoActivoFijo,
    EstadoBajaActivo,
)
from libros.models import CuentaContable, PartidaContable
from libros.motor_contable import seed_catalogo_y_reglas


class ActivosFijosModuleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_roles")
        seed_catalogo_y_reglas()
        User = get_user_model()
        cls.user_contador = User.objects.create_user(
            username="af_contador",
            password="pass1234",
            role=Role.objects.get(code=RoleCode.CONTADOR),
        )
        cls.user_gerencia = User.objects.create_user(
            username="af_gerencia",
            password="pass1234",
            role=Role.objects.get(code=RoleCode.GERENCIA),
        )
        cls.user_admin = User.objects.create_user(
            username="af_admin",
            password="pass1234",
            role=Role.objects.get(code=RoleCode.ADMIN),
            is_staff=True,
            is_superuser=True,
        )

    def setUp(self):
        self.cta_computo = CuentaContable.objects.get(codigo="1201.02")
        self.cta_dep_computo = CuentaContable.objects.get(codigo="1202.02")
        self.cta_vehiculo = CuentaContable.objects.get(codigo="1201.03")
        self.cta_dep_vehiculo = CuentaContable.objects.get(codigo="1202.03")
        self.cta_gasto_dep = CuentaContable.objects.get(codigo="6104.01")

        self.cat_computo = CategoriaActivo.objects.create(
            nombre="Equipo de Cómputo",
            vida_util_meses=36,
            valor_residual_porcentaje=Decimal("0.00"),
            cuenta_activo=self.cta_computo,
            cuenta_depreciacion_acumulada=self.cta_dep_computo,
            cuenta_gasto_depreciacion=self.cta_gasto_dep,
        )

    def login(self, username):
        user_map = {
            "contador": self.user_contador,
            "gerencia": self.user_gerencia,
            "admin": self.user_admin,
        }
        client = APIClient()
        client.force_authenticate(user=user_map[username])
        return client

    def test_crear_activo_y_depreciacion_mensual_idempotente_con_partida(self):
        contador = self.login("contador")

        # Crear activo por API: costo 36,000, residual 0, vida 36 meses -> 1,000.00 / mes
        res_create = contador.post(
            "/api/activos-fijos/activos/",
            {
                "nombre": "Servidor Contable Dell",
                "categoria": self.cat_computo.id,
                "fecha_adquisicion": "2026-01-10",
                "costo_adquisicion": "36000.00",
                "valor_residual": "0.00",
                "vida_util_meses": 36,
                "ubicacion": "Oficina Principal",
                "responsable": "Contabilidad",
            },
            format="json",
        )
        self.assertEqual(res_create.status_code, 201, res_create.content)
        activo_id = res_create.data["id"]
        self.assertTrue(res_create.data["codigo"].startswith("AF-"))
        self.assertEqual(Decimal(res_create.data["valor_en_libros"]), Decimal("36000.00"))

        # Ejecutar depreciación de enero 2026
        res_dep1 = contador.post(
            "/api/activos-fijos/depreciaciones/ejecutar/",
            {"anio": 2026, "mes": 1},
            format="json",
        )
        self.assertEqual(res_dep1.status_code, 200, res_dep1.content)
        self.assertEqual(res_dep1.data["procesados"], 1)
        self.assertEqual(Decimal(res_dep1.data["total_depreciado"]), Decimal("1000.00"))
        self.assertIsNotNone(res_dep1.data["partida_id"])

        activo = ActivoFijo.objects.get(pk=activo_id)
        self.assertEqual(activo.depreciacion_acumulada, Decimal("1000.00"))
        self.assertEqual(activo.valor_en_libros, Decimal("35000.00"))

        # Verificar partida contable balanceada
        partida = PartidaContable.objects.get(pk=res_dep1.data["partida_id"])
        self.assertEqual(partida.total_debe, Decimal("1000.00"))
        self.assertEqual(partida.total_haber, Decimal("1000.00"))
        lineas_debe = list(partida.lineas.filter(debe__gt=0))
        lineas_haber = list(partida.lineas.filter(haber__gt=0))
        self.assertEqual(len(lineas_debe), 1)
        self.assertEqual(len(lineas_haber), 1)
        self.assertEqual(lineas_debe[0].cuenta_id, self.cta_gasto_dep.id)
        self.assertEqual(lineas_haber[0].cuenta_id, self.cta_dep_computo.id)

        # Idempotencia: volver a correr enero 2026 por endpoint no duplica
        res_dep2 = contador.post(
            "/api/activos-fijos/depreciaciones/ejecutar/",
            {"anio": 2026, "mes": 1},
            format="json",
        )
        self.assertEqual(res_dep2.status_code, 200, res_dep2.content)
        self.assertEqual(res_dep2.data["procesados"], 0)
        self.assertEqual(res_dep2.data["omitidos_ya_depreciados"], 1)
        self.assertIsNone(res_dep2.data["partida_id"])
        self.assertEqual(
            DepreciacionMensual.objects.filter(activo=activo, anio=2026, mes=1).count(),
            1,
        )

        # Management command para febrero 2026 y luego re-ejecución idempotente
        out = StringIO()
        call_command("correr_depreciacion_mensual", anio=2026, mes=2, stdout=out)
        self.assertIn("procesados=1", out.getvalue())

        activo.refresh_from_db()
        self.assertEqual(activo.depreciacion_acumulada, Decimal("2000.00"))
        self.assertEqual(activo.valor_en_libros, Decimal("34000.00"))

        out2 = StringIO()
        call_command("correr_depreciacion_mensual", anio=2026, mes=2, stdout=out2)
        self.assertIn("procesados=0", out2.getvalue())
        self.assertIn("omitidos_ya_depreciados=1", out2.getvalue())

    def test_tope_valor_residual_y_fecha_adquisicion(self):
        # Activo con costo 1,200, valor residual 200, vida útil 2 meses -> cuota 500/mes
        activo = ActivoFijo.objects.create(
            nombre="Impresora Térmica",
            categoria=self.cat_computo,
            fecha_adquisicion=date(2026, 3, 15),
            costo_adquisicion=Decimal("1200.00"),
            valor_residual=Decimal("200.00"),
            vida_util_meses=2,
            depreciacion_acumulada=Decimal("800.00"),
            valor_en_libros=Decimal("400.00"),
        )

        # Antes de su fecha de adquisición (febrero 2026) no debe depreciarse
        out_prev = StringIO()
        call_command("correr_depreciacion_mensual", anio=2026, mes=2, stdout=out_prev)
        self.assertIn("procesados=0", out_prev.getvalue())

        # En marzo 2026 solo debe depreciar 200.00 (restante hasta valor residual), no 500.00
        out_mar = StringIO()
        call_command("correr_depreciacion_mensual", anio=2026, mes=3, stdout=out_mar)
        self.assertIn("procesados=1", out_mar.getvalue())

        activo.refresh_from_db()
        self.assertEqual(activo.depreciacion_acumulada, Decimal("1000.00"))
        self.assertEqual(activo.valor_en_libros, Decimal("200.00"))

    def test_baja_activo_anti_auto_aprobacion_y_asientos_contables(self):
        gerencia = self.login("gerencia")
        admin = self.login("admin")

        cat_vehiculo = CategoriaActivo.objects.create(
            nombre="Vehículos",
            vida_util_meses=60,
            valor_residual_porcentaje=Decimal("10.00"),
            cuenta_activo=self.cta_vehiculo,
            cuenta_depreciacion_acumulada=self.cta_dep_vehiculo,
            cuenta_gasto_depreciacion=self.cta_gasto_dep,
        )

        # Caso 1: Baja por descarte (sin venta -> pérdida en 6104.02)
        activo_descarte = ActivoFijo.objects.create(
            nombre="Motocarga Siniestrada",
            categoria=cat_vehiculo,
            fecha_adquisicion=date(2025, 1, 1),
            costo_adquisicion=Decimal("50000.00"),
            valor_residual=Decimal("5000.00"),
            vida_util_meses=60,
            depreciacion_acumulada=Decimal("15000.00"),
            valor_en_libros=Decimal("35000.00"),
        )

        res_baja1 = gerencia.post(
            "/api/activos-fijos/bajas/",
            {
                "activo": activo_descarte.id,
                "fecha": "2026-04-10",
                "motivo": "Pérdida total por accidente",
            },
            format="json",
        )
        self.assertEqual(res_baja1.status_code, 201, res_baja1.content)
        baja1_id = res_baja1.data["id"]

        # Anti auto-aprobación: gerencia no puede aprobar su propia solicitud
        res_auto = gerencia.post(
            f"/api/activos-fijos/bajas/{baja1_id}/aprobar/",
            {},
            format="json",
        )
        self.assertEqual(res_auto.status_code, 403)

        # Admin aprueba la baja
        res_ok1 = admin.post(
            f"/api/activos-fijos/bajas/{baja1_id}/aprobar/",
            {},
            format="json",
        )
        self.assertEqual(res_ok1.status_code, 200, res_ok1.content)
        self.assertEqual(res_ok1.data["estado"], EstadoBajaActivo.APROBADA)
        self.assertEqual(Decimal(res_ok1.data["ganancia_perdida"]), Decimal("-35000.00"))

        activo_descarte.refresh_from_db()
        self.assertEqual(activo_descarte.estado, EstadoActivoFijo.DADO_DE_BAJA)
        self.assertEqual(activo_descarte.valor_en_libros, Decimal("0.00"))

        partida1 = PartidaContable.objects.get(pk=res_ok1.data["partida_contable"])
        self.assertEqual(partida1.total_debe, Decimal("50000.00"))
        self.assertEqual(partida1.total_haber, Decimal("50000.00"))
        self.assertTrue(
            partida1.lineas.filter(cuenta__codigo="6104.02", debe=Decimal("35000.00")).exists()
        )
        self.assertTrue(
            partida1.lineas.filter(
                cuenta__codigo="1202.03", debe=Decimal("15000.00")
            ).exists()
        )
        self.assertTrue(
            partida1.lineas.filter(
                cuenta__codigo="1201.03", haber=Decimal("50000.00")
            ).exists()
        )

        # Caso 2: Venta con ganancia (valor_venta > valor_en_libros -> ganancia en 4202.01)
        activo_venta = ActivoFijo.objects.create(
            nombre="Camión Reparto 2",
            categoria=cat_vehiculo,
            fecha_adquisicion=date(2024, 1, 1),
            costo_adquisicion=Decimal("100000.00"),
            valor_residual=Decimal("10000.00"),
            vida_util_meses=60,
            depreciacion_acumulada=Decimal("60000.00"),
            valor_en_libros=Decimal("40000.00"),
        )

        res_baja2 = admin.post(
            "/api/activos-fijos/bajas/",
            {
                "activo": activo_venta.id,
                "fecha": "2026-04-12",
                "motivo": "Venta de unidad por renovación de flota",
                "valor_venta": "55000.00",
            },
            format="json",
        )
        self.assertEqual(res_baja2.status_code, 201, res_baja2.content)
        baja2_id = res_baja2.data["id"]

        res_ok2 = gerencia.post(
            f"/api/activos-fijos/bajas/{baja2_id}/aprobar/",
            {},
            format="json",
        )
        self.assertEqual(res_ok2.status_code, 200, res_ok2.content)
        self.assertEqual(Decimal(res_ok2.data["ganancia_perdida"]), Decimal("15000.00"))

        activo_venta.refresh_from_db()
        self.assertEqual(activo_venta.estado, EstadoActivoFijo.VENDIDO)
        self.assertEqual(activo_venta.valor_en_libros, Decimal("0.00"))

        partida2 = PartidaContable.objects.get(pk=res_ok2.data["partida_contable"])
        self.assertEqual(partida2.total_debe, Decimal("115000.00"))
        self.assertEqual(partida2.total_haber, Decimal("115000.00"))
        self.assertTrue(
            partida2.lineas.filter(cuenta__codigo="1101.01", debe=Decimal("55000.00")).exists()
        )
        self.assertTrue(
            partida2.lineas.filter(cuenta__codigo="4202.01", haber=Decimal("15000.00")).exists()
        )
