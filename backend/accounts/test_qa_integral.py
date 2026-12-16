import io
import json
import zipfile
from datetime import timedelta

import openpyxl
from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import Existencia
from clientes.models import PuntoVenta
from config.file_validation import (
    COMPROBANTE_EXTENSIONS,
    SPREADSHEET_EXTENSIONS,
    validate_uploaded_file,
)
from distribucion.models import Vehiculo
from productos.models import Producto

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
JPG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
XLSX_BYTES = b"PK\x03\x04\x14\x00\x00\x00\x08\x00dummy-xlsx-zip-header"
CSV_BYTES = b"codigo,nombre\nP-QA-01,Pollo QA\n"


class QAIntegralSmokeTests(TestCase):
    """Batería de humo E2E para validar flujos críticos sin tocar db.sqlite3 en disco."""

    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        cache.clear()

    def _login(self, username, password=DEMO_PASSWORD):
        client = APIClient()
        resp = client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        return client, resp

    def test_a_autenticacion_roles_y_credenciales_invalidas(self):
        for username in (
            "gerencia",
            "admin",
            "facturacion",
            "caja_pulperias",
            "caja_bodegas",
            "caja_foranea",
            "caja_opl",
            "vendedor",
        ):
            client, resp = self._login(username)
            self.assertEqual(resp.status_code, 200, f"Login falló para {username}: {resp.content}")
            self.assertIn("access", resp.data)
            self.assertIn("refresh", resp.data)
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
            me = client.get("/api/auth/me/")
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.data["username"], username)
            client.post("/api/auth/logout/", {"refresh": resp.data["refresh"]}, format="json")

        _, bad_resp = self._login("gerencia", password="ClaveIncorrecta123")
        self.assertEqual(bad_resp.status_code, 401)

    def test_b_operacion_pos_facturacion_y_reportes_contables(self):
        inv_client, inv_login = self._login("inventario")
        self.assertEqual(inv_login.status_code, 200, inv_login.content)
        inv_client.credentials(HTTP_AUTHORIZATION=f"Bearer {inv_login.data['access']}")

        pos_client, pos_login = self._login("caja_pulperias")
        self.assertEqual(pos_login.status_code, 200, pos_login.content)
        pos_client.credentials(HTTP_AUTHORIZATION=f"Bearer {pos_login.data['access']}")

        ger_client, ger_login = self._login("gerencia")
        self.assertEqual(ger_login.status_code, 200, ger_login.content)
        ger_client.credentials(HTTP_AUTHORIZATION=f"Bearer {ger_login.data['access']}")

        # Abrir jornada de bodega
        jornada = inv_client.post("/api/bodega/jornada/abrir/", {}, format="json")
        self.assertIn(jornada.status_code, (200, 201), jornada.content)

        # Crear producto, ingresar stock y despachar a punto de venta pulperias
        producto = Producto.objects.create(
            codigo="QA-001",
            nombre="Pechuga QA Integral",
            unidad="libra",
            tipo_impuesto="exento",
            precio_base="50.00",
            controla_lote=True,
        )
        vence = (timezone.localdate() + timedelta(days=7)).isoformat()
        ingreso = inv_client.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "producto_id": producto.id,
                "cantidad": "20",
                "lote": "QA-LOTE-1",
                "fecha_vencimiento": vence,
            },
            format="json",
        )
        self.assertEqual(ingreso.status_code, 201, ingreso.content)

        stock = Existencia.objects.get(producto=producto)
        truck = Vehiculo.objects.get(codigo="camion-1")
        today = timezone.localdate().isoformat()
        carga = inv_client.post(
            "/api/distribucion/cargas/",
            {"vehiculo_id": truck.id, "fecha": today},
            format="json",
        )
        self.assertEqual(carga.status_code, 201, carga.content)

        linea_carga = inv_client.post(
            f"/api/distribucion/cargas/{carga.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "10"},
            format="json",
        )
        self.assertEqual(linea_carga.status_code, 201, linea_carga.content)

        day = inv_client.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(day.status_code, 200, day.content)
        linea_id = next(
            l["id"] for l in day.data["carga"]["lineas"] if l["producto_nombre"] == "Pechuga QA Integral"
        )

        punto = PuntoVenta.objects.get(code="pulperias")
        despacho = inv_client.post(
            "/api/distribucion/despachos/",
            {"carga_id": carga.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "10"},
            format="json",
        )
        self.assertEqual(despacho.status_code, 201, despacho.content)

        # Crear cliente y emitir factura en POS
        cliente = pos_client.post(
            "/api/clientes/",
            {
                "nombre": "Pulpería QA Integral",
                "telefono": "99887766",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": punto.id,
            },
            format="json",
        )
        self.assertEqual(cliente.status_code, 201, cliente.content)

        preview = pos_client.get("/api/facturacion/facturas/", {"punto": punto.id, "cliente": cliente.data["id"]})
        self.assertEqual(preview.status_code, 200, preview.content)
        pendiente = next(
            item for item in preview.data["pendientes"] if item["producto_nombre"] == "Pechuga QA Integral"
        )

        # Abrir turno de caja en Pulperías y emitir factura en POS
        turno = pos_client.post(
            "/api/caja/turnos/",
            {"punto_id": punto.id, "fondo_inicial": "500.00"},
            format="json",
        )
        self.assertIn(turno.status_code, (200, 201), turno.content)

        factura = pos_client.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "fecha": today,
                "lineas": [{"despacho_linea_id": pendiente["id"], "cantidad": "2"}],
                "pagos": [{"forma": "efectivo", "monto": "100.00"}],
            },
            format="json",
        )
        self.assertEqual(factura.status_code, 201, factura.content)
        self.assertIn("factura_id", factura.data)

        historico = pos_client.get("/api/facturacion/historico/")
        self.assertEqual(historico.status_code, 200, historico.content)

        # Reportes contables principales sin errores 500
        for endpoint in (
            "/api/libros/resumen/",
            "/api/reportes/empresa/",
            "/api/contabilidad/cierre-dia/",
            "/api/contabilidad/libro-diario/",
            "/api/contabilidad/balanza/",
            "/api/contabilidad/estado-resultados/",
            "/api/contabilidad/balance-general/",
        ):
            r = ger_client.get(endpoint)
            self.assertEqual(r.status_code, 200, f"Fallo en {endpoint}: {r.status_code} {r.content}")

    def test_c_contratos_apk_mobile_api(self):
        vendedor = User.objects.get(username="vendedor")
        vehiculo = Vehiculo.objects.get(codigo="camion-1")
        vehiculo.vendedor = vendedor
        vehiculo.save(update_fields=["vendedor"])

        client = APIClient()
        login = client.post(
            "/api/mobile/v1/auth/login/",
            {"username": "vendedor", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(login.status_code, 200, login.content)
        for key in ("access", "refresh", "vehiculo_asignado", "punto_venta", "user"):
            self.assertIn(key, login.data)

        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")

        me = client.get("/api/mobile/v1/users/me/")
        self.assertEqual(me.status_code, 200)
        self.assertIn("user", me.data)

        prods = client.get("/api/mobile/v1/products/")
        self.assertEqual(prods.status_code, 200)
        self.assertIsInstance(prods.data.get("results"), list)
        self.assertIn("count", prods.data)

        cats = client.get("/api/mobile/v1/categories/")
        self.assertEqual(cats.status_code, 200)
        self.assertIsInstance(cats.data.get("results"), list)

        custs = client.get("/api/mobile/v1/customers/")
        self.assertEqual(custs.status_code, 200)
        self.assertIsInstance(custs.data.get("results"), list)

        for ep in (
            "/api/mobile/v1/route/config/",
            "/api/mobile/v1/vehicles/assigned/",
            "/api/mobile/v1/inventory/vehicle/",
            "/api/mobile/v1/sync/status/",
        ):
            r = client.get(ep)
            self.assertEqual(r.status_code, 200, f"Fallo en contrato móvil {ep}: {r.content}")

    def test_d_seguridad_fase1_archivos_y_admin_default(self):
        # Validador de archivos válidos
        for name, content, allowed, expected in (
            ("comprobante.jpg", JPG_BYTES, COMPROBANTE_EXTENSIONS, ".jpg"),
            ("comprobante.png", PNG_BYTES, COMPROBANTE_EXTENSIONS, ".png"),
            ("comprobante.pdf", PDF_BYTES, COMPROBANTE_EXTENSIONS, ".pdf"),
            ("planilla.xlsx", XLSX_BYTES, SPREADSHEET_EXTENSIONS, ".xlsx"),
            ("planilla.csv", CSV_BYTES, SPREADSHEET_EXTENSIONS, ".csv"),
        ):
            buf = io.BytesIO(content)
            buf.name = name
            buf.size = len(content)
            self.assertEqual(validate_uploaded_file(buf, allowed_extensions=allowed), expected)

        # Validación HTTP en importación: válido vs corrupto vs >15 MB
        ger_client = APIClient()
        ger_client.force_authenticate(user=User.objects.get(username="gerencia"))

        ok_csv = SimpleUploadedFile("ok.csv", CSV_BYTES, content_type="text/csv")
        resp_ok = ger_client.post("/api/productos/importar/vista-previa/", {"archivo": ok_csv}, format="multipart")
        self.assertNotEqual(resp_ok.status_code, 500)
        self.assertIn(resp_ok.status_code, (200, 400))  # válido sin error 500

        bad_file = SimpleUploadedFile("malo.exe", b"MZ\x90\x00", content_type="application/octet-stream")
        resp_bad = ger_client.post("/api/productos/importar/vista-previa/", {"archivo": bad_file}, format="multipart")
        self.assertEqual(resp_bad.status_code, 400)

        oversize_csv = SimpleUploadedFile(
            "grande.csv",
            b"codigo,nombre\n" + (b"A,B\n" * (4 * 1024 * 1024)),
            content_type="text/csv",
        )
        self.assertGreater(oversize_csv.size, 15 * 1024 * 1024)
        resp_big = ger_client.post("/api/productos/importar/vista-previa/", {"archivo": oversize_csv}, format="multipart")
        self.assertEqual(resp_big.status_code, 400)

        # /admin/ accesible por defecto
        self.assertEqual(settings.ADMIN_URL, "admin/")
        admin_resp = self.client.get("/admin/")
        self.assertIn(admin_resp.status_code, (200, 302))

    def test_e_respaldo_contable_zip_integro(self):
        ger_client = APIClient()
        ger_client.force_authenticate(user=User.objects.get(username="gerencia"))
        fecha = timezone.localdate().isoformat()
        resp = ger_client.get(f"/api/cierre-dia/respaldo-contable/?fecha={fecha}")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp["Content-Type"], "application/zip")

        zf = zipfile.ZipFile(io.BytesIO(resp.content))
        excel_name = f"contabilidad_deposito_olanchito_{fecha}.xlsx"
        self.assertEqual(set(zf.namelist()), {excel_name, "respaldo_datos.json"})

        wb = openpyxl.load_workbook(io.BytesIO(zf.read(excel_name)))
        expected_sheets = [
            "Resumen del Cierre",
            "Ventas y Facturas",
            "Compras",
            "Inventario Actual",
            "CxC Pendientes",
            "CxP Pendientes",
            "Libro Diario",
            "Balanza Comprobacion",
            "Estado de Resultados",
            "Balance General",
        ]
        self.assertEqual(wb.sheetnames, expected_sheets)

        payload = json.loads(zf.read("respaldo_datos.json").decode("utf-8"))
        self.assertEqual(payload["meta"]["fecha_corte"], fecha)
        for key in ("resumen_cierre", "ventas", "compras", "inventario", "libro_diario", "balance_general"):
            self.assertIn(key, payload)
