from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega
from clientes.models import PuntoVenta
from distribucion.models import Vehiculo


class FacturaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)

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

    def test_invoice_charges_only_what_was_dispatched_and_credit_is_limited(self):
        from productos.models import Producto

        inventario = self.login("inventario")
        facturacion = self.login("facturacion")
        product = Producto.objects.create(nombre="Pechuga factura", unidad="libra", tipo_impuesto="exento", precio_base="40.00", controla_lote=True)
        sin_precio = Producto.objects.create(nombre="Molleja", unidad="libra", tipo_impuesto="exento", precio_base="0.00", controla_lote=True)
        tomorrow = (timezone.localdate() + timedelta(days=6)).isoformat()
        punto = PuntoVenta.objects.get(code="pulperias")
        otro = PuntoVenta.objects.get(code="bodegas")
        cliente = facturacion.post(
            "/api/clientes/",
            {
                "nombre": "Pulpería El Parque",
                "telefono": "99001122",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": punto.id,
            },
            format="json",
        )
        self.assertEqual(cliente.status_code, 201, cliente.content)
        ajeno = facturacion.post(
            "/api/clientes/",
            {
                "nombre": "Bodega Ajena",
                "telefono": "99003344",
                "zona": "tierra_blanca",
                "ruta": "valle_arriba",
                "punto_id": otro.id,
            },
            format="json",
        )
        self.assertEqual(ajeno.status_code, 201, ajeno.content)

        def receive(producto, lot, quantity):
            entered = inventario.post(
                "/api/bodega/movimientos/",
                {
                    "tipo": "ingreso",
                    "producto_id": producto.id,
                    "cantidad": quantity,
                    "lote": lot,
                    "fecha_vencimiento": tomorrow,
                },
                format="json",
            )
            self.assertEqual(entered.status_code, 201, entered.content)

        receive(product, "F-1", "10")
        receive(sin_precio, "F-0", "1")
        stock = Existencia.objects.get(producto=product)
        truck = Vehiculo.objects.get(codigo="camion-1")
        today = timezone.localdate().isoformat()
        opened = inventario.post("/api/distribucion/cargas/", {"vehiculo_id": truck.id, "fecha": today}, format="json")
        self.assertEqual(opened.status_code, 201, opened.content)
        inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "8"},
            format="json",
        )
        inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": Existencia.objects.get(producto=sin_precio).id, "cantidad": "1"},
            format="json",
        )
        day = inventario.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        por_nombre = {line["producto_nombre"]: line["id"] for line in day.data["carga"]["lineas"]}
        sent = inventario.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": por_nombre["Pechuga factura"], "cantidad": "8"},
            format="json",
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        sent = inventario.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": por_nombre["Molleja"], "cantidad": "1"},
            format="json",
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("2"))

        preview = facturacion.get("/api/facturacion/facturas/", {"punto": punto.id, "cliente": cliente.data["id"]})
        self.assertEqual(preview.status_code, 200, preview.content)
        pendiente = next(item for item in preview.data["pendientes"] if item["producto_nombre"] == "Pechuga factura")
        barata = next(item for item in preview.data["pendientes"] if item["producto_nombre"] == "Molleja")
        linea_id = pendiente["id"]
        barata_id = barata["id"]
        self.assertEqual(Decimal(pendiente["pendiente"]), Decimal("8"))
        self.assertEqual(Decimal(pendiente["precio"]), Decimal("40.00"))

        body = {
            "punto_id": punto.id,
            "cliente_id": cliente.data["id"],
            "fecha": today,
            "lineas": [{"despacho_linea_id": linea_id, "cantidad": "9"}],
            "pagos": [{"forma": "efectivo", "monto": "360.00"}],
        }
        too_much = facturacion.post("/api/facturacion/facturas/", body, format="json")
        self.assertEqual(too_much.status_code, 400, too_much.content)

        wrong_point = facturacion.post(
            "/api/facturacion/facturas/",
            {**body, "cliente_id": ajeno.data["id"], "lineas": [{"despacho_linea_id": linea_id, "cantidad": "1"}], "pagos": [{"forma": "efectivo", "monto": "40.00"}]},
            format="json",
        )
        self.assertEqual(wrong_point.status_code, 400, wrong_point.content)

        free = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "lineas": [{"despacho_linea_id": barata_id, "cantidad": "1"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(free.status_code, 400, free.content)

        facturacion.post("/api/caja/turnos/", {"punto_id": punto.id, "fondo_inicial": "500.00"}, format="json")
        paid = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "lineas": [{"despacho_linea_id": linea_id, "cantidad": "2"}],
                "pagos": [{"forma": "efectivo", "monto": "80.00"}],
            },
            format="json",
        )
        self.assertEqual(paid.status_code, 201, paid.content)
        issued = next(item for item in paid.data["facturas"] if item["id"] == paid.data["factura_id"])
        self.assertTrue(issued["codigo"].startswith("FAC-"))
        self.assertEqual(Decimal(issued["total"]), Decimal("80.00"))
        self.assertEqual(Decimal(issued["saldo"]), Decimal("0.00"))
        queda = next(item for item in paid.data["pendientes"] if item["id"] == linea_id)
        self.assertEqual(Decimal(queda["pendiente"]), Decimal("6"))
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("2"))

        without_credit = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "lineas": [{"despacho_linea_id": linea_id, "cantidad": "2"}],
                "pagos": [{"forma": "efectivo", "monto": "30.00"}],
            },
            format="json",
        )
        self.assertEqual(without_credit.status_code, 400, without_credit.content)

        gerencia = self.login("gerencia")
        granted = gerencia.patch(
            f"/api/clientes/{cliente.data['id']}/",
            {"credito_habilitado": True, "limite_credito": "100.00"},
            format="json",
        )
        self.assertEqual(granted.status_code, 200, granted.content)

        on_credit = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "lineas": [{"despacho_linea_id": linea_id, "cantidad": "2"}],
                "pagos": [{"forma": "transferencia", "monto": "30.00"}],
                "confirmar_duplicado": True,
            },
            format="json",
        )
        self.assertEqual(on_credit.status_code, 201, on_credit.content)
        credit_bill = next(item for item in on_credit.data["facturas"] if item["id"] == on_credit.data["factura_id"])
        self.assertEqual(Decimal(credit_bill["saldo"]), Decimal("50.00"))
        self.assertEqual(Decimal(next(item for item in on_credit.data["pendientes"] if item["id"] == linea_id)["pendiente"]), Decimal("4"))

        over_limit = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "lineas": [{"despacho_linea_id": linea_id, "cantidad": "2"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(over_limit.status_code, 400, over_limit.content)

        deposit = facturacion.post(
            f"/api/facturacion/facturas/{credit_bill['id']}/abonos/",
            {"forma": "efectivo", "monto": "20.00"},
            format="json",
        )
        self.assertEqual(deposit.status_code, 201, deposit.content)
        after = next(item for item in deposit.data["facturas"] if item["id"] == credit_bill["id"])
        self.assertEqual(Decimal(after["saldo"]), Decimal("30.00"))
        too_big = facturacion.post(
            f"/api/facturacion/facturas/{credit_bill['id']}/abonos/",
            {"forma": "efectivo", "monto": "40.00"},
            format="json",
        )
        self.assertEqual(too_big.status_code, 400, too_big.content)

        voided = gerencia.post(
            f"/api/facturacion/facturas/{credit_bill['id']}/anular/",
            {"motivo": "El cliente no recibió el producto."},
            format="json",
        )
        self.assertEqual(voided.status_code, 200, voided.content)
        restored = next(item for item in voided.data["pendientes"] if item["id"] == linea_id)
        self.assertEqual(Decimal(restored["pendiente"]), Decimal("6"))
        cancelled = next(item for item in voided.data["facturas"] if item["id"] == credit_bill["id"])
        self.assertEqual(cancelled["estado"], "anulada")
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("2"))

        self.assertEqual(self.login("vendedor").get("/api/facturacion/facturas/").status_code, 403)
        self.assertEqual(inventario.get("/api/facturacion/facturas/", {"punto": punto.id}).status_code, 403)
        self.assertEqual(
            inventario.post(
                "/api/facturacion/facturas/",
                {
                    "punto_id": punto.id,
                    "cliente_id": cliente.data["id"],
                    "lineas": [{"despacho_linea_id": linea_id, "cantidad": "1"}],
                    "pagos": [{"forma": "efectivo", "monto": "40.00"}],
                },
                format="json",
            ).status_code,
            403,
        )
        contador = self.login("contador")
        self.assertEqual(contador.get("/api/facturacion/facturas/", {"punto": punto.id}).status_code, 200)
        self.assertEqual(facturacion.post(f"/api/facturacion/facturas/{issued['id']}/anular/").status_code, 403)
        self.assertEqual(contador.post(f"/api/facturacion/facturas/{issued['id']}/anular/").status_code, 400)

    def test_fiscal_range_numbers_the_document_and_a_credit_note_releases_the_balance(self):
        from productos.models import Producto

        inventario = self.login("inventario")
        facturacion = self.login("facturacion")
        gerencia = self.login("gerencia")
        product = Producto.objects.create(nombre="Pierna factura", unidad="libra", tipo_impuesto="exento", precio_base="40.00", controla_lote=True)
        tomorrow = (timezone.localdate() + timedelta(days=6)).isoformat()
        punto = PuntoVenta.objects.get(code="sala_de_ventas")
        cliente = facturacion.post(
            "/api/clientes/",
            {
                "nombre": "Sala Central",
                "telefono": "99005566",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": punto.id,
            },
            format="json",
        )
        self.assertEqual(cliente.status_code, 201, cliente.content)
        entered = inventario.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": product.id, "cantidad": "6", "lote": "N-1", "fecha_vencimiento": tomorrow},
            format="json",
        )
        self.assertEqual(entered.status_code, 201, entered.content)
        stock = Existencia.objects.get(producto=product)
        truck = Vehiculo.objects.get(codigo="camion-3")
        today = timezone.localdate().isoformat()
        opened = inventario.post("/api/distribucion/cargas/", {"vehiculo_id": truck.id, "fecha": today}, format="json")
        inventario.post(f"/api/distribucion/cargas/{opened.data['id']}/lineas/", {"existencia_id": stock.id, "cantidad": "5"}, format="json")
        day = inventario.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        linea_id = day.data["carga"]["lineas"][0]["id"]
        inventario.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "5"},
            format="json",
        )
        granted = gerencia.patch(f"/api/clientes/{cliente.data['id']}/", {"credito_habilitado": True, "limite_credito": "200.00"}, format="json")
        self.assertEqual(granted.status_code, 200, granted.content)
        rango = gerencia.post(
            "/api/facturacion/rangos/",
            {
                "punto_id": punto.id,
                "tipo": "FACTURA",
                "serie": "000-003-01",
                "cai": "CAI-PRUEBA-NO-USAR",
                "fecha_limite": (timezone.localdate() + timedelta(days=30)).isoformat(),
                "desde": 1,
                "hasta": 2,
            },
            format="json",
        )
        self.assertEqual(rango.status_code, 201, rango.content)
        preview = facturacion.get("/api/facturacion/facturas/", {"punto": punto.id, "cliente": cliente.data["id"]})
        despacho_id = next(item["id"] for item in preview.data["pendientes"])
        facturacion.post("/api/caja/turnos/", {"punto_id": punto.id, "fondo_inicial": "500.00"}, format="json")
        billed = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "fecha": today,
                "lleva_cai": True,
                "lineas": [{"despacho_linea_id": despacho_id, "cantidad": "2"}],
                "pagos": [{"forma": "efectivo", "monto": "40.00", "referencia": "caja-1"}],
            },
            format="json",
        )
        self.assertEqual(billed.status_code, 201, billed.content)
        issued = next(item for item in billed.data["facturas"] if item["id"] == billed.data["factura_id"])
        self.assertEqual(issued["serie"], "000-003-01")
        self.assertEqual(issued["numero"], "00000001")
        self.assertEqual(issued["cai"], "CAI-PRUEBA-NO-USAR")
        self.assertEqual(issued["condicion"], "credito")
        self.assertEqual(issued["forma_pago"], "efectivo")
        self.assertEqual(Decimal(issued["exenta"]), Decimal("80.00"))
        self.assertEqual(Decimal(issued["isv_15"]), Decimal("0.00"))
        self.assertEqual(Decimal(issued["saldo"]), Decimal("40.00"))
        self.assertEqual(issued["pagos"][0]["referencia"], "caja-1")

        missing = gerencia.post(f"/api/facturacion/facturas/{issued['id']}/anular/", {}, format="json")
        self.assertEqual(missing.status_code, 400, missing.content)

        note = facturacion.post(
            f"/api/facturacion/facturas/{issued['id']}/notas/",
            {
                "motivo": "El cliente devolvió una libra en buen estado.",
                "lineas": [{"factura_linea_id": issued["lineas"][0]["id"], "cantidad": "1"}],
            },
            format="json",
        )
        self.assertEqual(note.status_code, 201, note.content)
        corrected = next(item for item in note.data["facturas"] if item["id"] == issued["id"])
        self.assertEqual(corrected["notas"][0]["codigo"].startswith("NC-"), True)
        self.assertEqual(Decimal(corrected["saldo"]), Decimal("0.00"))
        self.assertEqual(corrected["condicion"], "contado")
        pending = next(item for item in note.data["pendientes"] if item["id"] == despacho_id)
        self.assertEqual(Decimal(pending["pendiente"]), Decimal("4"))
        blocked = gerencia.post(
            f"/api/facturacion/facturas/{issued['id']}/anular/",
            {"motivo": "Ya no se puede anular."},
            format="json",
        )
        self.assertEqual(blocked.status_code, 400, blocked.content)

        second = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "lleva_cai": True,
                "lineas": [{"despacho_linea_id": despacho_id, "cantidad": "1"}],
                "pagos": [{"forma": "transferencia", "monto": "40.00"}],
            },
            format="json",
        )
        self.assertEqual(second.status_code, 201, second.content)
        numbered = next(item for item in second.data["facturas"] if item["id"] == second.data["factura_id"])
        self.assertEqual(numbered["numero"], "00000002")
        exhausted = facturacion.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": punto.id,
                "cliente_id": cliente.data["id"],
                "lleva_cai": True,
                "lineas": [{"despacho_linea_id": despacho_id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "40.00"}],
            },
            format="json",
        )
        self.assertEqual(exhausted.status_code, 400, exhausted.content)


class RutaFacturaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)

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

    def test_route_sale_leaves_the_truck_and_is_not_expected_back(self):
        from django.contrib.auth import get_user_model

        from productos.models import Producto

        inventario = self.login("inventario")
        facturacion = self.login("facturacion")
        seller = get_user_model().objects.get(username="vendedor")
        product = Producto.objects.create(nombre="Muslo ruta", unidad="libra", tipo_impuesto="exento", precio_base="40.00", controla_lote=True)
        tomorrow = (timezone.localdate() + timedelta(days=4)).isoformat()
        punto = PuntoVenta.objects.get(code="ruta_foranea")
        propio = facturacion.post(
            "/api/clientes/",
            {
                "nombre": "Cliente de ruta",
                "telefono": "99112233",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": punto.id,
                "vendedor_id": seller.id,
            },
            format="json",
        )
        self.assertEqual(propio.status_code, 201, propio.content)
        ajeno = facturacion.post(
            "/api/clientes/",
            {
                "nombre": "Cliente de otro",
                "telefono": "99114455",
                "zona": "tierra_blanca",
                "ruta": "valle_arriba",
                "punto_id": punto.id,
            },
            format="json",
        )
        self.assertEqual(ajeno.status_code, 201, ajeno.content)
        entered = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "producto_id": product.id,
                "cantidad": "6",
                "lote": "RT-1",
                "fecha_vencimiento": tomorrow,
            },
            format="json",
        )
        self.assertEqual(entered.status_code, 201, entered.content)
        stock = Existencia.objects.get(producto=product)
        truck = Vehiculo.objects.get(codigo="camion-2")
        other = Vehiculo.objects.get(codigo="camion-3")
        today = timezone.localdate().isoformat()
        assigned = inventario.patch(f"/api/distribucion/vehiculos/{truck.id}/", {"vendedor_id": seller.id}, format="json")
        self.assertEqual(assigned.status_code, 200, assigned.content)
        opened = inventario.post("/api/distribucion/cargas/", {"vehiculo_id": truck.id, "fecha": today}, format="json")
        self.assertEqual(opened.status_code, 201, opened.content)
        inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "4"},
            format="json",
        )
        vendedor = self.login("vendedor")
        day = vendedor.get("/api/facturacion/ruta/", {"vehiculo": truck.id, "fecha": today, "cliente": propio.data["id"]})
        self.assertEqual(day.status_code, 200, day.content)
        self.assertEqual(len(day.data["vehiculos"]), 1)
        linea_id = day.data["carga"]["lineas"][0]["id"]
        self.assertEqual(Decimal(day.data["carga"]["lineas"][0]["pendiente"]), Decimal("4"))
        self.assertEqual(vendedor.get("/api/facturacion/ruta/", {"vehiculo": other.id, "fecha": today}).status_code, 404)

        denied = facturacion.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": propio.data["id"],
                "lineas": [{"carga_linea_id": linea_id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "40.00"}],
            },
            format="json",
        )
        self.assertEqual(denied.status_code, 403)

        wrong_client = vendedor.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": ajeno.data["id"],
                "lineas": [{"carga_linea_id": linea_id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "40.00"}],
            },
            format="json",
        )
        self.assertEqual(wrong_client.status_code, 400, wrong_client.content)

        facturacion.post("/api/caja/turnos/", {"punto_id": punto.id, "fondo_inicial": "500.00"}, format="json")
        sold = vendedor.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": propio.data["id"],
                "fecha": today,
                "lineas": [{"carga_linea_id": linea_id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "40.00"}],
            },
            format="json",
        )
        self.assertEqual(sold.status_code, 201, sold.content)
        queda = next(item for item in sold.data["carga"]["lineas"] if item["id"] == linea_id)
        self.assertEqual(Decimal(queda["pendiente"]), Decimal("3"))
        self.assertEqual(Decimal(queda["vendido"]), Decimal("1"))
        issued = next(item for item in sold.data["facturas"] if item["id"] == sold.data["factura_id"])
        self.assertEqual(issued["canal"], "ruta")
        self.assertEqual(Decimal(issued["saldo"]), Decimal("0.00"))
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("2"))

        too_much = vendedor.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": propio.data["id"],
                "lineas": [{"carga_linea_id": linea_id, "cantidad": "4"}],
                "pagos": [{"forma": "efectivo", "monto": "160.00"}],
            },
            format="json",
        )
        self.assertEqual(too_much.status_code, 400, too_much.content)

        without_credit = vendedor.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": propio.data["id"],
                "lineas": [{"carga_linea_id": linea_id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "10.00"}],
            },
            format="json",
        )
        self.assertEqual(without_credit.status_code, 400, without_credit.content)

        closed = inventario.post(
            "/api/distribucion/retornos/",
            {"carga_id": opened.data["id"], "lineas": [{"linea_id": linea_id, "regresado": "3"}]},
            format="json",
        )
        self.assertEqual(closed.status_code, 201, closed.content)
        returned = next(item for item in closed.data["carga"]["lineas"] if item["id"] == linea_id)
        self.assertEqual(Decimal(returned["pendiente"]), Decimal("3"))
        self.assertEqual(Decimal(returned["vendido"]), Decimal("1"))
        self.assertEqual(Decimal(returned["danado"]), Decimal("0"))
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("5"))

        after = vendedor.post(
            "/api/facturacion/ruta/",
            {
                "cliente_id": propio.data["id"],
                "lineas": [{"carga_linea_id": linea_id, "cantidad": "1"}],
                "pagos": [{"forma": "efectivo", "monto": "40.00"}],
            },
            format="json",
        )
        self.assertEqual(after.status_code, 400, after.content)
        gerencia = self.login("gerencia")
        voided = gerencia.post(f"/api/facturacion/ruta/{issued['id']}/anular/")
        self.assertEqual(voided.status_code, 400, voided.content)
