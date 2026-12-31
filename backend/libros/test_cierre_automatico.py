from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog, Role, RoleCode
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega, TipoUbicacion, Ubicacion
from bodega.services import ubicacion_default
from clientes.models import PuntoVenta
from distribucion.models import (
    Carga,
    CargaLinea,
    EstadoCarga,
    HistorialTransicion,
    Vehiculo,
)
from distribucion.workflow import estado_unico_vehiculo
from facturacion.models import EstadoTurnoCaja, FormaPago, MovimientoCaja, TurnoCaja
from facturacion.services import en_camion
from libros.cierre_automatico import ejecutar_cierre_automatico_jornada
from libros.models import BitacoraContable, CierreDiario, EstadoCierreDiario
from productos.models import Producto

User = get_user_model()


class CierreAutomaticoJornadaTests(TestCase):
    def setUp(self):
        call_command("seed_roles")
        self.role_gerencia, _ = Role.objects.get_or_create(
            code=RoleCode.GERENCIA,
            defaults={"name": "Gerencia"},
        )
        self.user = User.objects.create_user(
            username="gerente_test",
            password="pass1234",
            role=self.role_gerencia,
            is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

        self.punto = PuntoVenta.objects.create(code="PV-TEST", name="Sala Olanchito", activo=True)
        self.bodega = ubicacion_default()
        self.producto = Producto.objects.create(
            codigo="POLLO-01",
            nombre="Pollo Entero",
            unidad="LB",
            precio_base=Decimal("45.00"),
            costo_ultimo=Decimal("32.00"),
            activo=True,
        )
        self.existencia = Existencia.objects.create(
            ubicacion=self.bodega,
            producto=self.producto,
            lote="L-001",
            cantidad=Decimal("100.000"),
            costo_unitario=Decimal("32.00"),
        )
        self.vehiculo = Vehiculo.objects.create(
            codigo="CAM-01",
            nombre="Camión 1",
            ruta_predeterminada="olanchito",
            vendedor=self.user,
            activo=True,
        )
        Ubicacion.objects.get_or_create(
            codigo="VEH-CAM-01",
            defaults={
                "nombre": "Camión 1",
                "tipo": TipoUbicacion.VEHICULO,
                "vehiculo": self.vehiculo,
                "activa": True,
            },
        )
        self.hoy = timezone.localdate()
        self.ayer = self.hoy - timedelta(days=1)

    def test_cierre_automatico_camion_no_bloquea_y_conserva_inventario(self):
        carga_ayer = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=self.ayer,
            estado=EstadoCarga.EN_RUTA,
            chequeo_salida_aprobado=True,
            creado_por=self.user,
        )
        # Simular carga antigua (>24h)
        Carga.objects.filter(pk=carga_ayer.pk).update(
            creado_en=timezone.now() - timedelta(hours=30)
        )
        linea = CargaLinea.objects.create(
            carga=carga_ayer,
            producto=self.producto,
            lote="L-001",
            cantidad=Decimal("25.000"),
        )

        res = ejecutar_cierre_automatico_jornada(hoy=self.hoy, origen="TEST")
        self.assertIn(carga_ayer.id, res["cargas_cerradas"])

        carga_ayer.refresh_from_db()
        self.assertEqual(carga_ayer.estado, EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO)
        self.assertTrue(carga_ayer.cierre_automatico)
        self.assertIsNotNone(carga_ayer.cierre_automatico_en)

        # Vehículo queda disponible hoy y sin alerta_24h
        st = estado_unico_vehiculo(self.vehiculo)
        self.assertEqual(st["codigo"], "disponible")
        self.assertFalse(st["alerta_24h"])

        # Inventario en camión sigue intacto en cola de revisión
        _desp, _vend, pendiente = en_camion(linea)
        self.assertEqual(pendiente, Decimal("25.000"))

        # Aparece en la cola de revisión de chequeos
        resp_chequeos = self.client.get("/api/distribucion/chequeos/")
        self.assertEqual(resp_chequeos.status_code, 200)
        pend_conf_ids = [item["id"] for item in resp_chequeos.data["pendiente_confirmacion_regreso"]]
        self.assertIn(carga_ayer.id, pend_conf_ids)

        # Bodega abre jornada y confirma regreso físico y descarga sobrante
        JornadaBodega.objects.create(
            fecha=self.hoy,
            abierta_por=self.user,
            estado=EstadoJornadaBodega.ABIERTA,
        )
        resp_ret = self.client.post(
            "/api/distribucion/retornos/",
            {
                "carga_id": carga_ayer.id,
                "lineas": [{"linea_id": linea.id, "regresado": "25.000"}],
            },
            format="json",
        )
        self.assertEqual(resp_ret.status_code, 201, resp_ret.data)
        carga_ayer.refresh_from_db()
        self.assertEqual(carga_ayer.estado, EstadoCarga.CERRADA)

        # Auditoría y trazabilidad registradas
        self.assertTrue(
            HistorialTransicion.objects.filter(
                entidad="carga",
                entidad_id=carga_ayer.id,
                estado_nuevo=EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
            ).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(accion="CIERRE_AUTOMATICO_CARGA", referencia=f"CARGA-{carga_ayer.id}").exists()
        )

    def test_cierre_automatico_caja_permite_abrir_nueva_hoy_desde_cero(self):
        turno_ayer = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.user,
            monto_inicial=Decimal("500.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )
        TurnoCaja.objects.filter(pk=turno_ayer.pk).update(
            fecha_apertura=timezone.now() - timedelta(days=1)
        )
        MovimientoCaja.objects.create(
            turno=turno_ayer,
            tipo="ingreso_venta",
            forma=FormaPago.EFECTIVO,
            monto=Decimal("250.00"),
            creado_por=self.user,
        )
        MovimientoCaja.objects.create(
            turno=turno_ayer,
            tipo="egreso",
            forma=FormaPago.EFECTIVO,
            monto=Decimal("50.00"),
            nota="Pago hielo",
            creado_por=self.user,
        )

        call_command("cierre_automatico_jornada")

        turno_ayer.refresh_from_db()
        self.assertEqual(turno_ayer.estado, EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE)
        self.assertTrue(turno_ayer.cierre_automatico)
        self.assertEqual(turno_ayer.efectivo_esperado, Decimal("700.00"))
        self.assertEqual(turno_ayer.efectivo_contado, Decimal("700.00"))
        self.assertIn("Cierre automático", turno_ayer.notas_cierre)

        # Con turno en cierre_auto_pendiente, abrir una caja nueva debe bloquearse (400)
        resp_open_blocked = self.client.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "0.00"},
            format="json",
        )
        self.assertEqual(resp_open_blocked.status_code, 400, resp_open_blocked.data)

        # Administración (otro usuario por segregación de funciones) concilia la caja auto-cerrada
        auditor = User.objects.create_user(
            username="gerente_conciliador",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.client.force_authenticate(user=auditor)
        resp_conc = self.client.post(
            f"/api/caja/turnos/{turno_ayer.id}/conciliar/",
            {"efectivo_contado": "690.00", "notas_cierre": "Faltante L 10 en arqueo"},
            format="json",
        )
        self.client.force_authenticate(user=self.user)
        self.assertEqual(resp_conc.status_code, 200, resp_conc.data)
        turno_ayer.refresh_from_db()
        self.assertEqual(turno_ayer.estado, EstadoTurnoCaja.CERRADA)
        self.assertEqual(turno_ayer.diferencia_efectivo, Decimal("-10.00"))

        # Tras conciliar el turno pendiente, sí permite abrir la caja nueva de hoy desde 0 (201)
        resp_open = self.client.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "0.00"},
            format="json",
        )
        self.assertEqual(resp_open.status_code, 201, resp_open.data)
        self.assertEqual(resp_open.data["turno"]["estado"], EstadoTurnoCaja.ABIERTA)

    def test_respeta_flag_mantener_abierto_siguiente_dia(self):
        carga_excepcion = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=self.ayer,
            estado=EstadoCarga.EN_RUTA,
            chequeo_salida_aprobado=True,
            mantener_abierto_siguiente_dia=True,
            creado_por=self.user,
        )
        turno_excepcion = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.user,
            monto_inicial=Decimal("300.00"),
            estado=EstadoTurnoCaja.ABIERTA,
            mantener_abierto_siguiente_dia=True,
        )
        TurnoCaja.objects.filter(pk=turno_excepcion.pk).update(
            fecha_apertura=timezone.now() - timedelta(days=1)
        )

        res = ejecutar_cierre_automatico_jornada(hoy=self.hoy, origen="TEST")
        self.assertEqual(res["cargas_cerradas"], [])
        self.assertEqual(res["cajas_cerradas"], [])

        carga_excepcion.refresh_from_db()
        turno_excepcion.refresh_from_db()
        self.assertEqual(carga_excepcion.estado, EstadoCarga.EN_RUTA)
        self.assertFalse(carga_excepcion.cierre_automatico)
        self.assertEqual(turno_excepcion.estado, EstadoTurnoCaja.ABIERTA)
        self.assertFalse(turno_excepcion.cierre_automatico)

        # También probar los endpoints de toggle
        resp_c = self.client.post(
            f"/api/distribucion/cargas/{carga_excepcion.id}/mantener-abierto/",
            {"mantener_abierto_siguiente_dia": False},
            format="json",
        )
        self.assertEqual(resp_c.status_code, 200)
        self.assertFalse(resp_c.data["mantener_abierto_siguiente_dia"])

        resp_t = self.client.post(
            f"/api/caja/turnos/{turno_excepcion.id}/mantener-abierto/",
            {"mantener_abierto_siguiente_dia": False},
            format="json",
        )
        self.assertEqual(resp_t.status_code, 200)
        self.assertFalse(resp_t.data["turno"]["mantener_abierto_siguiente_dia"])

    def test_cierre_dia_automatico_y_arranque_limpio_en_dashboard(self):
        # Crear carga y caja de ayer sin cerrar (cron no corrió)
        Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=self.ayer,
            estado=EstadoCarga.EN_RUTA,
            chequeo_salida_aprobado=True,
            creado_por=self.user,
        )
        turno_ayer = TurnoCaja.objects.create(
            punto=self.punto,
            usuario_apertura=self.user,
            monto_inicial=Decimal("100.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )
        TurnoCaja.objects.filter(pk=turno_ayer.pk).update(
            fecha_apertura=timezone.now() - timedelta(days=1)
        )

        # Al cargar el dashboard (/api/reportes/empresa/), se dispara la validación automática
        resp_dash = self.client.get("/api/reportes/empresa/")
        self.assertEqual(resp_dash.status_code, 200)

        # CierreDiario de ayer generado en estado automatico_pendiente
        cierre_ayer = CierreDiario.objects.filter(fecha=self.ayer).first()
        self.assertIsNotNone(cierre_ayer)
        self.assertEqual(cierre_ayer.estado, EstadoCierreDiario.AUTOMATICO_PENDIENTE)
        self.assertTrue(cierre_ayer.cierre_automatico)
        self.assertTrue(cierre_ayer.requiere_revision)

        # Panel de cierre diario de hoy arranca limpio en 0 (sin bloqueos de ayer)
        resp_cierre_hoy = self.client.get(f"/api/contabilidad/cierre-dia/?fecha={self.hoy.isoformat()}")
        self.assertEqual(resp_cierre_hoy.status_code, 200)
        checklist = resp_cierre_hoy.data["checklist"]
        self.assertEqual(checklist["cajas_abiertas"], [])
        self.assertEqual(checklist["rutas_sin_liquidar"], [])
        self.assertTrue(checklist["puede_cerrar"])

        # Bitácora contable registró el cierre automático
        self.assertTrue(
            BitacoraContable.objects.filter(
                accion="cierre_automatico_dia",
                referencia=f"CIERRE-{self.ayer:%Y-%m-%d}",
            ).exists()
        )
