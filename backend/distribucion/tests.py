from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega
from distribucion.models import Vehiculo


class CargaTests(TestCase):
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

    def receive(self, client, product_id, quantity, lot="", expiration=None):
        body = {"tipo": "ingreso", "producto_id": product_id, "cantidad": quantity}
        if lot:
            body["lote"] = lot
            body["fecha_vencimiento"] = expiration
        response = client.post("/api/bodega/movimientos/", body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response

    def test_loading_a_truck_reduces_warehouse_stock(self):
        from productos.models import Producto

        inventario = self.login("inventario")
        product = Producto.objects.create(nombre="Alitas carga", unidad="libra", controla_lote=True)
        tomorrow = (timezone.localdate() + timedelta(days=4)).isoformat()
        self.receive(inventario, product.id, "10", "L-9", tomorrow)
        stock = Existencia.objects.get(producto=product)
        truck = Vehiculo.objects.get(codigo="camion-1")
        today = timezone.localdate().isoformat()

        opened = inventario.post(
            "/api/distribucion/cargas/",
            {"vehiculo_id": truck.id, "fecha": today},
            format="json",
        )
        self.assertEqual(opened.status_code, 201, opened.content)
        loaded = inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "4"},
            format="json",
        )
        self.assertEqual(loaded.status_code, 201, loaded.content)
        self.assertEqual(loaded.data["lineas"][0]["lote"], "L-9")
        self.assertEqual(Decimal(loaded.data["lineas"][0]["cantidad"]), Decimal("4"))
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("6"))

        too_much = inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "9"},
            format="json",
        )
        self.assertEqual(too_much.status_code, 400)
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("6"))

        fleet = inventario.get("/api/distribucion/vehiculos/")
        self.assertEqual(len(fleet.data["vehiculos"]), 4)

    def test_seller_sees_only_his_vehicle_and_cannot_load_it(self):
        inventario = self.login("inventario")
        truck = Vehiculo.objects.get(codigo="camion-1")
        other = Vehiculo.objects.get(codigo="motocarga")
        from django.contrib.auth import get_user_model

        seller = get_user_model().objects.get(username="vendedor")
        assigned = inventario.patch(f"/api/distribucion/vehiculos/{truck.id}/", {"vendedor_id": seller.id}, format="json")
        self.assertEqual(assigned.status_code, 200, assigned.content)
        today = timezone.localdate().isoformat()
        inventario.post("/api/distribucion/cargas/", {"vehiculo_id": truck.id, "fecha": today}, format="json")

        vendedor = self.login("vendedor")
        own = vendedor.get("/api/distribucion/vehiculos/")
        self.assertEqual([item["codigo"] for item in own.data["vehiculos"]], ["camion-1"])
        seen = vendedor.get("/api/distribucion/cargas/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(seen.status_code, 200)
        self.assertEqual(len(seen.data), 1)
        hidden = vendedor.get("/api/distribucion/cargas/", {"vehiculo": other.id})
        self.assertEqual(hidden.data, [])
        denied = vendedor.post("/api/distribucion/cargas/", {"vehiculo_id": truck.id, "fecha": today}, format="json")
        self.assertEqual(denied.status_code, 403)

        contador = self.login("contador")
        listed = contador.get("/api/distribucion/vehiculos/")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.data["vehiculos"]), 4)
        blocked = contador.post("/api/distribucion/cargas/", {"vehiculo_id": truck.id, "fecha": today}, format="json")
        self.assertEqual(blocked.status_code, 403)

        facturacion = self.login("facturacion")
        self.assertEqual(facturacion.get("/api/distribucion/vehiculos/").status_code, 403)


