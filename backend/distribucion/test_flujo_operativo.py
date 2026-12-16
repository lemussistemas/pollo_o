import uuid
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role
from accounts.seed import seed
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega
from clientes.models import Cliente, PuntoVenta
from distribucion.models import (
    Carga,
    EncargoGerencia,
    EstadoCarga,
    EstadoEncargo,
    EstadoSolicitudCarga,
    HistorialTransicion,
    SolicitudCarga,
    TipoVehiculo,
    Vehiculo,
)
from distribucion.services import despachar
from distribucion.workflow import estado_unico_vehiculo
from facturacion.models import Factura, RangoFiscal, TipoFiscal
from productos.models import Producto

User = get_user_model()


class FlujoOperativoYCAITests(TestCase):
    def setUp(self):
        seed()
        self.rol_gerencia = Role.objects.get(code="gerencia")
        self.rol_bodega = Role.objects.get(code="inventario")
        self.rol_vendedor = Role.objects.get(code="vendedor")
        self.gerencia = User.objects.create_user(username="ger_t", password="pw", role=self.rol_gerencia)
        self.bodega = User.objects.create_user(username="bod_t", password="pw", role=self.rol_bodega)
        self.vendedor = User.objects.create_user(username="ven_t", password="pw", role=self.rol_vendedor)

        self.vehiculo = Vehiculo.objects.create(
            codigo="cam-test-1",
            nombre="Camión Prueba 1",
            tipo=TipoVehiculo.CAMION,
            ruta_predeterminada="olanchito",
            vendedor=self.vendedor,
            activo=True,
        )
        self.producto = Producto.objects.create(
            codigo="0101",
            nombre="Alitas Frescas",
            unidad="libra",
            tipo_impuesto="exento",
            precio_base=Decimal("55.00"),
            activo=True,
        )
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)
        self.existencia = Existencia.objects.create(
            producto=self.producto,
            lote="L-TEST-1",
            fecha_vencimiento=date(2027, 6, 30),
            cantidad=Decimal("100.000"),
        )
        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="ruta_foranea",
            defaults={"name": "Ruta foránea", "sort_order": 1},
        )
        self.cliente = Cliente.objects.create(
            codigo="0001",
            nombre="Pulpería Central",
            punto=self.punto,
            vendedor=self.vendedor,
            telefono="9999-1111",
            zona="centro",
            ruta="olanchito",
            activo=True,
        )

    def _client_for(self, user):
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def test_flujo_completo_solicitud_gerencia_bodega_android_regreso(self):
        # 0. Vehículo inicialmente Disponible
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "disponible")

        # 1. Vendedor crea solicitud de carga (NO descuenta bodega)
        ven_api = self._client_for(self.vendedor)
        sol_uuid = str(uuid.uuid4())
        res = ven_api.post(
            "/api/mobile/v1/requests/",
            {
                "mobile_uuid": sol_uuid,
                "ruta_solicitada": "olanchito",
                "modalidad_jornada": "ruta_comercial",
                "fecha_solicitada": "2026-11-27",
                "observaciones": "Salida temprana",
                "items": [{"producto_id": self.producto.id, "cantidad": "30"}],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        sol_id = res.data["request"]["id"]
        self.existencia.refresh_from_db()
        self.assertEqual(self.existencia.cantidad, Decimal("100.000"))  # NO descontado!
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "pendiente_aprobacion")

        # Idempotencia de solicitud móvil
        res_dup = ven_api.post(
            "/api/mobile/v1/requests/",
            {
                "mobile_uuid": sol_uuid,
                "items": [{"producto_id": self.producto.id, "cantidad": "30"}],
            },
            format="json",
        )
        self.assertEqual(res_dup.status_code, 200)
        self.assertEqual(res_dup.data["status"], "already_processed")

        # 2. Vendedor NO puede auto-aprobar
        res_forb = ven_api.post(
            f"/api/distribucion/solicitudes/{sol_id}/decidir/",
            {"decision": "aprobar"},
            format="json",
        )
        self.assertEqual(res_forb.status_code, 403)

        # 3. Gerencia aprueba, ajusta cantidad (30 -> 25) y cambia ruta a valle_arriba (AÚN NO descuenta bodega)
        ger_api = self._client_for(self.gerencia)
        ger_api.post("/api/caja/turnos/", {"punto_id": self.punto.id, "fondo_inicial": "500.00"}, format="json")
        res_aprob = ger_api.post(
            f"/api/distribucion/solicitudes/{sol_id}/decidir/",
            {
                "decision": "aprobar",
                "ruta_aprobada": "valle_arriba",
                "instrucciones_gerencia": "Atender clientes de Valle Arriba primero",
                "lineas": [{"producto_id": self.producto.id, "cantidad_aprobada": "25"}],
            },
            format="json",
        )
        self.assertEqual(res_aprob.status_code, 200, res_aprob.data)
        self.assertEqual(res_aprob.data["solicitud"]["estado"], EstadoSolicitudCarga.APROBADA)
        self.assertEqual(res_aprob.data["solicitud"]["ruta_aprobada"], "valle_arriba")
        self.existencia.refresh_from_db()
        self.assertEqual(self.existencia.cantidad, Decimal("100.000"))  # Aún NO descontado!
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "aprobada_pendiente_bodega")

        # 4. Bodega chequea salida física (confirma 24 LB) -> descuenta bodega y pasa a EN_RUTA
        bod_api = self._client_for(self.bodega)
        sol = SolicitudCarga.objects.get(pk=sol_id)
        linea_sol_id = sol.lineas.first().id
        res_sal = bod_api.post(
            f"/api/distribucion/solicitudes/{sol_id}/chequear-salida/",
            {
                "notas_bodega": "Cargado físicamente 24 LB",
                "lineas": [{"linea_id": linea_sol_id, "cantidad_preparada": "24"}],
            },
            format="json",
        )
        self.assertEqual(res_sal.status_code, 200, res_sal.data)
        carga_id = res_sal.data["carga_id"]
        self.existencia.refresh_from_db()
        self.assertEqual(self.existencia.cantidad, Decimal("76.000"))  # 100 - 24 = 76!
        st = estado_unico_vehiculo(self.vehiculo)
        self.assertEqual(st["codigo"], "en_ruta")
        self.assertEqual(st["ruta_autorizada"], "valle_arriba")

        # 5. Vendedor finaliza ruta desde Android -> pasa a regreso_pendiente_chequeo (NO Disponible!)
        fin_uuid = str(uuid.uuid4())
        res_fin = ven_api.post(
            f"/api/mobile/v1/transfers/{carga_id}/finish/",
            {
                "finish_uuid": fin_uuid,
                "observaciones": "Regreso completo sin novedades",
                "inventario_restante": [{"producto_id": self.producto.id, "cantidad": "24.000"}],
            },
            format="json",
        )
        self.assertEqual(res_fin.status_code, 200, res_fin.data)
        self.assertEqual(res_fin.data["status"], "regreso_pendiente_chequeo")
        self.assertFalse(res_fin.data["already_processed"])
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "regreso_pendiente_chequeo")

        # Reintento idempotente con mismo finish_uuid
        res_fin_2 = ven_api.post(
            f"/api/mobile/v1/transfers/{carga_id}/finish/",
            {"finish_uuid": fin_uuid, "observaciones": "Reintento"},
            format="json",
        )
        self.assertEqual(res_fin_2.status_code, 200)
        self.assertTrue(res_fin_2.data["already_processed"])

        # Web Chequeos muestra la carga en pendiente_regreso (NO en en_ruta!)
        res_ch = bod_api.get("/api/distribucion/chequeos/")
        self.assertEqual(res_ch.status_code, 200)
        self.assertEqual(len(res_ch.data["pendiente_regreso"]), 1)
        self.assertEqual(res_ch.data["pendiente_regreso"][0]["id"], carga_id)
        self.assertEqual(len(res_ch.data["en_ruta"]), 0)

        # 6. Bodega aprueba regreso físico (22 bien, 2 dañadas) -> cierra carga y libera camión a Disponible!
        carga = Carga.objects.get(pk=carga_id)
        carga_linea_id = carga.lineas.first().id
        res_ret = bod_api.post(
            "/api/distribucion/retornos/",
            {
                "carga_id": carga_id,
                "lineas": [{"linea_id": carga_linea_id, "regresado": "22.000"}],
            },
            format="json",
        )
        self.assertEqual(res_ret.status_code, 201, res_ret.data)
        carga.refresh_from_db()
        self.assertEqual(carga.estado, EstadoCarga.CERRADA)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "disponible")
        # Stock bodega: 76 + 22 devueltas en buen estado = 98
        self.existencia.refresh_from_db()
        self.assertEqual(self.existencia.cantidad, Decimal("98.000"))

        # Verificar trazabilidad completa en HistorialTransicion
        self.assertGreaterEqual(HistorialTransicion.objects.count(), 5)

    def test_encargos_gerencia_y_permisos(self):
        ger_api = self._client_for(self.gerencia)
        ger_api.post("/api/caja/turnos/", {"punto_id": self.punto.id, "fondo_inicial": "500.00"}, format="json")
        ven_api = self._client_for(self.vendedor)

        res = ger_api.post(
            "/api/distribucion/encargos/",
            {
                "asunto": "Entregar muestras especiales en Sabá",
                "vendedor_id": self.vendedor.id,
                "vehiculo_id": self.vehiculo.id,
                "ruta_destino": "Sabá",
                "fecha_prevista": "2026-11-27",
                "instrucciones": "Confirmar recepción con firma",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        enc_id = res.data["encargo"]["id"]

        # Vendedor consulta sus encargos en móvil
        res_list = ven_api.get("/api/mobile/v1/tasks/")
        self.assertEqual(res_list.status_code, 200)
        self.assertEqual(len(res_list.data["results"]), 1)

        # Vendedor NO puede cancelar
        res_cancel = ven_api.post(f"/api/mobile/v1/tasks/{enc_id}/status/", {"estado": "cancelado"}, format="json")
        self.assertEqual(res_cancel.status_code, 403)

        # Vendedor marca recibido -> completado con resultado
        res_rec = ven_api.post(f"/api/mobile/v1/tasks/{enc_id}/status/", {"estado": "recibido"}, format="json")
        self.assertEqual(res_rec.status_code, 200)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "en_encargo_gerencia")

        res_done = ven_api.post(
            f"/api/mobile/v1/tasks/{enc_id}/status/",
            {"estado": "completado", "resultado": "Entregado y firmado sin novedad"},
            format="json",
        )
        self.assertEqual(res_done.status_code, 200)
        self.assertEqual(res_done.data["task"]["estado"], EstadoEncargo.COMPLETADO)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["codigo"], "disponible")

    def test_facturacion_selector_cai_y_no_cai(self):
        from django.utils import timezone

        hoy = timezone.localdate()
        hoy_str = hoy.isoformat()
        # Preparar carga y despacho al punto para facturar en PDV
        carga = Carga.objects.create(vehiculo=self.vehiculo, fecha=hoy, estado=EstadoCarga.EN_RUTA)
        from distribucion.services import agregar_linea

        cl = agregar_linea(carga, self.existencia.id, Decimal("20.000"), self.bodega)
        desp = despachar(carga, self.punto, cl.id, Decimal("10.000"), self.bodega)
        dl = desp.lineas.first()

        ger_api = self._client_for(self.gerencia)
        ger_api.post("/api/caja/turnos/", {"punto_id": self.punto.id, "fondo_inicial": "500.00"}, format="json")

        # 1. Por defecto (sin lleva_cai) -> Comprobante interno SIN CAI
        res_no_cai = ger_api.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy_str,
                "lineas": [{"despacho_linea_id": dl.id, "cantidad": "2"}],
                "pagos": [{"forma": "efectivo", "monto": "110.00"}],
            },
            format="json",
        )
        self.assertEqual(res_no_cai.status_code, 201, res_no_cai.data)
        f1 = Factura.objects.get(pk=res_no_cai.data["factura_id"])
        self.assertFalse(f1.lleva_cai)
        self.assertFalse(f1.es_documento_fiscal)
        self.assertEqual(f1.tipo_fiscal, "COMPROBANTE_INTERNO")
        self.assertEqual(f1.cai, "")

        # 2. lleva_cai=True SIN rango fiscal -> bloqueado con mensaje claro
        res_block = ger_api.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy_str,
                "lleva_cai": True,
                "lineas": [{"despacho_linea_id": dl.id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "55.00"}],
            },
            format="json",
        )
        self.assertEqual(res_block.status_code, 400)
        self.assertIn("CAI", str(res_block.data))

        # 3. Crear RangoFiscal válido de Depósito Olanchito
        rango = RangoFiscal.objects.create(
            punto=self.punto,
            tipo=TipoFiscal.FACTURA,
            serie="001-001-01",
            cai="ABC123-DEF456-GHI789-JKL012-MNO345-PQ",
            fecha_limite=hoy + timedelta(days=365),
            desde=1,
            hasta=100,
            siguiente=1,
            activo=True,
        )

        # 4. Con rango activo, si lleva_cai=False NO consume correlativo CAI!
        res_no_cai_2 = ger_api.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy_str,
                "lleva_cai": False,
                "lineas": [{"despacho_linea_id": dl.id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "55.00"}],
            },
            format="json",
        )
        self.assertEqual(res_no_cai_2.status_code, 201)
        rango.refresh_from_db()
        self.assertEqual(rango.siguiente, 1)  # NO consumió CAI!

        # 5. Con rango activo y lleva_cai=True SÍ asigna CAI y consume correlativo
        res_cai = ger_api.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy_str,
                "lleva_cai": True,
                "lineas": [{"despacho_linea_id": dl.id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "55.00"}],
            },
            format="json",
        )
        self.assertEqual(res_cai.status_code, 201, res_cai.data)
        f_cai = Factura.objects.get(pk=res_cai.data["factura_id"])
        self.assertTrue(f_cai.lleva_cai)
        self.assertTrue(f_cai.es_documento_fiscal)
        self.assertEqual(f_cai.numero, "00000001")
        self.assertEqual(f_cai.cai, rango.cai)
        rango.refresh_from_db()
        self.assertEqual(rango.siguiente, 2)

        # 6. Con rango vencido, lleva_cai=True se bloquea
        rango.fecha_limite = hoy - timedelta(days=10)
        rango.save(update_fields=["fecha_limite"])
        res_exp = ger_api.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy_str,
                "lleva_cai": True,
                "lineas": [{"despacho_linea_id": dl.id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "55.00"}],
            },
            format="json",
        )
        self.assertEqual(res_exp.status_code, 400)
        self.assertIn("venció", str(res_exp.data))

    def test_multiples_cargas_mismo_dia_tras_cerrar_anterior(self):
        from django.utils import timezone
        from bodega.models import EstadoJornadaBodega, JornadaBodega
        from distribucion.services import regresar
        from distribucion.workflow import (
            chequear_y_despachar_solicitud,
            crear_solicitud_carga,
            estado_unico_vehiculo,
            revisar_solicitud_gerencia,
        )

        JornadaBodega.objects.create(estado=EstadoJornadaBodega.ABIERTA)
        hoy = timezone.localdate()

        # 1. Primera solicitud y carga del día
        sol1, _ = crear_solicitud_carga(
            vendedor=self.vendedor,
            vehiculo=self.vehiculo,
            ruta_solicitada="olanchito",
            fecha_solicitada=hoy,
            items=[{"producto_id": self.producto.id, "cantidad": "10"}],
        )
        revisar_solicitud_gerencia(solicitud=sol1, decision="aprobar", usuario=self.gerencia)
        sol1, carga1 = chequear_y_despachar_solicitud(solicitud=sol1, usuario=self.bodega)
        self.assertEqual(carga1.estado, EstadoCarga.EN_RUTA)

        # Mientras carga1 siga abierta, una 2da solicitud NO puede despacharse todavía
        sol2, _ = crear_solicitud_carga(
            vendedor=self.vendedor,
            vehiculo=self.vehiculo,
            ruta_solicitada="olanchito",
            fecha_solicitada=hoy,
            items=[{"producto_id": self.producto.id, "cantidad": "5"}],
        )
        revisar_solicitud_gerencia(solicitud=sol2, decision="aprobar", usuario=self.gerencia)
        from distribucion.workflow import WorkflowError

        with self.assertRaises(WorkflowError):
            chequear_y_despachar_solicitud(solicitud=sol2, usuario=self.bodega)

        # 2. Regresa carga1 y se cierra
        cl1 = carga1.lineas.first()
        regresar(carga1, {cl1.id: Decimal("10")}, self.bodega)
        carga1.refresh_from_db()
        self.assertEqual(carga1.estado, EstadoCarga.CERRADA)

        # 3. Ahora SÍ se puede despachar la 2da carga el MISMO día!
        sol2, carga2 = chequear_y_despachar_solicitud(solicitud=sol2, usuario=self.bodega)
        self.assertNotEqual(carga2.id, carga1.id)
        self.assertEqual(carga2.fecha, hoy)
        self.assertEqual(carga2.estado, EstadoCarga.EN_RUTA)
        self.assertEqual(Carga.objects.filter(vehiculo=self.vehiculo, fecha=hoy).count(), 2)
        self.assertEqual(estado_unico_vehiculo(self.vehiculo)["carga_id"], carga2.id)

        # 4. Cerrar carga2 y abrir una 3ra carga directa desde /api/distribucion/cargas/
        cl2 = carga2.lineas.first()
        regresar(carga2, {cl2.id: Decimal("5")}, self.bodega)
        bod_api = self._client_for(self.bodega)
        res3 = bod_api.post(
            "/api/distribucion/cargas/",
            {"vehiculo_id": self.vehiculo.id, "fecha": hoy.isoformat()},
            format="json",
        )
        self.assertEqual(res3.status_code, 201, res3.content)
        self.assertNotEqual(res3.data["id"], carga2.id)
        self.assertEqual(Carga.objects.filter(vehiculo=self.vehiculo, fecha=hoy).count(), 3)
