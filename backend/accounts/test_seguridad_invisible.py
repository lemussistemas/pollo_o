import io
import json
import os
from unittest.mock import patch

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from bodega.gemini_invoice import analizar_factura_con_gemini
from clientes.serializers import EquipoWriteSerializer
from config.file_validation import (
    COMPROBANTE_EXTENSIONS,
    MAX_EQUIPO_PHOTO_BYTES,
    SPREADSHEET_EXTENSIONS,
    validate_uploaded_file,
)

from .models import User
from .seed import DEMO_PASSWORD, seed

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
JPG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP_BYTES = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
XLSX_BYTES = b"PK\x03\x04\x14\x00\x00\x00\x08\x00dummy-xlsx-zip-header"
CSV_BYTES = b"codigo,nombre\nP-01,Pollo Entero\n"


class _OversizedNoReadFile:
    """Simula un archivo >15 MB cuyo .read() falla si se intenta leer antes de validar .size."""

    def __init__(self, name="grande.jpg", size=16 * 1024 * 1024):
        self.name = name
        self.size = size
        self.content_type = "image/jpeg"

    def read(self, *_args, **_kwargs):
        raise AssertionError("No se debe leer el archivo a memoria si excede el límite de tamaño.")

    def tell(self):
        return 0

    def seek(self, _pos):
        return 0


class _FakeUrlopenResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class SeguridadInvisibleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()

    def _login_gerencia(self):
        client = APIClient()
        resp = client.post(
            "/api/auth/login/",
            {"username": "gerencia", "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        return client

    def test_flujos_normales_y_admin_default(self):
        client = self._login_gerencia()

        me = client.get("/api/auth/me/")
        self.assertEqual(me.status_code, 200)

        sistema = client.get("/api/sistema/")
        self.assertEqual(sistema.status_code, 200)

        self.assertEqual(settings.ADMIN_URL, "admin/")
        admin_resp = self.client.get("/admin/")
        self.assertIn(admin_resp.status_code, (200, 302))

    def test_validador_acepta_formatos_legitimos_y_preserva_puntero(self):
        validos = [
            ("voucher.jpg", JPG_BYTES, COMPROBANTE_EXTENSIONS, ".jpg"),
            ("voucher.png", PNG_BYTES, COMPROBANTE_EXTENSIONS, ".png"),
            ("voucher.webp", WEBP_BYTES, COMPROBANTE_EXTENSIONS, ".webp"),
            ("voucher.pdf", PDF_BYTES, COMPROBANTE_EXTENSIONS, ".pdf"),
            ("catalogo.xlsx", XLSX_BYTES, SPREADSHEET_EXTENSIONS, ".xlsx"),
            ("catalogo.csv", CSV_BYTES, SPREADSHEET_EXTENSIONS, ".csv"),
        ]
        for filename, content, allowed, expected_ext in validos:
            buf = io.BytesIO(content)
            buf.name = filename
            buf.size = len(content)
            ext = validate_uploaded_file(buf, allowed_extensions=allowed)
            self.assertEqual(ext, expected_ext)
            self.assertEqual(buf.tell(), 0)

    def test_validador_rechaza_corruptos_y_tamano_excedido_sin_leer(self):
        corruptos = [
            ("fake.jpg", b"no soy una imagen jpg", COMPROBANTE_EXTENSIONS),
            ("fake.pdf", PNG_BYTES, COMPROBANTE_EXTENSIONS),
            ("fake.xlsx", b"texto plano no es zip", SPREADSHEET_EXTENSIONS),
            ("bad.csv", b"MZ\x00\x01ejecutable", SPREADSHEET_EXTENSIONS),
            ("script.exe", b"MZ\x90\x00", COMPROBANTE_EXTENSIONS),
        ]
        for filename, content, allowed in corruptos:
            buf = io.BytesIO(content)
            buf.name = filename
            buf.size = len(content)
            with self.assertRaises(ValidationError):
                validate_uploaded_file(buf, allowed_extensions=allowed)

        oversized = _OversizedNoReadFile()
        with self.assertRaises(ValidationError):
            validate_uploaded_file(oversized, allowed_extensions=COMPROBANTE_EXTENSIONS)

    def test_endpoint_importar_catalogo_rechaza_corrupto_y_oversize_con_400(self):
        client = APIClient()
        gerencia = User.objects.get(username="gerencia")
        client.force_authenticate(user=gerencia)

        corrupt_xlsx = SimpleUploadedFile(
            "productos.xlsx",
            b"contenido-corrupto-no-zip",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp_corrupt = client.post(
            "/api/productos/importar/vista-previa/",
            {"archivo": corrupt_xlsx},
            format="multipart",
        )
        self.assertEqual(resp_corrupt.status_code, 400)

        oversize_csv = SimpleUploadedFile(
            "grande.csv",
            b"codigo,nombre\n" + (b"A,B\n" * (4 * 1024 * 1024)),
            content_type="text/csv",
        )
        self.assertGreater(oversize_csv.size, 15 * 1024 * 1024)
        resp_big = client.post(
            "/api/productos/importar/vista-previa/",
            {"archivo": oversize_csv},
            format="multipart",
        )
        self.assertEqual(resp_big.status_code, 400)

        valid_csv = SimpleUploadedFile("ok.csv", CSV_BYTES, content_type="text/csv")
        resp_ok = client.post(
            "/api/productos/importar/vista-previa/",
            {"archivo": valid_csv},
            format="multipart",
        )
        self.assertNotEqual(resp_ok.status_code, 500)

    def test_equipo_foto_rechaza_mas_de_10_mb(self):
        serializer = EquipoWriteSerializer()
        oversized_photo = _OversizedNoReadFile(
            name="equipo.jpg",
            size=MAX_EQUIPO_PHOTO_BYTES + 1,
        )
        with self.assertRaises(ValidationError):
            serializer.validate_foto(oversized_photo)

    def test_gemini_envia_api_key_en_header_y_valida_archivo(self):
        captured = {}

        def fake_urlopen(req, timeout=45):
            captured["url"] = req.full_url
            captured["api_key_header"] = req.get_header("X-goog-api-key")
            return _FakeUrlopenResponse(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "proveedor": "Avicola Demo",
                                                "proveedor_rtn": "",
                                                "numero_factura": "FAC-001",
                                                "fecha": "2026-12-16",
                                                "condicion_pago": "contado",
                                                "cestas": 0,
                                                "total_factura": 100.0,
                                                "nota": "",
                                                "lineas": [],
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                }
            )

        valid_png = SimpleUploadedFile("factura.png", PNG_BYTES, content_type="image/png")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "clave-secreta-prueba"}):
            with patch("bodega.gemini_invoice.urllib.request.urlopen", side_effect=fake_urlopen):
                res = analizar_factura_con_gemini(valid_png)

        self.assertTrue(res["ok"], res)
        self.assertNotIn("key=", captured["url"])
        self.assertNotIn("clave-secreta-prueba", captured["url"])
        self.assertEqual(captured["api_key_header"], "clave-secreta-prueba")

        with patch.dict(os.environ, {"GEMINI_API_KEY": "clave-secreta-prueba"}):
            res_big = analizar_factura_con_gemini(_OversizedNoReadFile(name="fac.pdf", size=16 * 1024 * 1024))
            self.assertFalse(res_big["ok"])

            bad_pdf = SimpleUploadedFile("fac.pdf", b"no-es-pdf", content_type="application/pdf")
            res_bad = analizar_factura_con_gemini(bad_pdf)
            self.assertFalse(res_bad["ok"])
