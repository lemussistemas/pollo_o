import io
from datetime import datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import User
from accounts.seed import DEMO_PASSWORD, seed

from .models import Equipo, PuntoVenta


def tiny_png():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
    return SimpleUploadedFile("equipo.png", buffer.getvalue(), content_type="image/png")


class ClienteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.punto = PuntoVenta.objects.get(code="pulperias")

    def login(self, username):
        client = APIClient()
        response = client.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        return client

    def payload(self, **extra):
        data = {
            "nombre": "Pulpería El Parque",
            "rtn": "08011990123456",
            "telefono": "99990000",
            "zona": "24_de_mayo",
            "ruta": "olanchito",
            "direccion": "Suyapa",
            "punto_id": self.punto.pk,
            "dia_ruta": "lunes",
            "latitud": "14.090000",
            "longitud": "-87.190000",
        }
        data.update(extra)
        return data

    def client_form(self, **extra):
        modelo = extra.pop("equipo_modelo", "Congelador horizontal Fogel")
        data = self.payload(**extra)
        data.update(
            {
                "equipo_modelo": modelo,
                "equipo_placa": "PR-1001",
                "equipo_latitud": "15.481697",
                "equipo_longitud": "-86.571930",
                "equipo_ubicacion": "Local",
                "equipo_foto": tiny_png(),
            }
        )
        return data

    def test_facturacion_creates_client_without_credit(self):
        client = self.login("facturacion")
        missing = client.post("/api/clientes/", self.payload(telefono=""), format="json")
        self.assertEqual(missing.status_code, 400, missing.content)

        created = client.post("/api/clientes/", self.client_form(), format="multipart")
        self.assertEqual(created.status_code, 201, created.content)
        self.assertFalse(created.data["credito_habilitado"])
        self.assertEqual(created.data["equipos"][0]["modelo"], "Congelador horizontal Fogel")
        self.assertEqual(created.data["equipos"][0]["placa"], "PR-1001")
        self.assertTrue(created.data["equipos"][0]["foto"].endswith(".png"))
        self.assertTrue(created.data["es_nuevo"])
        self.assertEqual(created.data["punto"]["code"], "pulperias")

        denied = client.patch(
            f"/api/clientes/{created.data['id']}/",
            {"credito_habilitado": True, "limite_credito": "1500.00"},
            format="json",
        )
        self.assertEqual(denied.status_code, 400, denied.content)
        self.assertIn("gerencia", str(denied.data).lower())

    def test_gerencia_authorizes_credit_with_a_limit(self):
        client = self.login("gerencia")
        created = client.post(
            "/api/clientes/",
            self.client_form(nombre="Abarrotería Central", credito_habilitado=True),
            format="multipart",
        )
        self.assertEqual(created.status_code, 400, created.content)

        created = client.post(
            "/api/clientes/",
            self.client_form(
                nombre="Abarrotería Central",
                credito_habilitado=True,
                limite_credito="2500.00",
            ),
            format="multipart",
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertTrue(created.data["credito_habilitado"])
        self.assertEqual(created.data["limite_credito"], "2500.00")
        self.assertEqual(created.data["credito_autorizado_por"]["id"], User.objects.get(username="gerencia").pk)

    def test_vendedor_only_sees_assigned_clients(self):
        manager = self.login("facturacion")
        seller = User.objects.get(username="vendedor")
        own = manager.post("/api/clientes/", self.client_form(vendedor_id=seller.pk), format="multipart")
        other = manager.post("/api/clientes/", self.client_form(nombre="Otro cliente"), format="multipart")
        self.assertEqual(own.status_code, 201, own.content)
        self.assertEqual(other.status_code, 201, other.content)

        route = self.login("vendedor")
        listing = route.get("/api/clientes/")
        self.assertEqual(listing.status_code, 200, listing.content)
        names = [item["nombre"] for item in listing.data["results"]]
        self.assertIn("Pulpería El Parque", names)
        self.assertNotIn("Otro cliente", names)
        hidden = route.get(f"/api/clientes/{other.data['id']}/")
        self.assertEqual(hidden.status_code, 404)

    def test_withdrawn_equipment_locks_its_location(self):
        client = self.login("facturacion")
        created = client.post("/api/clientes/", self.client_form(nombre="Cliente con equipo"), format="multipart")
        cliente_id = created.data["id"]
        equipo = client.post(
            f"/api/clientes/{cliente_id}/equipos/",
            {
                "modelo": "Congelador 1",
                "placa": "AB1234",
                "ubicacion": "Suyapa",
                "latitud": "15.480000",
                "longitud": "-86.570000",
                "foto": tiny_png(),
            },
            format="multipart",
        )
        self.assertEqual(equipo.status_code, 201, equipo.content)
        self.assertTrue(equipo.data["foto"].endswith(".png"))

        withdrawn = client.patch(
            f"/api/clientes/{cliente_id}/equipos/{equipo.data['id']}/",
            {"estado": "retirado"},
            format="json",
        )
        self.assertEqual(withdrawn.status_code, 200, withdrawn.content)
        self.assertTrue(withdrawn.data["ubicacion_bloqueada"])
        self.assertEqual(withdrawn.data["ubicacion"], "Suyapa")

        moved = client.patch(
            f"/api/clientes/{cliente_id}/equipos/{equipo.data['id']}/",
            {"ubicacion": "Otra colonia"},
            format="json",
        )
        self.assertEqual(moved.status_code, 400, moved.content)
        self.assertEqual(Equipo.objects.get(pk=equipo.data["id"]).ubicacion, "Suyapa")

    def test_contador_can_read_clients_but_not_create_them(self):
        self.login("facturacion").post("/api/clientes/", self.client_form(), format="multipart")
        contador = self.login("contador")
        listing = contador.get("/api/clientes/")
        self.assertEqual(listing.status_code, 200)
        self.assertGreaterEqual(listing.data["count"], 1)
        denied = contador.post("/api/clientes/", self.payload(nombre="No debe"), format="json")
        self.assertEqual(denied.status_code, 403)

    def test_assigned_equipment_is_grouped_by_client(self):
        from decimal import Decimal
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from openpyxl import Workbook

        from clientes.equipo_import import _coord, _money, import_equipo

        self.assertEqual(_coord("-86571086", "lon"), Decimal("-86.571086"))
        self.assertEqual(_coord("15422977", "lat"), Decimal("15.422977"))
        self.assertEqual(_coord("86,571930.", "lon"), Decimal("-86.571930"))
        self.assertIsNone(_coord("1544898", "lon"))
        self.assertEqual(_money("L. 358,027,32"), Decimal("358027.32"))
        self.assertEqual(_money("L. 54,071.23"), Decimal("54071.23"))
        self.assertEqual(_money("L. 70560,02"), Decimal("70560.02"))

        book = Workbook()
        sheet = book.active
        sheet.append(
            [
                "Fecha de entrega",
                "Codigo de cliente",
                "Nombre de Data",
                "Nombre4",
                "ID Supervisor",
                "Municipio",
                "Región",
                "Descripcion del equipo",
                "Marca",
                "Modelo",
                "Serie",
                "SKU Corto",
                "INV",
                "Estatus Toma Fisica 2026",
                "Nombre del cliente final",
                "Latitud",
                "Longitud",
                "Fecha de Instalación",
                "Fecha de la venta",
                "LEN de la venta",
                "Venta $",
                "Comentarios",
            ]
        )
        sheet.append(
            [
                datetime(2022, 5, 7),
                "1027700",
                "ELISEO CASTRO",
                "DEPOSITO REY OLANCHITO",
                "JOSE ANTONIO FLORES",
                "OLANCHITO",
                "YORO",
                "CONGELADOR:HORIZONTAL;CH-21;FOGEL",
                "FOGEL",
                "CH-21",
                "2410110445",
                "46450",
                None,
                "Si",
                "sala de ventas",
                15.484245,
                -86.571086,
                datetime(2023, 5, 12),
                datetime(2026, 8, 10),
                None,
                "L. 35,205.53",
                None,
            ]
        )
        sheet.append(
            [
                datetime(2022, 5, 7),
                "1027700",
                "ELISEO CASTRO",
                "DEPOSITO REY OLANCHITO",
                "JOSE ANTONIO FLORES",
                "OLANCHITO",
                "YORO",
                "FREIDORA DEAN GAS SR142GP",
                "SECOSUEMP",
                "GAS SR142GP",
                "2507MA0432",
                "48592",
                None,
                "Pendiente",
                "joel sanchez",
                None,
                None,
                "ENVIO 05-11-26",
                None,
                None,
                None,
                None,
            ]
        )
        with TemporaryDirectory() as folder:
            path = Path(folder) / "equipo.xlsx"
            book.save(path)
            self.assertEqual(import_equipo(path), 2)

        client = self.login("gerencia")
        report = client.get("/api/equipo/")
        self.assertEqual(report.status_code, 200, report.content)
        self.assertEqual(report.data["resumen"]["equipos"], 2)
        self.assertEqual(report.data["resumen"]["confirmados"], 1)
        self.assertEqual(report.data["resumen"]["pendientes"], 1)
        names = [group["cliente"] for group in report.data["grupos"]]
        self.assertEqual(names, ["Joel Sanchez", "Sala de ventas"])
        sala = report.data["grupos"][1]["equipos"][0]
        self.assertEqual(sala["sku"], "46450")
        self.assertEqual(sala["venta"], "35205.53")
        self.assertEqual(sala["toma"], "confirmado")
        self.assertEqual(sala["latitud"], "15.484245")
        self.assertEqual(sala["longitud"], "-86.571086")
        self.assertEqual(report.data["resumen"]["georreferenciados"], 1)
        self.assertEqual(report.data["resumen"]["sin_coordenadas"], 1)
        pending = report.data["grupos"][0]["equipos"][0]
        self.assertEqual(pending["nota_instalacion"], "ENVIO 05-11-26")
        self.assertIsNone(pending["fecha_instalacion"])
        self.assertEqual(pending["ubicacion"], "Sin coordenadas")
        self.assertEqual(sala["ubicacion"], "15.484245, -86.571086")
