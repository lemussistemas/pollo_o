import uuid
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog, Role
from accounts.seed import seed
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega
from clientes.models import Cliente, PuntoVenta
from distribucion.models import (
    Carga,
    EstadoCarga,
    HistorialTransicion,
    LiquidacionRuta,
    Retorno,
    TipoVehiculo,
    Vehiculo,
)
from distribucion.services import agregar_linea
from distribucion.workflow import estado_unico_vehiculo
from facturacion.models import Factura, TurnoCaja
from libros.models import PartidaContable
from productos.models import Producto

User = get_user_model()


class CierreRutaYContabilidadMovilTests(TestCase):
    def setUp(self):
        seed()
        self.rol_admin = Role.objects.get(code="admin")
        self.rol_gerencia = Role.objects.get(code="gerencia")
        self.rol_bodega = Role.objects.get(code="inventario")
        self.rol_vendedor = Role.objects.get(code="vendedor")

        self.admin = User.objects.create_user(username="adm_cr", password="pw", role=self.rol_admin)
        self.gerencia = User.objects.create_user(username="ger_cr", password="pw", role=self.rol_gerencia)
        self.bodega = User.objects.create_user(username="bod_cr", password="pw", role=self.rol_bodega)
        self.vendedor = User.objects.create_user(username="ven_cr", password="pw", role=self.rol_vendedor)

        self.vehiculo = Vehiculo.objects.create(
            codigo="cam-cr-1",
            nombre="Camión Cierre Test",
            tipo=TipoVehiculo.CAMION,
            ruta_predeterminada="olanchito",
            vendedor=self.vendedor,
            activo=True,
        )
        self.producto = Producto.objects.create(
            codigo="0901",
            nombre="Pechuga Fresca Test",
            unidad="libra",
            tipo_impuesto="gravado_15",
            precio_base=Decimal("80.00"),
            precio_minimo=Decimal("70.00"),
            activo=True,
        )
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)
        self.existencia = Existencia.objects.create(
            producto=self.producto,
            lote="L-CR-1",
            fecha_vencimiento=date(2027, 6, 30),
            cantidad=Decimal("100.000"),
            costo_unitario=Decimal("45.00"),
        )
        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="ruta_foranea",
            defaults={"name": "Ruta foránea", "sort_order": 1},
        )
        self.cliente = Cliente.objects.create(
            codigo="9001",
            nombre="Pulpería El Sol",
            punto=self.punto,
            vendedor=self.vendedor,
            telefono="9999-2222",
            zona="centro",
            ruta="olanchito",
            activo=True,
        )

        # Carga activa en ruta con existencia transferida al camión (sin TurnoCaja abierto)
        self.carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            chequeo_salida_aprobado=True,
            chequeo_salida_por=self.bodega,
            chequeo_salida_en=timezone.now(),
            ruta_autorizada="olanchito",
            creado_por=self.bodega,
        )
        self.carga_linea = agregar_linea(self.carga, self.existencia.id, Decimal("30.000"), self.bodega)

    def _client_for(self, user):
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def _mobile_invoice_payload(self, invoice_uuid):
        return {
            "uuid": str(invoice_uuid),
            "vehiculo_id": self.vehiculo.id,
            "carga_id": self.carga.id,
            "cliente_id": self.cliente.id,
            "forma_pago": "efectivo",
            "fecha": timezone.localdate().isoformat(),
            "emitida_local_en": timezone.now().isoformat(),
            "secuencia_local": 1,
            "dispositivo_id": "android-test-01",
            "lleva_cai": False,
            "lineas": [
                {
                    "carga_linea_id": self.carga_linea.id,
                    "producto_id": self.producto.id,
                    "codigo_producto": self.producto.codigo,
                    "descripcion": self.producto.nombre,
                    "unidad_medida": "LB",
                    "libras": "5.000",
                    "cantidad": "5.000",
                    "precio_unitario": "80.00",
                    "descuento": "0.00",
                }
            ],
        }

    def test_venta_movil_crea_factura_y_partida_contable_balanceada(self):
        # Confirmar que NO hay TurnoCaja abierto y aun así funciona la venta móvil
        self.assertEqual(TurnoCaja.objects.filter(estado="abierto").count(), 0)

        ven_api = self._client_for(self.vendedor)
        invoice_uuid = uuid.uuid4()
        payload = self._mobile_invoice_payload(invoice_uuid)

        res = ven_api.post("/api/mobile/v1/invoices/", payload, format="json")
        self.assertEqual(res.status_code, 201, res.data)

        # Verificar contrato JSON esperado por la APK Android
        self.assertEqual(res.data["uuid"], str(invoice_uuid))
        self.assertEqual(res.data["status"], "synced")
        self.assertIsNotNone(res.data["factura_id"])
        self.assertTrue(bool(res.data["codigo"]))
        self.assertIn("estado_sincronizacion", res.data)
        self.assertIn("es_documento_fiscal", res.data)
        self.assertIn("recibido_en", res.data)
        self.assertIn("message", res.data)
        self.assertIsNone(res.data["reason"])

        factura = Factura.objects.get(pk=res.data["factura_id"])
        self.assertEqual(factura.mobile_uuid, invoice_uuid)

        partidas = PartidaContable.objects.filter(clave_unica=f"factura:{factura.pk}")
        self.assertEqual(partidas.count(), 1)
        partida = partidas.first()
        self.assertEqual(partida.origen_modulo, "facturacion")
        self.assertEqual(partida.origen_evento, "venta_emitida")
        self.assertGreater(partida.total_debe, Decimal("0.00"))
        self.assertEqual(partida.total_debe, partida.total_haber)

        lineas = list(partida.lineas.all())
        self.assertGreater(len(lineas), 0)
        self.assertEqual(sum(l.debe for l in lineas), partida.total_debe)
        self.assertEqual(sum(l.haber for l in lineas), partida.total_haber)

    def test_reintento_offline_no_duplica_factura_ni_partida(self):
        ven_api = self._client_for(self.vendedor)
        invoice_uuid = uuid.uuid4()
        payload = self._mobile_invoice_payload(invoice_uuid)

        res1 = ven_api.post("/api/mobile/v1/invoices/", payload, format="json")
        self.assertEqual(res1.status_code, 201, res1.data)
        factura_id = res1.data["factura_id"]

        # Reintento offline con el mismo UUID
        res2 = ven_api.post("/api/mobile/v1/invoices/", payload, format="json")
        self.assertEqual(res2.status_code, 200, res2.data)
        self.assertEqual(res2.data["uuid"], str(invoice_uuid))
        self.assertEqual(res2.data["status"], "already_synced")
        self.assertEqual(res2.data["factura_id"], factura_id)
        self.assertEqual(res2.data["codigo"], res1.data["codigo"])
        self.assertIsNone(res2.data["reason"])

        self.assertEqual(Factura.objects.filter(mobile_uuid=invoice_uuid).count(), 1)
        self.assertEqual(PartidaContable.objects.filter(clave_unica=f"factura:{factura_id}").count(), 1)

    def test_gerencia_y_admin_cierran_ruta_activa_y_roles_no_autorizados_reciben_403(self):
        url = f"/api/distribucion/cargas/{self.carga.id}/cerrar-gerencia/"

        # Roles no autorizados (vendedor y bodega) reciben 403
        for usr in (self.vendedor, self.bodega):
            res_forb = self._client_for(usr).post(url, {"motivo": "Intento no autorizado"}, format="json")
            self.assertEqual(res_forb.status_code, 403)

        self.carga.refresh_from_db()
        self.assertEqual(self.carga.estado, EstadoCarga.EN_RUTA)

        # Gerencia cierra ruta activa -> pasa a regreso_pendiente_chequeo
        res_ger = self._client_for(self.gerencia).post(
            url,
            {"motivo": "Jornada finalizada por Gerencia"},
            format="json",
        )
        self.assertEqual(res_ger.status_code, 200, res_ger.data)
        self.assertEqual(res_ger.data["status"], "regreso_pendiente_chequeo")
        self.assertEqual(res_ger.data["estado"], EstadoCarga.REGRESO_PENDIENTE_CHEQUEO)
        self.assertTrue(res_ger.data["changed"])
        self.assertTrue(res_ger.data["cerrado_por_gerencia"])

        self.carga.refresh_from_db()
        self.assertEqual(self.carga.estado, EstadoCarga.REGRESO_PENDIENTE_CHEQUEO)
        self.assertEqual(self.carga.regreso_declarado_por_id, self.gerencia.id)
        self.assertIsNotNone(self.carga.regreso_declarado_en)
        self.assertTrue(self.carga.declaracion_regreso.get("cerrado_por_gerencia"))
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "regreso_pendiente_chequeo")

        # Auditoría registrada en HistorialTransicion y AuditLog
        self.assertTrue(
            HistorialTransicion.objects.filter(
                entidad="carga",
                entidad_id=self.carga.id,
                estado_anterior=EstadoCarga.EN_RUTA,
                estado_nuevo=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
                usuario=self.gerencia,
            ).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(
                usuario=self.gerencia,
                modulo="DISTRIBUCION",
                accion="RUTA_CERRADA_GERENCIA",
                referencia=f"CARGA-{self.carga.id}",
            ).exists()
        )

        # Admin también está autorizado sobre otra carga activa
        carga_admin = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            chequeo_salida_aprobado=True,
            creado_por=self.bodega,
        )
        res_adm = self._client_for(self.admin).post(
            f"/api/distribucion/cargas/{carga_admin.id}/cerrar-gerencia/",
            {"motivo": "Cierre por Admin"},
            format="json",
        )
        self.assertEqual(res_adm.status_code, 200, res_adm.data)
        carga_admin.refresh_from_db()
        self.assertEqual(carga_admin.estado, EstadoCarga.REGRESO_PENDIENTE_CHEQUEO)

        # No permite cerrar cargas cerradas, anuladas o ya liquidadas
        carga_cerrada = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.CERRADA,
            creado_por=self.bodega,
        )
        res_cerrada = self._client_for(self.gerencia).post(
            f"/api/distribucion/cargas/{carga_cerrada.id}/cerrar-gerencia/",
            {},
            format="json",
        )
        self.assertEqual(res_cerrada.status_code, 400)

        carga_cancelada = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.CANCELADA,
            creado_por=self.bodega,
        )
        res_cancelada = self._client_for(self.gerencia).post(
            f"/api/distribucion/cargas/{carga_cancelada.id}/cerrar-gerencia/",
            {},
            format="json",
        )
        self.assertEqual(res_cancelada.status_code, 400)

        carga_con_retorno = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            creado_por=self.bodega,
        )
        Retorno.objects.create(carga=carga_con_retorno, creado_por=self.bodega)
        LiquidacionRuta.objects.create(carga=carga_con_retorno, creado_por=self.bodega)
        res_ret = self._client_for(self.gerencia).post(
            f"/api/distribucion/cargas/{carga_con_retorno.id}/cerrar-gerencia/",
            {},
            format="json",
        )
        self.assertEqual(res_ret.status_code, 400)
