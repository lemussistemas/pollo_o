import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from openpyxl import Workbook, load_workbook
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import Role
from bodega.models import Existencia, KardexMovimiento, Ubicacion
from clientes.models import Cliente, PuntoVenta
from libros.cargas_masivas import TIPOS_IMPORTACION
from libros.models import HistorialImportacion, Proveedor
from productos.models import Producto

User = get_user_model()


def _build_xlsx(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class CargasMasivasTestCase(TestCase):
    def setUp(self):
        self.role_admin, _ = Role.objects.get_or_create(
            code="admin",
            defaults={"name": "Administrador", "description": "Admin"},
        )
        self.user = User.objects.create_user(
            username="admin_import",
            password="Password123!",
            role=self.role_admin,
            is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.pv, _ = PuntoVenta.objects.get_or_create(
            code="pv-central",
            defaults={"name": "Punto Central", "activo": True},
        )
        self.ub, _ = Ubicacion.objects.get_or_create(
            codigo="bodega-principal",
            defaults={"nombre": "Bodega Principal", "activa": True},
        )

    def test_descarga_plantillas_xlsx(self):
        for tipo, spec in TIPOS_IMPORTACION.items():
            resp = self.client.get(f"/api/importaciones/plantilla/{tipo}/")
            self.assertEqual(resp.status_code, status.HTTP_200_OK)
            self.assertIn(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                resp["Content-Type"],
            )
            wb = load_workbook(io.BytesIO(resp.content), read_only=True, data_only=True)
            ws = wb.active
            rows = list(ws.iter_rows(values_only=True))
            wb.close()
            self.assertGreaterEqual(len(rows), 2)
            self.assertEqual(list(rows[0]), spec["columnas"])

    def test_validacion_dry_run_detecta_errores_y_duplicados_sin_escribir_bd(self):
        Producto.objects.create(codigo="P-EXISTE", nombre="Producto Existente", precio_base="50.00")

        headers = TIPOS_IMPORTACION["productos"]["columnas"]
        rows = [
            ["P-001", "Pollo Entero", "AVICOLA", "libra", "exento", "55.00", "40.00", "10", "", ""],
            ["", "Sin Codigo", "AVICOLA", "unidad", "exento", "20.00", "10.00", "5", "", ""],
            ["P-002", "Precio Malo", "AVICOLA", "unidad", "isv_15", "abc", "-5", "1", "", ""],
            ["P-001", "Duplicado Archivo", "AVICOLA", "unidad", "isv_15", "30.00", "20.00", "2", "", ""],
            ["P-EXISTE", "Duplicado BD", "AVICOLA", "unidad", "isv_15", "60.00", "45.00", "5", "", ""],
        ]
        excel_bytes = _build_xlsx(headers, rows)
        upload = SimpleUploadedFile(
            "productos_test.xlsx",
            excel_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        resp = self.client.post(
            "/api/importaciones/validar/",
            {"tipo": "productos", "modo_duplicados": "omitir", "archivo": upload},
            format="multipart",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.json()
        self.assertEqual(data["resumen"]["total_filas"], 5)
        self.assertEqual(data["resumen"]["validas"], 1)
        self.assertEqual(data["resumen"]["con_errores"], 3)
        self.assertEqual(data["resumen"]["duplicados"], 2)

        # Dry-run no debe escribir nada en la base de datos
        self.assertEqual(Producto.objects.count(), 1)
        self.assertEqual(HistorialImportacion.objects.count(), 0)

        # Verificar detalle por fila
        fila_2 = next(f for f in data["filas"] if f["fila"] == 3)
        self.assertEqual(fila_2["estado"], "error")
        self.assertTrue(any("codigo" in e for e in fila_2["errores"]))

        fila_3 = next(f for f in data["filas"] if f["fila"] == 4)
        self.assertEqual(fila_3["estado"], "error")
        self.assertTrue(any("precio_base" in e for e in fila_3["errores"]))

    def test_ejecucion_idempotente_omitir_y_actualizar_productos(self):
        headers = TIPOS_IMPORTACION["productos"]["columnas"]
        rows = [
            ["P-100", "Alitas Picantes", "COCINADOS", "unidad", "isv_15", "95.00", "70.00", "15", "", "Toledo"],
            ["", "Fila Mala Ignorada", "COCINADOS", "unidad", "isv_15", "10.00", "5.00", "1", "", ""],
        ]
        excel_bytes = _build_xlsx(headers, rows)

        # Primera ejecución: inserta P-100, ignora fila con error
        upload1 = SimpleUploadedFile(
            "productos_lote1.xlsx",
            excel_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp1 = self.client.post(
            "/api/importaciones/ejecutar/",
            {"tipo": "productos", "modo_duplicados": "omitir", "archivo": upload1},
            format="multipart",
        )
        self.assertEqual(resp1.status_code, status.HTTP_200_OK)
        self.assertEqual(resp1.json()["resumen"]["insertados"], 1)
        self.assertEqual(resp1.json()["resumen"]["errores"], 1)
        self.assertEqual(Producto.objects.filter(codigo="P-100").count(), 1)

        # Segunda ejecución en modo omitir: idempotente, no duplica
        upload2 = SimpleUploadedFile(
            "productos_lote1.xlsx",
            excel_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp2 = self.client.post(
            "/api/importaciones/ejecutar/",
            {"tipo": "productos", "modo_duplicados": "omitir", "archivo": upload2},
            format="multipart",
        )
        self.assertEqual(resp2.status_code, status.HTTP_200_OK)
        self.assertEqual(resp2.json()["resumen"]["insertados"], 0)
        self.assertEqual(resp2.json()["resumen"]["omitidos"], 1)
        self.assertEqual(Producto.objects.filter(codigo="P-100").count(), 1)

        # Tercera ejecución en modo actualizar: actualiza precio_base sin duplicar
        rows_update = [
            ["P-100", "Alitas Picantes XL", "COCINADOS", "unidad", "isv_15", "105.00", "75.00", "20", "", "Toledo"],
        ]
        upload3 = SimpleUploadedFile(
            "productos_update.xlsx",
            _build_xlsx(headers, rows_update),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp3 = self.client.post(
            "/api/importaciones/ejecutar/",
            {"tipo": "productos", "modo_duplicados": "actualizar", "archivo": upload3},
            format="multipart",
        )
        self.assertEqual(resp3.status_code, status.HTTP_200_OK)
        self.assertEqual(resp3.json()["resumen"]["actualizados"], 1)
        prod = Producto.objects.get(codigo="P-100")
        self.assertEqual(prod.nombre, "Alitas Picantes XL")
        self.assertEqual(str(prod.precio_base), "105.00")
        self.assertEqual(HistorialImportacion.objects.count(), 3)

    def test_importacion_clientes_proveedores_y_existencias_iniciales(self):
        # Clientes (con RTN duplicado en archivo detectado)
        cli_headers = TIPOS_IMPORTACION["clientes"]["columnas"]
        cli_rows = [
            ["CL-900", "Cliente Uno", "08011999000011", "9999-0001", "pv-central", "", "", "", "lunes", "1", "si", "5000", "15"],
            ["CL-901", "Cliente Duplicado RTN", "08011999000011", "9999-0002", "pv-central", "", "", "", "martes", "1", "no", "", "0"],
        ]
        resp_cli = self.client.post(
            "/api/importaciones/ejecutar/",
            {
                "tipo": "clientes",
                "modo_duplicados": "omitir",
                "archivo": SimpleUploadedFile("clientes.xlsx", _build_xlsx(cli_headers, cli_rows)),
            },
            format="multipart",
        )
        self.assertEqual(resp_cli.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_cli.json()["resumen"]["insertados"], 1)
        self.assertEqual(resp_cli.json()["resumen"]["errores"], 1)
        self.assertTrue(Cliente.objects.filter(codigo="CL-900").exists())

        # Proveedores
        prov_headers = TIPOS_IMPORTACION["proveedores"]["columnas"]
        prov_rows = [
            ["Proveedor Norte", "05019000111222", "Ana Pérez", "2555-1234", "ana@norte.hn", "SPS", "credito", "30", ""],
        ]
        resp_prov = self.client.post(
            "/api/importaciones/ejecutar/",
            {
                "tipo": "proveedores",
                "modo_duplicados": "omitir",
                "archivo": SimpleUploadedFile("proveedores.xlsx", _build_xlsx(prov_headers, prov_rows)),
            },
            format="multipart",
        )
        self.assertEqual(resp_prov.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_prov.json()["resumen"]["insertados"], 1)
        self.assertTrue(Proveedor.objects.filter(nombre="Proveedor Norte").exists())

        # Existencias iniciales
        prod = Producto.objects.create(codigo="P-SALDO", nombre="Muslo de Pollo", costo_ultimo="45.00")
        ex_headers = TIPOS_IMPORTACION["existencias"]["columnas"]
        ex_rows = [
            ["P-SALDO", "bodega-principal", "120.500", "45.00", "L-INI", "2027-01-15", "Saldo inicial"],
        ]
        resp_ex = self.client.post(
            "/api/importaciones/ejecutar/",
            {
                "tipo": "existencias",
                "modo_duplicados": "omitir",
                "archivo": SimpleUploadedFile("existencias.xlsx", _build_xlsx(ex_headers, ex_rows)),
            },
            format="multipart",
        )
        self.assertEqual(resp_ex.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_ex.json()["resumen"]["insertados"], 1)
        ex = Existencia.objects.get(producto=prod, ubicacion=self.ub)
        self.assertEqual(str(ex.cantidad), "120.500")
        self.assertEqual(KardexMovimiento.objects.filter(producto=prod).count(), 1)

        # Historial endpoint
        resp_hist = self.client.get("/api/importaciones/historial/")
        self.assertEqual(resp_hist.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp_hist.json()), 3)
