import io
import json
import zipfile

import openpyxl
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from accounts.seed import seed


class RespaldoCierreZipTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()

    def test_gerencia_descarga_zip_con_excel_multihoja_y_json(self):
        gerencia = User.objects.get(username="gerencia")
        client = APIClient()
        client.force_authenticate(user=gerencia)

        fecha = "2026-12-16"
        resp = client.get(f"/api/cierre-dia/respaldo-contable/?fecha={fecha}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/zip")
        self.assertIn(
            f'filename="respaldo_deposito_olanchito_{fecha}.zip"',
            resp["Content-Disposition"],
        )

        zf = zipfile.ZipFile(io.BytesIO(resp.content))
        names = set(zf.namelist())
        excel_name = f"contabilidad_deposito_olanchito_{fecha}.xlsx"
        self.assertEqual(names, {excel_name, "respaldo_datos.json"})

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
        for sheet_name in expected_sheets:
            ws = wb[sheet_name]
            first_row = [cell.value for cell in ws[1]]
            self.assertTrue(any(first_row), f"Hoja {sheet_name} sin encabezados.")

        payload = json.loads(zf.read("respaldo_datos.json").decode("utf-8"))
        for key in (
            "meta",
            "resumen_cierre",
            "ventas",
            "compras",
            "inventario",
            "cxc_pendientes",
            "cxp_pendientes",
            "libro_diario",
            "balanza_comprobacion",
            "estado_resultados",
            "balance_general",
        ):
            self.assertIn(key, payload)
        self.assertEqual(payload["meta"]["fecha_corte"], fecha)

    def test_roles_operativos_no_pueden_descargar_respaldo(self):
        for username in ("vendedor", "facturacion"):
            user = User.objects.get(username=username)
            client = APIClient()
            client.force_authenticate(user=user)
            resp = client.get("/api/cierre-dia/respaldo-contable/?fecha=2026-12-16")
            self.assertEqual(resp.status_code, 403)