class DespachoTests(TestCase):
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

    def test_dispatch_cannot_exceed_what_was_loaded(self):
        from datetime import timedelta

        from django.utils import timezone

        from clientes.models import PuntoVenta
        from productos.models import Producto

        inventario = self.login("inventario")
        product = Producto.objects.create(nombre="Pechuga despacho", unidad="libra", controla_lote=True)
        tomorrow = (timezone.localdate() + timedelta(days=3)).isoformat()
        entered = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "producto_id": product.id,
                "cantidad": "8",
                "lote": "D-1",
                "fecha_vencimiento": tomorrow,
            },
            format="json",
        )
        self.assertEqual(entered.status_code, 201, entered.content)
        stock = Existencia.objects.get(producto=product)
        truck = Vehiculo.objects.get(codigo="camion-2")
        today = timezone.localdate().isoformat()
        opened = inventario.post(
            "/api/distribucion/cargas/",
            {"vehiculo_id": truck.id, "fecha": today},
            format="json",
        )
        inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "5"},
            format="json",
        )
        day = inventario.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(day.status_code, 200)
        linea_id = day.data["carga"]["lineas"][0]["id"]
        punto = PuntoVenta.objects.get(code="pulperias")
        sent = inventario.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "2"},
            format="json",
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertEqual(sent.data["despachos"][0]["punto"]["name"], "Pulperías")
        self.assertEqual(Decimal(sent.data["carga"]["lineas"][0]["pendiente"]), Decimal("3"))

        too_much = inventario.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "4"},
            format="json",
        )
        self.assertEqual(too_much.status_code, 400)
        again = inventario.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(Decimal(again.data["carga"]["lineas"][0]["pendiente"]), Decimal("3"))

        from django.contrib.auth import get_user_model

        seller = get_user_model().objects.get(username="vendedor")
        inventario.patch(f"/api/distribucion/vehiculos/{truck.id}/", {"vendedor_id": seller.id}, format="json")
        vendedor = self.login("vendedor")
        own = vendedor.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.data["carga"]["vehiculo_nombre"], "Camión 2")
        denied = vendedor.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "1"},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)

        facturacion = self.login("facturacion")
        visible = facturacion.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(visible.status_code, 200)
        blocked = facturacion.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "1"},
            format="json",
        )
        self.assertEqual(blocked.status_code, 403)


