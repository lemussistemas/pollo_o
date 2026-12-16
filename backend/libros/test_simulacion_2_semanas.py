from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega, TipoUbicacion, Ubicacion
from bodega.services import ubicacion_default
from clientes.models import PuntoVenta
from distribucion.models import Carga, CargaLinea, EstadoCarga, Vehiculo
from distribucion.workflow import estado_unico_vehiculo
from facturacion.models import EstadoTurnoCaja, FormaPago, MovimientoCaja, TurnoCaja
from facturacion.services import en_camion
from libros.cierre_automatico import ejecutar_cierre_automatico_jornada
from libros.models import CierreDiario, EstadoCierreDiario
from productos.models import Producto

User = get_user_model()


class SimulacionDosSemanasCierreAutomaticoTests(TestCase):
    """
    Simula 14 días consecutivos de operación en Depósito Olanchito forzando:
    - Camiones que no regresan a tiempo (en_ruta, pendiente_chequeo_salida, regreso_pendiente_chequeo)
    - Cajas que quedan abiertas sin cierre
    - Cierres diarios no ejecutados
    - Excepciones explícitas (mantener_abierto_siguiente_dia=True)
    Verifica que cada día arranque limpio desde 0 y que el inventario/arqueo pendiente se conserve.
    """

    def setUp(self):
        call_command("seed_roles")
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia"},
        )
        self.user = User.objects.create_user(
            username="gerencia_sim",
            password="pass1234",
            role=self.role_gerencia,
            is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

        self.punto = PuntoVenta.objects.create(code="PV-SIM", name="Sala Simulación", activo=True)
        self.bodega = ubicacion_default()
        self.producto = Producto.objects.create(
            codigo="POLLO-SIM",
            nombre="Pollo Simulación",
            unidad="LB",
            precio_base=Decimal("48.00"),
            costo_ultimo=Decimal("33.00"),
            activo=True,
        )
        Existencia.objects.create(
            ubicacion=self.bodega,
            producto=self.producto,
            lote="L-SIM",
            cantidad=Decimal("5000.000"),
            costo_unitario=Decimal("33.00"),
        )
        self.camion1 = Vehiculo.objects.create(
            codigo="SIM-01",
            nombre="Camión Sim 1",
            ruta_predeterminada="olanchito",
            vendedor=self.user,
            activo=True,
        )
        self.camion2 = Vehiculo.objects.create(
            codigo="SIM-02",
            nombre="Camión Sim 2",
            ruta_predeterminada="valle_arriba",
            vendedor=self.user,
            activo=True,
        )
        for v in (self.camion1, self.camion2):
            Ubicacion.objects.get_or_create(
                codigo=f"VEH-{v.codigo}",
                defaults={
                    "nombre": v.nombre,
                    "tipo": TipoUbicacion.VEHICULO,
                    "vehiculo": v,
                    "activa": True,
                },
            )

    def test_simulacion_14_dias_rutas_y_cajas_olvidadas(self):
        fecha_inicio = date(2026, 12, 1)
        tz = timezone.get_current_timezone()

        cargas_auto_cerradas = []
        cajas_auto_cerradas = []

        for dia_idx in range(14):
            dia_actual = fecha_inicio + timedelta(days=dia_idx)
            dia_siguiente = dia_actual + timedelta(days=1)

            # 1. Camión 1: sale a ruta con 20 LB y NO regresa a tiempo
            estado_forzado = (
                EstadoCarga.PENDIENTE_CHEQUEO_SALIDA
                if dia_idx % 3 == 0
                else EstadoCarga.EN_RUTA
            )
            c1 = Carga.objects.create(
                vehiculo=self.camion1,
                fecha=dia_actual,
                estado=estado_forzado,
                chequeo_salida_aprobado=(estado_forzado == EstadoCarga.EN_RUTA),
                creado_por=self.user,
            )
            l1 = CargaLinea.objects.create(
                carga=c1,
                producto=self.producto,
                lote="L-SIM",
                cantidad=Decimal("20.000"),
            )
            cargas_auto_cerradas.append((c1, l1))

            # 2. Camión 2: los días pares queda sin regreso pero con excepción el día 6
            mantener_c2 = dia_idx == 6
            c2 = Carga.objects.create(
                vehiculo=self.camion2,
                fecha=dia_actual,
                estado=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
                chequeo_salida_aprobado=True,
                mantener_abierto_siguiente_dia=mantener_c2,
                creado_por=self.user,
            )
            l2 = CargaLinea.objects.create(
                carga=c2,
                producto=self.producto,
                lote="L-SIM",
                cantidad=Decimal("10.000"),
            )
            if not mantener_c2:
                cargas_auto_cerradas.append((c2, l2))

            # 3. Caja abierta en dia_actual con movimiento y SIN cierre manual
            turno = TurnoCaja.objects.create(
                punto=self.punto,
                usuario_apertura=self.user,
                monto_inicial=Decimal("200.00"),
                estado=EstadoTurnoCaja.ABIERTA,
                mantener_abierto_siguiente_dia=(dia_idx == 10),
            )
            TurnoCaja.objects.filter(pk=turno.pk).update(
                fecha_apertura=timezone.make_aware(datetime.combine(dia_actual, time(8, 0)), tz)
            )
            MovimientoCaja.objects.create(
                turno=turno,
                tipo="ingreso_venta",
                forma=FormaPago.EFECTIVO,
                monto=Decimal("150.00"),
                creado_por=self.user,
            )
            if dia_idx != 10:
                cajas_auto_cerradas.append(turno)

            # 4. Cambio de día -> Cierre automático a medianoche para dia_siguiente
            res = ejecutar_cierre_automatico_jornada(hoy=dia_siguiente, origen="SIM_2_SEMANAS")

            # Verificar Camión 1 liberado y disponible para dia_siguiente
            c1.refresh_from_db()
            self.assertEqual(c1.estado, EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO)
            st1 = estado_unico_vehiculo(self.camion1)
            self.assertEqual(st1["codigo"], "disponible")
            self.assertFalse(st1["alerta_24h"])

            # Verificar Camión 2: respetó excepción el día 6, cerrado los demás días
            c2.refresh_from_db()
            if mantener_c2:
                self.assertEqual(c2.estado, EstadoCarga.REGRESO_PENDIENTE_CHEQUEO)
                # Cerrar manualmente para poder crear la carga del día 7
                c2.estado = EstadoCarga.CERRADA
                c2.save(update_fields=["estado"])
            else:
                self.assertEqual(c2.estado, EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO)

            # Verificar Caja: respetó excepción el día 10, cerrada automáticamente los demás días
            turno.refresh_from_db()
            if dia_idx == 10:
                self.assertEqual(turno.estado, EstadoTurnoCaja.ABIERTA)
                # Cerrar manualmente para que el día 11 pueda abrir caja nueva
                turno.estado = EstadoTurnoCaja.CERRADA
                turno.save(update_fields=["estado"])
            else:
                self.assertEqual(turno.estado, EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE)
                self.assertEqual(turno.efectivo_esperado, Decimal("350.00"))
                self.assertFalse(
                    TurnoCaja.objects.filter(punto=self.punto, estado=EstadoTurnoCaja.ABIERTA).exists()
                )

            # Verificar CierreDiario generado automáticamente
            cierre = CierreDiario.objects.filter(fecha=dia_actual).first()
            self.assertIsNotNone(cierre)
            self.assertEqual(cierre.estado, EstadoCierreDiario.AUTOMATICO_PENDIENTE)
            self.assertTrue(cierre.cierre_automatico)
            self.assertIn(dia_actual.isoformat(), res["cierres_diarios_generados"])

        # Al final de las 2 semanas:
        # 1) Ninguna carga auto-cerrada perdió su inventario pendiente
        for _carga, linea in cargas_auto_cerradas:
            _d, _v, pendiente = en_camion(linea)
            self.assertGreater(pendiente, Decimal("0.000"))

        # 2) Bodega abre jornada y puede confirmar regreso de una carga antigua (ej. día 1) sin problema
        JornadaBodega.objects.create(
            fecha=date(2026, 12, 15),
            abierta_por=self.user,
            estado=EstadoJornadaBodega.ABIERTA,
        )
        primera_carga, primera_linea = cargas_auto_cerradas[0]
        resp_ret = self.client.post(
            "/api/distribucion/retornos/",
            {
                "carga_id": primera_carga.id,
                "lineas": [{"linea_id": primera_linea.id, "regresado": "20.000"}],
            },
            format="json",
        )
        self.assertEqual(resp_ret.status_code, 201, resp_ret.data)
        primera_carga.refresh_from_db()
        self.assertEqual(primera_carga.estado, EstadoCarga.CERRADA)

        # 3) Administración (segundo usuario por segregación de funciones) concilia una caja auto-cerrada antigua
        primera_caja = cajas_auto_cerradas[0]
        auditor = User.objects.create_user(
            username="gerente_conciliador_sim",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.client.force_authenticate(user=auditor)
        resp_conc = self.client.post(
            f"/api/caja/turnos/{primera_caja.id}/conciliar/",
            {"efectivo_contado": "350.00", "notas_cierre": "Conciliada tras 2 semanas"},
            format="json",
        )
        self.client.force_authenticate(user=self.user)
        self.assertEqual(resp_conc.status_code, 200, resp_conc.data)
        primera_caja.refresh_from_db()
        self.assertEqual(primera_caja.estado, EstadoTurnoCaja.CERRADA)
