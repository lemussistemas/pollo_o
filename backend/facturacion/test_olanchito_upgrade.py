from datetime import timedelta
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import Existencia
from clientes.models import Cliente, PuntoVenta, SolicitudCredito
from distribucion.models import Vehiculo
from productos.models import Categoria, Producto


class OlanchitoUpgradeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()

    def login(self, username):
        client = APIClient()
        res = client.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def test_excel_import_preview_exact_codes_duplicates_and_review_flag(self):
        inventario = self.login("inventario")
        csv_content = (
            "DEPOSITO OLANCHITO,,,,,\n"
            "CODIGO,DESCRIPCION,MINIMA,VENTA,EXISTENCIA,\n"
            ",,,,ACTUAL,FISICA\n"
            "0112,ALAS DE POLLO PROG,0,68,42.19,\n"
            "0112,DUPLICADO ALAS,0,68,0,\n"
            "1551,Distribucion de Productos en Olanchito Yoro,0,1.955,-331761.44,\n"
            "3029,BOLSAS PLASTICAS,0,3,-137,\n"
            "1001,POLLO REY ENTERO,0,35,4949.81,\n"
        ).encode("utf-8")

        f1 = SimpleUploadedFile("articulos.csv", csv_content, content_type="text/csv")
        preview = inventario.post("/api/productos/importar/vista-previa/", {"archivo": f1}, format="multipart")
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertEqual(preview.data["resumen"]["a_crear"], 4)
        self.assertEqual(preview.data["resumen"]["duplicados"], 1)
        self.assertEqual(preview.data["resumen"]["existencias_negativas"], 2)
        self.assertGreaterEqual(preview.data["resumen"]["sospechosos"], 2)

        f2 = SimpleUploadedFile("articulos.csv", csv_content, content_type="text/csv")
        confirmed = inventario.post("/api/productos/importar/confirmar/", {"archivo": f2}, format="multipart")
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self.assertEqual(confirmed.data["resultado"]["creados"], 4)
        self.assertEqual(confirmed.data["resultado"]["omitidos"], 1)

        # Leading zeros preserved exactly
        alas = Producto.objects.get(codigo="0112")
        self.assertEqual(alas.codigo, "0112")
        self.assertFalse(alas.categoria_confirmada)
        self.assertEqual(alas.categoria_sugerida.nombre, "PROG CARNE")

        # 1551 flagged for review and inactive
        admin_item = Producto.objects.get(codigo="1551")
        self.assertTrue(admin_item.requiere_revision)
        self.assertFalse(admin_item.activo)

        # Inventory NOT modified by catalog import
        self.assertEqual(Existencia.objects.count(), 0)

        # Repeating import avoids duplicates (updates instead of creating)
        f3 = SimpleUploadedFile("articulos.csv", csv_content, content_type="text/csv")
        repeat = inventario.post("/api/productos/importar/confirmar/", {"archivo": f3}, format="multipart")
        self.assertEqual(repeat.status_code, 200)
        self.assertEqual(repeat.data["resultado"]["creados"], 0)
        self.assertEqual(repeat.data["resultado"]["actualizados"], 4)

        # Categories PROG CARNE and PROGCARNE kept separate; 9 and unico pending review
        self.assertTrue(Categoria.objects.filter(nombre="PROG CARNE").exists())
        self.assertTrue(Categoria.objects.filter(nombre="PROGCARNE").exists())
        self.assertTrue(Categoria.objects.get(nombre="9").pendiente_revision)
        self.assertTrue(Categoria.objects.get(nombre="unico").pendiente_revision)

        # Confirm category for a product
        conf = inventario.post(f"/api/productos/{alas.id}/confirmar-categoria/", {}, format="json")
        self.assertEqual(conf.status_code, 200, conf.content)
        self.assertTrue(conf.data["categoria_confirmada"])
        self.assertEqual(conf.data["categoria_nombre"], "PROG CARNE")

    def test_client_registration_by_vendedor_and_credit_approval_workflow(self):
        vendedor = self.login("vendedor")
        gerencia = self.login("gerencia")
        punto_pulp = PuntoVenta.objects.get(code="pulperias")
        punto_foranea = PuntoVenta.objects.get(code="ruta_foranea")

        # Missing phone fails
        bad = vendedor.post(
            "/api/clientes/",
            {"nombre": "Sin Tel", "zona": "24_de_mayo", "ruta": "olanchito", "punto_id": punto_pulp.id},
            format="json",
        )
        self.assertEqual(bad.status_code, 400)

        # Valid client created by vendedor
        ok = vendedor.post(
            "/api/clientes/",
            {
                "nombre": "Pulpería Nueva",
                "telefono": "98765432",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": punto_pulp.id,
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 201, ok.content)
        cliente_id = ok.data["id"]

        # Duplicate phone returns warning
        dup = vendedor.post(
            "/api/clientes/",
            {
                "nombre": "Pulpería Duplicada",
                "telefono": "98765432",
                "zona": "tierra_blanca",
                "ruta": "valle_arriba",
                "punto_id": punto_pulp.id,
            },
            format="json",
        )
        self.assertEqual(dup.status_code, 201, dup.content)
        self.assertTrue(dup.data.get("advertencias"))

        # Vendedor submits credit request
        req = vendedor.post(
            "/api/clientes/creditos/solicitudes/",
            {"cliente_id": cliente_id, "monto_solicitado": "3000.00", "motivo": "Buen historial"},
            format="json",
        )
        self.assertEqual(req.status_code, 201, req.content)
        sol_id = req.data["id"]

        # Vendedor CANNOT approve own credit request
        forbidden = vendedor.post(
            f"/api/clientes/creditos/solicitudes/{sol_id}/resolver/",
            {"decision": "aprobada"},
            format="json",
        )
        self.assertEqual(forbidden.status_code, 403)

        # Gerencia approves credit request
        approved = gerencia.post(
            f"/api/clientes/creditos/solicitudes/{sol_id}/resolver/",
            {"decision": "aprobada", "monto_aprobado": "2500.00", "comentario_gerencia": "Aprobado"},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.content)
        cliente = Cliente.objects.get(pk=cliente_id)
        self.assertTrue(cliente.credito_habilitado)
        self.assertEqual(cliente.limite_credito, Decimal("2500.00"))
        self.assertIsNotNone(cliente.credito_autorizado_por)

        # Ruta foránea cannot enable credit
        foranea_cli = gerencia.post(
            "/api/clientes/",
            {
                "nombre": "Foráneo",
                "telefono": "99009900",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": punto_foranea.id,
                "credito_habilitado": True,
                "limite_credito": "500.00",
            },
            format="json",
        )
        self.assertEqual(foranea_cli.status_code, 400)

    def test_units_pounds_historical_snapshot_and_category_reports_excel(self):
        inventario = self.login("inventario")
        facturacion = self.login("facturacion")
        gerencia = self.login("gerencia")

        cat_avicola = Categoria.objects.create(nombre="AVICOLA")
        cat_emb = Categoria.objects.create(nombre="EMBUTIDOS")
        p_lb = Producto.objects.create(
            codigo="1001",
            nombre="POLLO REY ENTERO",
            categoria=cat_avicola,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            precio_base="35.00",
        )
        p_un = Producto.objects.create(
            codigo="",  # Uncoded product leaves code blank
            nombre="HOT DOG SIN CODIGO",
            categoria=cat_emb,
            categoria_confirmada=True,
            unidad="unidad",
            tipo_impuesto="exento",
            precio_base="40.00",
        )
        punto = PuntoVenta.objects.get(code="pulperias")
        cli = gerencia.post(
            "/api/clientes/",
            {
                "nombre": "Cliente Reportes",
                "telefono": "99881122",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": punto.id,
            },
            format="json",
        )
        self.assertEqual(cli.status_code, 201, cli.content)
        cliente_id = cli.data["id"]

        # Stock, load, dispatch
        inventario.post("/api/bodega/jornada/abrir/", {}, format="json")
        inventario.post("/api/bodega/movimientos/", {"tipo": "ingreso", "producto_id": p_lb.id, "cantidad": "50"}, format="json")
        inventario.post("/api/bodega/movimientos/", {"tipo": "ingreso", "producto_id": p_un.id, "cantidad": "20"}, format="json")
        truck = Vehiculo.objects.get(codigo="camion-1")
        today = timezone.localdate().isoformat()
        carga = inventario.post("/api/distribucion/cargas/", {"vehiculo_id": truck.id, "fecha": today}, format="json")
        e_lb = Existencia.objects.get(producto=p_lb)
        e_un = Existencia.objects.get(producto=p_un)
        inventario.post(f"/api/distribucion/cargas/{carga.data['id']}/lineas/", {"existencia_id": e_lb.id, "cantidad": "30"}, format="json")
        inventario.post(f"/api/distribucion/cargas/{carga.data['id']}/lineas/", {"existencia_id": e_un.id, "cantidad": "10"}, format="json")
        desp_day = inventario.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        l_ids = [line["id"] for line in desp_day.data["carga"]["lineas"]]
        for lid, qty_str in ((l_ids[0], "20"), (l_ids[1], "5")):
            desp = inventario.post(
                "/api/distribucion/despachos/",
                {"carga_id": carga.data["id"], "punto_id": punto.id, "linea_id": lid, "cantidad": qty_str},
                format="json",
            )
            self.assertEqual(desp.status_code, 201, desp.content)

        # Invoice both: 10 LB of p_lb (350) + 2 UN of p_un with 4.5 LB weight (80) = 430
        facturacion.post("/api/caja/turnos/", {"punto_id": punto.id, "fondo_inicial": "500.00"}, format="json")
        fac_day = facturacion.get("/api/facturacion/facturas/", {"punto": punto.id, "cliente": cliente_id})
        pend = {row["producto_nombre"]: row["id"] for row in fac_day.data["pendientes"]}
        issued = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente_id,
                "fecha": today,
                "lineas": [
                    {"despacho_linea_id": pend["POLLO REY ENTERO"], "cantidad": "10"},
                    {"despacho_linea_id": pend["HOT DOG SIN CODIGO"], "cantidad": "2", "libras": "4.5"},
                ],
                "pagos": [{"forma": "efectivo", "monto": "430.00"}],
            },
            format="json",
        )
        self.assertEqual(issued.status_code, 201, issued.content)

        # Now change product price and category — historical invoice and report MUST NOT change!
        p_lb.precio_base = Decimal("99.00")
        p_lb.categoria = cat_emb
        p_lb.save()

        report = gerencia.get("/api/reportes/categorias/", {"ruta": "olanchito"})
        self.assertEqual(report.status_code, 200, report.content)
        by_cat = {r["categoria"]: r for r in report.data["general"]}
        self.assertEqual(Decimal(by_cat["AVICOLA"]["libras"]), Decimal("10.000"))
        self.assertEqual(Decimal(by_cat["AVICOLA"]["unidades"]), Decimal("0.000"))
        self.assertEqual(Decimal(by_cat["AVICOLA"]["total"]), Decimal("350.00"))
        self.assertEqual(Decimal(by_cat["EMBUTIDOS"]["unidades"]), Decimal("2.000"))
        self.assertEqual(Decimal(by_cat["EMBUTIDOS"]["libras"]), Decimal("4.500"))
        self.assertEqual(Decimal(by_cat["EMBUTIDOS"]["total"]), Decimal("80.00"))

        # Excel export works and returns xlsx
        xlsx = gerencia.get("/api/reportes/categorias/excel/", {"ruta": "olanchito"})
        self.assertEqual(xlsx.status_code, 200)
        self.assertIn("spreadsheetml.sheet", xlsx["Content-Type"])