class RetornoTests(TestCase):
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

    def test_return_puts_good_product_back_and_writes_off_damage(self):
        from clientes.models import PuntoVenta
        from productos.models import Producto

        from bodega.models import Movimiento

        inventario = self.login("inventario")
        product = Producto.objects.create(nombre="Pechuga regreso", unidad="libra", controla_lote=True)
        tomorrow = (timezone.localdate() + timedelta(days=5)).isoformat()
        entered = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "ingreso",
                "producto_id": product.id,
                "cantidad": "8",
                "lote": "R-1",
                "fecha_vencimiento": tomorrow,
            },
            format="json",
        )
        self.assertEqual(entered.status_code, 201, entered.content)
        stock = Existencia.objects.get(producto=product)
        truck = Vehiculo.objects.get(codigo="camion-3")
        today = timezone.localdate().isoformat()
        opened = inventario.post(
            "/api/distribucion/cargas/",
            {"vehiculo_id": truck.id, "fecha": today},
            format="json",
        )
        self.assertEqual(opened.status_code, 201, opened.content)
        inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "5"},
            format="json",
        )
        day = inventario.get("/api/distribucion/despachos/", {"vehiculo": truck.id, "fecha": today})
        linea_id = day.data["carga"]["lineas"][0]["id"]
        punto = PuntoVenta.objects.get(code="pulperias")
        inventario.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "2"},
            format="json",
        )
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("3"))

        preview = inventario.get("/api/distribucion/retornos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(preview.status_code, 200)
        self.assertIsNone(preview.data["retorno"])
        self.assertEqual(Decimal(preview.data["carga"]["lineas"][0]["pendiente"]), Decimal("3"))

        too_much = inventario.post(
            "/api/distribucion/retornos/",
            {"carga_id": opened.data["id"], "lineas": [{"linea_id": linea_id, "regresado": "4"}]},
            format="json",
        )
        self.assertEqual(too_much.status_code, 400)
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("3"))

        closed = inventario.post(
            "/api/distribucion/retornos/",
            {"carga_id": opened.data["id"], "lineas": [{"linea_id": linea_id, "regresado": "1"}]},
            format="json",
        )
        self.assertEqual(closed.status_code, 201, closed.content)
        line = closed.data["carga"]["lineas"][0]
        self.assertEqual(Decimal(line["regresado"]), Decimal("1"))
        self.assertEqual(Decimal(line["danado"]), Decimal("2"))
        self.assertIsNotNone(closed.data["retorno"])
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("4"))
        self.assertEqual(Movimiento.objects.get(producto=product, tipo="retorno").cantidad, Decimal("3"))
        self.assertEqual(Movimiento.objects.get(producto=product, tipo="salida_danado").cantidad, Decimal("2"))

        again = inventario.post(
            "/api/distribucion/retornos/",
            {"carga_id": opened.data["id"], "lineas": [{"linea_id": linea_id, "regresado": "1"}]},
            format="json",
        )
        self.assertEqual(again.status_code, 400)
        extra = inventario.post(
            "/api/distribucion/despachos/",
            {"carga_id": opened.data["id"], "punto_id": punto.id, "linea_id": linea_id, "cantidad": "1"},
            format="json",
        )
        self.assertEqual(extra.status_code, 400)
        loaded = inventario.post(
            f"/api/distribucion/cargas/{opened.data['id']}/lineas/",
            {"existencia_id": stock.id, "cantidad": "1"},
            format="json",
        )
        self.assertEqual(loaded.status_code, 400)
        stock.refresh_from_db()
        self.assertEqual(stock.cantidad, Decimal("4"))

        forged = inventario.post(
            "/api/bodega/movimientos/",
            {
                "tipo": "retorno",
                "producto_id": product.id,
                "cantidad": "1",
                "lote": "R-1",
                "fecha_vencimiento": tomorrow,
            },
            format="json",
        )
        self.assertEqual(forged.status_code, 400)

        from django.contrib.auth import get_user_model

        seller = get_user_model().objects.get(username="vendedor")
        inventario.patch(f"/api/distribucion/vehiculos/{truck.id}/", {"vendedor_id": seller.id}, format="json")
        vendedor = self.login("vendedor")
        own = vendedor.get("/api/distribucion/retornos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.data["carga"]["vehiculo_nombre"], "Camión 3")
        other = Vehiculo.objects.get(codigo="camion-1")
        hidden = vendedor.get("/api/distribucion/retornos/", {"vehiculo": other.id, "fecha": today})
        self.assertEqual(hidden.status_code, 404)
        denied = vendedor.post(
            "/api/distribucion/retornos/",
            {"carga_id": opened.data["id"], "lineas": [{"linea_id": linea_id, "regresado": "1"}]},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)

        facturacion = self.login("facturacion")
        visible = facturacion.get("/api/distribucion/retornos/", {"vehiculo": truck.id, "fecha": today})
        self.assertEqual(visible.status_code, 200)
        blocked = facturacion.post(
            "/api/distribucion/retornos/",
            {"carga_id": opened.data["id"], "lineas": [{"linea_id": linea_id, "regresado": "1"}]},
            format="json",
        )
        self.assertEqual(blocked.status_code, 403)


class LiberarCamionDisponibleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)

    def _login(self, username):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.get(username=username)
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_liberar_camion_descargado_y_chequeado_desde_mantenimiento(self):
        from django.contrib.auth import get_user_model
        from bodega.models import EstadoJornadaBodega, JornadaBodega
        from distribucion.models import Carga, CargaLinea, EstadoCarga, LiquidacionRuta, Retorno, RetornoLinea
        from productos.models import Producto

        gerencia = self._login("gerencia")
        user_gerencia = get_user_model().objects.get(username="gerencia")
        JornadaBodega.objects.get_or_create(
            fecha=timezone.localdate(),
            defaults={"estado": EstadoJornadaBodega.ABIERTA, "abierta_por": user_gerencia},
        )
        producto = Producto.objects.create(nombre="Pechuga test", unidad="libra", controla_lote=False)
        Existencia.objects.create(producto=producto, cantidad=Decimal("20.000"))

        truck = Vehiculo.objects.get(codigo="camion-1")
        carga = Carga.objects.create(
            vehiculo=truck,
            fecha=timezone.localdate(),
            estado=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
            creado_por=user_gerencia,
        )
        linea = CargaLinea.objects.create(carga=carga, producto=producto, cantidad=Decimal("5.000"))
        retorno = Retorno.objects.create(carga=carga, creado_por=user_gerencia)
        RetornoLinea.objects.create(retorno=retorno, linea=linea, regresado=Decimal("5.000"), danado=Decimal("0.000"))
        LiquidacionRuta.objects.create(carga=carga, creado_por=user_gerencia, estado="pendiente_aprobacion")

        truck.en_mantenimiento = True
        truck.motivo_mantenimiento = "Bloqueo inesperado"
        truck.mantenimiento_desde = timezone.now()
        truck.save()

        resp = gerencia.post(
            f"/api/distribucion/vehiculos/{truck.id}/mantenimiento/",
            {"en_mantenimiento": False, "motivo": None},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(resp.data["en_mantenimiento"])
        self.assertEqual(resp.data["estado"]["codigo"], "disponible")

        carga.refresh_from_db()
        self.assertEqual(carga.estado, EstadoCarga.CERRADA)
        stock = Existencia.objects.get(producto=producto)
        self.assertEqual(stock.cantidad, Decimal("20.000"))

    def test_restablecer_camion_descargado_no_duplica_retorno_y_tolera_nulos(self):
        from django.contrib.auth import get_user_model
        from distribucion.models import Carga, CargaLinea, EstadoCarga, Retorno, RetornoLinea
        from productos.models import Producto

        gerencia = self._login("gerencia")
        user_gerencia = get_user_model().objects.get(username="gerencia")
        producto = Producto.objects.create(nombre="Muslo test", unidad="libra", controla_lote=False)
        Existencia.objects.create(producto=producto, cantidad=Decimal("10.000"))

        truck = Vehiculo.objects.get(codigo="camion-2")
        carga = Carga.objects.create(
            vehiculo=truck,
            fecha=timezone.localdate(),
            estado=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
            creado_por=user_gerencia,
        )
        linea = CargaLinea.objects.create(carga=carga, producto=producto, cantidad=Decimal("4.000"))
        retorno = Retorno.objects.create(carga=carga, creado_por=user_gerencia)
        RetornoLinea.objects.create(retorno=retorno, linea=linea, regresado=Decimal("4.000"), danado=Decimal("0.000"))

        truck.en_mantenimiento = True
        truck.save(update_fields=["en_mantenimiento"])

        resp = gerencia.post(
            f"/api/distribucion/vehiculos/{truck.id}/restablecer/",
            {"motivo": None},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.data["estado"]["codigo"], "disponible")

        carga.refresh_from_db()
        self.assertEqual(carga.estado, EstadoCarga.CERRADA)
        stock = Existencia.objects.get(producto=producto)
        self.assertEqual(stock.cantidad, Decimal("10.000"))

    def test_endpoints_preload_no_retornan_404(self):
        gerencia = self._login("gerencia")
        r1 = gerencia.get("/api/precios-especiales/")
        self.assertEqual(r1.status_code, 200, r1.content)
        r2 = gerencia.get("/api/config-fiscal-cai/")
        self.assertEqual(r2.status_code, 200, r2.content)
        self.assertIsInstance(r2.data, list)

    def test_ensure_admin_idempotente(self):
        import os
        from unittest.mock import patch
        from django.contrib.auth import get_user_model
        from django.core.management import call_command

        User = get_user_model()
        with patch.dict(
            os.environ,
            {
                "DJANGO_SUPERUSER_USERNAME": "deploy_admin_test",
                "DJANGO_SUPERUSER_EMAIL": "deploy@olanchito.hn",
                "DJANGO_SUPERUSER_PASSWORD": "StrongTestPassword123!",
            },
        ):
            call_command("ensure_admin")
            call_command("ensure_admin")
            u = User.objects.get(username="deploy_admin_test")
            self.assertTrue(u.is_superuser)
            self.assertTrue(u.is_staff)
            self.assertTrue(u.check_password("StrongTestPassword123!"))
