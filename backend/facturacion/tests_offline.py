import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from bodega.models import AlertaStockOffline, Existencia, Ubicacion
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, CargaLinea, EstadoCarga, Vehiculo
from facturacion.models import Factura
from productos.models import Categoria, Producto, UnidadMedida

User = get_user_model()


class OfflineSyncTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_superuser(
            username="cajero_offline",
            email="cajero@example.com",
            password="pass1234",
        )
        self.client.force_authenticate(user=self.user)

        self.punto = PuntoVenta.objects.create(name="PDV Central")
        self.ubicacion = Ubicacion.objects.create(
            nombre="Sala PDV Central",
            codigo="UB-PDV-01",
            tipo="punto_venta",
            punto_venta=self.punto,
        )
        self.cliente = Cliente.objects.create(
            punto=self.punto,
            codigo="CLI-001",
            nombre="Cliente Prueba",
            rtn="08011990123456",
            dias_credito=30,
            limite_credito=Decimal("5000.00"),
        )
        self.categoria = Categoria.objects.create(nombre="Pollo")
        self.producto = Producto.objects.create(
            codigo="PROD-001",
            nombre="Pollo Entero",
            categoria=self.categoria,
            unidad=UnidadMedida.LIBRA,
        )
        self.existencia = Existencia.objects.create(
            ubicacion=self.ubicacion,
            producto=self.producto,
            cantidad=Decimal("10.000"),
        )

    def test_health_endpoint(self):
        anon = APIClient()
        resp = anon.get("/api/health/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})

    def test_idempotent_factura_client_uuid(self):
        c_uuid = str(uuid.uuid4())
        payload = {
            "client_uuid": c_uuid,
            "is_offline_sync": True,
            "punto_id": self.punto.id,
            "cliente_id": self.cliente.id,
            "fecha": timezone.localdate().isoformat(),
            "lineas": [
                {
                    "existencia_id": self.existencia.id,
                    "cantidad": "3.000",
                    "precio_unitario": "50.00",
                }
            ],
            "pagos": [{"forma": "transferencia", "monto": "172.50"}],
        }

        resp1 = self.client.post("/api/facturacion/facturas/", payload, format="json")
        self.assertEqual(resp1.status_code, 201, resp1.data)
        factura_id = resp1.data["factura_id"]

        resp2 = self.client.post("/api/facturacion/facturas/", payload, format="json")
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.data["factura_id"], factura_id)
        self.assertTrue(resp2.data.get("idempotent"))

        self.assertEqual(Factura.objects.filter(client_uuid=c_uuid).count(), 1)
        self.existencia.refresh_from_db()
        self.assertEqual(self.existencia.cantidad, Decimal("7.000"))

    def test_offline_stock_tolerance_and_alert(self):
        c_uuid = str(uuid.uuid4())
        payload = {
            "client_uuid": c_uuid,
            "is_offline_sync": True,
            "punto_id": self.punto.id,
            "cliente_id": self.cliente.id,
            "fecha": timezone.localdate().isoformat(),
            "lineas": [
                {
                    "existencia_id": self.existencia.id,
                    "cantidad": "15.000",
                    "precio_unitario": "50.00",
                }
            ],
            "pagos": [{"forma": "transferencia", "monto": "862.50"}],
        }

        resp = self.client.post("/api/facturacion/facturas/", payload, format="json")
        self.assertEqual(resp.status_code, 201)
        factura = Factura.objects.get(pk=resp.data["factura_id"])

        self.existencia.refresh_from_db()
        self.assertEqual(self.existencia.cantidad, Decimal("-5.000"))

        alerta = AlertaStockOffline.objects.filter(factura=factura, producto=self.producto).first()
        self.assertIsNotNone(alerta)
        self.assertIn("Diferencia de stock en venta offline", alerta.mensaje)
        self.assertIn(self.producto.nombre, alerta.mensaje)
        self.assertIn(factura.codigo, alerta.mensaje)
        self.assertEqual(alerta.diferencia, Decimal("5.000"))

    def test_idempotent_ruta_factura_client_uuid(self):
        self.cliente.vendedor = self.user
        self.cliente.save(update_fields=["vendedor"])
        vehiculo = Vehiculo.objects.create(
            codigo="VH-IDEM",
            nombre="Camión Idempotente",
            placa="HND-0001",
            vendedor=self.user,
        )
        carga = Carga.objects.create(
            vehiculo=vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            creado_por=self.user,
        )
        carga_linea = CargaLinea.objects.create(
            carga=carga,
            producto=self.producto,
            cantidad=Decimal("10.000"),
            lote="L-IDEM",
        )
        c_uuid = str(uuid.uuid4())
        payload = {
            "client_uuid": c_uuid,
            "cliente_id": self.cliente.id,
            "fecha": timezone.localdate().isoformat(),
            "lineas": [
                {
                    "carga_linea_id": carga_linea.id,
                    "cantidad": "2.000",
                    "precio_unitario": "50.00",
                }
            ],
            "pagos": [{"forma": "transferencia", "monto": "115.00"}],
        }

        resp1 = self.client.post("/api/facturacion/ruta/", payload, format="json")
        self.assertEqual(resp1.status_code, 201, resp1.data)
        factura_id = resp1.data["factura_id"]

        resp2 = self.client.post("/api/facturacion/ruta/", payload, format="json")
        self.assertEqual(resp2.status_code, 200, resp2.data)
        self.assertEqual(resp2.data["factura_id"], factura_id)
        self.assertTrue(resp2.data.get("idempotent"))
        self.assertEqual(Factura.objects.filter(client_uuid=c_uuid).count(), 1)

    def test_posible_duplicado_humano_409_y_confirmar(self):
        payload_1 = {
            "client_uuid": str(uuid.uuid4()),
            "punto_id": self.punto.id,
            "cliente_id": self.cliente.id,
            "fecha": timezone.localdate().isoformat(),
            "lineas": [
                {
                    "existencia_id": self.existencia.id,
                    "cantidad": "2.000",
                    "precio_unitario": "50.00",
                }
            ],
            "pagos": [{"forma": "transferencia", "monto": "115.00"}],
        }
        resp1 = self.client.post("/api/facturacion/facturas/", payload_1, format="json")
        self.assertEqual(resp1.status_code, 201, resp1.data)

        uuid_2 = str(uuid.uuid4())
        payload_2 = {**payload_1, "client_uuid": uuid_2}
        resp_dup = self.client.post("/api/facturacion/facturas/", payload_2, format="json")
        self.assertEqual(resp_dup.status_code, 409, resp_dup.data)
        self.assertEqual(resp_dup.data.get("code"), "POSIBLE_DUPLICADO")

        resp_confirm = self.client.post(
            "/api/facturacion/facturas/",
            {**payload_2, "confirmar_duplicado": True},
            format="json",
        )
        self.assertEqual(resp_confirm.status_code, 201, resp_confirm.data)
        self.assertNotEqual(resp_confirm.data["factura_id"], resp1.data["factura_id"])
        self.assertEqual(Factura.objects.filter(cliente=self.cliente).count(), 2)
