from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.models import EstadoProgramacionPago, ProgramacionPagoCxP
from clientes.models import Cliente, PuntoVenta
from facturacion.models import CondicionDocumento, EstadoFactura, Factura
from libros.models import (
    CuentaContable,
    EstadoPartida,
    NaturalezaCuenta,
    PartidaContable,
    PartidaLinea,
    TipoCuenta,
)
from presupuestos.models import EstadoPresupuesto, PresupuestoAnual, PresupuestoLinea

User = get_user_model()


class PresupuestosModuloTests(TestCase):
    def setUp(self):
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia", "summary": "Gerencia", "description": "Gerencia"},
        )
        self.gerente = User.objects.create_user(
            username="gerente_presup",
            password="pass1234",
            role=self.role_gerencia,
            first_name="Ana",
            last_name="Gerencia",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.gerente)

        self.cuenta_ingresos = CuentaContable.objects.create(
            codigo="4101-P",
            nombre="Ventas de Pollo",
            tipo=TipoCuenta.INGRESOS,
            naturaleza=NaturalezaCuenta.ACREEDORA,
            es_movimiento=True,
        )
        self.cuenta_gasto_comb = CuentaContable.objects.create(
            codigo="5201-P",
            nombre="Combustible Flota",
            tipo=TipoCuenta.GASTOS,
            naturaleza=NaturalezaCuenta.DEUDORA,
            es_movimiento=True,
        )
        self.cuenta_gasto_mant = CuentaContable.objects.create(
            codigo="5202-P",
            nombre="Mantenimiento Flota",
            tipo=TipoCuenta.GASTOS,
            naturaleza=NaturalezaCuenta.DEUDORA,
            es_movimiento=True,
        )

    def test_versionado_aprobacion_y_clonacion(self):
        resp_create = self.client.post(
            "/api/presupuestos/",
            {"anio": 2026, "nombre": "Presupuesto General 2026"},
            format="json",
        )
        self.assertEqual(resp_create.status_code, 201)
        p1_id = resp_create.json()["id"]

        resp_lineas = self.client.post(
            f"/api/presupuestos/{p1_id}/lineas/",
            {
                "lineas": [
                    {
                        "cuenta_contable": self.cuenta_gasto_comb.id,
                        "mes": 1,
                        "monto_presupuestado": "5000.00",
                    },
                    {
                        "cuenta_contable": self.cuenta_gasto_comb.id,
                        "mes": 2,
                        "monto_presupuestado": "6000.00",
                    },
                ]
            },
            format="json",
        )
        self.assertEqual(resp_lineas.status_code, 200)
        self.assertEqual(len(resp_lineas.json()["lineas"]), 2)

        # Aprobar v1
        resp_aprobar = self.client.patch(
            f"/api/presupuestos/{p1_id}/",
            {"estado": EstadoPresupuesto.APROBADO},
            format="json",
        )
        self.assertEqual(resp_aprobar.status_code, 200)
        self.assertEqual(resp_aprobar.json()["estado"], EstadoPresupuesto.APROBADO)

        # No permite editar líneas en estado aprobado
        resp_edit_aprob = self.client.post(
            f"/api/presupuestos/{p1_id}/lineas/",
            {
                "lineas": [
                    {
                        "cuenta_contable": self.cuenta_gasto_comb.id,
                        "mes": 1,
                        "monto_presupuestado": "9999.00",
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(resp_edit_aprob.status_code, 400)

        # Clonar a v2
        resp_clon = self.client.post(f"/api/presupuestos/{p1_id}/clonar/", {}, format="json")
        self.assertEqual(resp_clon.status_code, 201)
        clon = resp_clon.json()
        self.assertEqual(clon["version"], 2)
        self.assertEqual(clon["estado"], EstadoPresupuesto.BORRADOR)
        self.assertEqual(clon["version_origen"], p1_id)
        self.assertEqual(len(clon["lineas"]), 2)

        # Modificar v2 no altera v1
        self.client.post(
            f"/api/presupuestos/{clon['id']}/lineas/",
            {
                "lineas": [
                    {
                        "cuenta_contable": self.cuenta_gasto_comb.id,
                        "mes": 1,
                        "monto_presupuestado": "7500.00",
                    }
                ]
            },
            format="json",
        )
        linea_v1 = PresupuestoLinea.objects.get(
            presupuesto_id=p1_id, cuenta_contable=self.cuenta_gasto_comb, mes=1
        )
        self.assertEqual(linea_v1.monto_presupuestado, Decimal("5000.00"))

    def test_comparativo_real_vs_presupuestado_y_semaforos(self):
        presup = PresupuestoAnual.objects.create(
            anio=2026,
            nombre="Operativo 2026",
            version=1,
            estado=EstadoPresupuesto.APROBADO,
            creado_por=self.gerente,
        )
        # Ingresos presupuestados enero: 20,000.00
        PresupuestoLinea.objects.create(
            presupuesto=presup,
            cuenta_contable=self.cuenta_ingresos,
            mes=1,
            monto_presupuestado=Decimal("20000.00"),
        )
        # Gasto combustible presupuestado enero: 5,000.00
        PresupuestoLinea.objects.create(
            presupuesto=presup,
            cuenta_contable=self.cuenta_gasto_comb,
            mes=1,
            monto_presupuestado=Decimal("5000.00"),
        )
        # Gasto mantenimiento presupuestado enero: 4,000.00
        PresupuestoLinea.objects.create(
            presupuesto=presup,
            cuenta_contable=self.cuenta_gasto_mant,
            mes=1,
            monto_presupuestado=Decimal("4000.00"),
        )

        # Partida contabilizada en enero 2026
        partida_ok = PartidaContable.objects.create(
            fecha=date(2026, 1, 15),
            estado=EstadoPartida.CONTABILIZADA,
            concepto="Movimientos enero",
            total_debe=Decimal("28200.00"),
            total_haber=Decimal("28200.00"),
            creado_por=self.gerente,
        )
        # Ingreso real = 22,000 (haber) -> >= 20,000 -> verde
        PartidaLinea.objects.create(
            partida=partida_ok,
            cuenta=self.cuenta_ingresos,
            debe=Decimal("0.00"),
            haber=Decimal("22000.00"),
            orden=1,
        )
        # Combustible real = 6,200 (debe) -> > 5,000 -> rojo
        PartidaLinea.objects.create(
            partida=partida_ok,
            cuenta=self.cuenta_gasto_comb,
            debe=Decimal("6200.00"),
            haber=Decimal("0.00"),
            orden=2,
        )
        # Mantenimiento real = 3,200 (debe) -> <= 90% de 4,000 (3,600) -> verde
        PartidaLinea.objects.create(
            partida=partida_ok,
            cuenta=self.cuenta_gasto_mant,
            debe=Decimal("3200.00"),
            haber=Decimal("0.00"),
            orden=3,
        )

        # Partida anulada NO debe sumarse
        partida_anulada = PartidaContable.objects.create(
            fecha=date(2026, 1, 20),
            estado=EstadoPartida.ANULADA,
            concepto="Anulada",
            total_debe=Decimal("9999.00"),
            total_haber=Decimal("9999.00"),
            creado_por=self.gerente,
        )
        PartidaLinea.objects.create(
            partida=partida_anulada,
            cuenta=self.cuenta_gasto_comb,
            debe=Decimal("9999.00"),
            haber=Decimal("0.00"),
            orden=1,
        )

        resp = self.client.get(
            f"/api/presupuestos/{presup.id}/comparativo/?mes_desde=1&mes_hasta=1"
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        por_codigo = {c["cuenta_codigo"]: c for c in data["por_cuenta"]}
        ing = por_codigo["4101-P"]
        self.assertEqual(ing["presupuestado"], "20000.00")
        self.assertEqual(ing["real"], "22000.00")
        self.assertEqual(ing["variacion_monto"], "2000.00")
        self.assertEqual(ing["variacion_porcentaje"], "10.00")
        self.assertEqual(ing["semaforo"], "verde")

        comb = por_codigo["5201-P"]
        self.assertEqual(comb["presupuestado"], "5000.00")
        self.assertEqual(comb["real"], "6200.00")
        self.assertEqual(comb["variacion_monto"], "1200.00")
        self.assertEqual(comb["variacion_porcentaje"], "24.00")
        self.assertEqual(comb["semaforo"], "rojo")

        mant = por_codigo["5202-P"]
        self.assertEqual(mant["real"], "3200.00")
        self.assertEqual(mant["semaforo"], "verde")

    def test_flujo_caja_proyectado(self):
        punto = PuntoVenta.objects.create(name="PDV Presupuestos")
        cliente = Cliente.objects.create(
            punto=punto,
            codigo="CLI-P01",
            nombre="Cliente Crédito Flujo",
            dias_credito=30,
            limite_credito=Decimal("50000.00"),
        )
        # Factura crédito por vencer en marzo 2026
        Factura.objects.create(
            punto=punto,
            cliente=cliente,
            fecha=date(2026, 2, 15),
            fecha_vencimiento=date(2026, 3, 18),
            estado=EstadoFactura.VIGENTE,
            condicion=CondicionDocumento.CREDITO,
            total_documento=Decimal("15000.00"),
            creado_por=self.gerente,
        )

        # Programación CxP aprobada para marzo 2026
        ProgramacionPagoCxP.objects.create(
            fecha_programada=date(2026, 3, 20),
            estado=EstadoProgramacionPago.APROBADO,
            monto_total=Decimal("4500.00"),
            nota="Pago proveedor marzo",
            creado_por=self.gerente,
        )

        # Presupuesto aprobado con gastos en marzo 2026
        presup = PresupuestoAnual.objects.create(
            anio=2026,
            nombre="Flujo 2026",
            version=1,
            estado=EstadoPresupuesto.APROBADO,
            creado_por=self.gerente,
        )
        PresupuestoLinea.objects.create(
            presupuesto=presup,
            cuenta_contable=self.cuenta_gasto_comb,
            mes=3,
            monto_presupuestado=Decimal("3000.00"),
        )
        # Ingresos en marzo no deben sumarse a gastos presupuestados
        PresupuestoLinea.objects.create(
            presupuesto=presup,
            cuenta_contable=self.cuenta_ingresos,
            mes=3,
            monto_presupuestado=Decimal("40000.00"),
        )

        resp = self.client.get(
            f"/api/presupuestos/flujo-proyectado/?anio=2026&mes=3&presupuesto_id={presup.id}"
        )
        self.assertEqual(resp.status_code, 200)
        tot = resp.json()["totales"]
        self.assertEqual(tot["entradas_cxc_total"], "15000.00")
        self.assertEqual(tot["salidas_cxp_programadas_total"], "4500.00")
        self.assertEqual(tot["gastos_presupuestados_total"], "3000.00")
        self.assertEqual(tot["flujo_neto_proyectado"], "7500.00")
