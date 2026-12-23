from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import Existencia, TipoUbicacion, Ubicacion, clave_de
from clientes.models import Cliente, PuntoVenta
from facturacion.views import _pendientes
from productos.models import Producto, ProductoCodigoBarra, ReglaCodigoPesoVariable


class CodigosBarraTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.punto = PuntoVenta.objects.first()
        cls.cliente = Cliente.objects.create(nombre="Cliente Barra Test", punto=cls.punto)
        cls.producto_a = Producto.objects.create(
            codigo="1032",
            nombre="Alitas Ranchera",
            unidad="libra",
            precio_base=Decimal("55.00"),
            activo=True,
        )
        cls.producto_b = Producto.objects.create(
            codigo="0112",
            nombre="Alas de Pollo Prog",
            unidad="unidad",
            precio_base=Decimal("32.00"),
            activo=True,
        )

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

    def test_multiples_codigos_por_producto_y_bloqueo_duplicado(self):
        inventario = self.login("inventario")

        # Agregar código principal (unidad)
        r1 = inventario.post(
            f"/api/productos/{self.producto_a.id}/codigos-barra/",
            {
                "codigo": "7421000910022",
                "tipo_empaque": "unidad",
                "factor_conversion": "1.000",
                "es_principal": True,
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        self.producto_a.refresh_from_db()
        self.assertEqual(self.producto_a.codigo_barra, "7421000910022")

        # Agregar segundo código (caja de 12) al mismo producto
        r2 = inventario.post(
            f"/api/productos/{self.producto_a.id}/codigos-barra/",
            {
                "codigo": "17421000910029",
                "tipo_empaque": "caja",
                "factor_conversion": "12.000",
                "es_principal": False,
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 201, r2.content)
        self.producto_a.refresh_from_db()
        # El principal se mantiene sincronizado
        self.assertEqual(self.producto_a.codigo_barra, "7421000910022")
        self.assertEqual(self.producto_a.codigos_barra.count(), 2)

        # Bloquear código duplicado en otro producto (incluso con espacios / distinta capitalización)
        dup_post = inventario.post(
            f"/api/productos/{self.producto_b.id}/codigos-barra/",
            {"codigo": "  17421000910029  ", "tipo_empaque": "caja", "factor_conversion": "12"},
            format="json",
        )
        self.assertEqual(dup_post.status_code, 400, dup_post.content)

        # También bloquear duplicado desde PATCH de producto
        dup_patch = inventario.patch(
            f"/api/productos/{self.producto_b.id}/",
            {"codigo_barra": "7421000910022"},
            format="json",
        )
        self.assertEqual(dup_patch.status_code, 400, dup_patch.content)

        # Eliminar el código principal debe resincronizar Producto.codigo_barra con el restante
        del_resp = inventario.delete(f"/api/productos/{self.producto_a.id}/codigos-barra/{r1.data['id']}/")
        self.assertEqual(del_resp.status_code, 204)
        self.producto_a.refresh_from_db()
        self.assertEqual(self.producto_a.codigo_barra, "17421000910029")

    def test_resolucion_exacta_con_factor_conversion(self):
        ProductoCodigoBarra.objects.create(
            producto=self.producto_b,
            codigo="7501055300013",
            tipo_empaque="unidad",
            factor_conversion=Decimal("1.000"),
            es_principal=True,
        )
        ProductoCodigoBarra.objects.create(
            producto=self.producto_b,
            codigo="CAJA-ALAS-12",
            tipo_empaque="caja",
            factor_conversion=Decimal("12.000"),
            es_principal=False,
        )

        facturacion = self.login("facturacion")
        res = facturacion.get("/api/productos/resolver-codigo/?codigo=%20caja-alas-12%20")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.data["encontrado"])
        self.assertEqual(res.data["tipo_match"], "exacto")
        self.assertEqual(res.data["producto"]["id"], self.producto_b.id)
        self.assertEqual(res.data["tipo_empaque"], "caja")
        self.assertEqual(res.data["factor_conversion"], "12.000")
        self.assertIsNone(res.data["peso_detectado"])

    def test_resolucion_peso_variable_bascula(self):
        inventario = self.login("inventario")
        # Regla genérica más corta y regla específica más larga: debe ganar la más específica
        ReglaCodigoPesoVariable.objects.create(
            producto=self.producto_b,
            nombre="Genérica 20",
            prefijo="20",
            longitud_total=13,
            peso_inicio=7,
            peso_longitud=5,
            peso_decimales=3,
        )
        regla_resp = inventario.post(
            f"/api/productos/{self.producto_a.id}/reglas-peso/",
            {
                "nombre": "Caja Alitas Báscula EAN-13",
                "prefijo": "201032",
                "longitud_total": 13,
                "peso_inicio": 7,
                "peso_longitud": 5,
                "peso_decimales": 3,
            },
            format="json",
        )
        self.assertEqual(regla_resp.status_code, 201, regla_resp.content)

        # Código 13 dígitos: "201032" (0..5), "0" (6), "12450" (7..11 -> 12.450), "8" (12 check)
        codigo_bascula = "2010320124508"
        res = inventario.get(f"/api/productos/resolver-codigo/?codigo={codigo_bascula}")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.data["encontrado"])
        self.assertEqual(res.data["tipo_match"], "peso_variable")
        self.assertEqual(res.data["producto"]["id"], self.producto_a.id)
        self.assertEqual(res.data["tipo_empaque"], "caja")
        self.assertEqual(res.data["factor_conversion"], "1.000")
        self.assertEqual(res.data["peso_detectado"], "12.450")
        self.assertEqual(res.data["regla_nombre"], "Caja Alitas Báscula EAN-13")

        # Eliminar regla vía DELETE
        del_regla = inventario.delete(
            f"/api/productos/{self.producto_a.id}/reglas-peso/{regla_resp.data['id']}/"
        )
        self.assertEqual(del_regla.status_code, 204)

    def test_codigo_inexistente_devuelve_200_encontrado_false(self):
        facturacion = self.login("facturacion")
        res = facturacion.get("/api/productos/resolver-codigo/?codigo=9999999999999")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.data["encontrado"])
        self.assertEqual(res.data["codigo"], "9999999999999")

    def test_busqueda_q_por_codigo_secundario_y_payloads_pendientes_y_bodega(self):
        ProductoCodigoBarra.objects.create(
            producto=self.producto_a,
            codigo="7421000910022",
            tipo_empaque="unidad",
            factor_conversion=Decimal("1.000"),
            es_principal=True,
        )
        ProductoCodigoBarra.objects.create(
            producto=self.producto_a,
            codigo="BOLSA-ALITAS-SEC",
            tipo_empaque="bolsa",
            factor_conversion=Decimal("5.000"),
            es_principal=False,
        )

        # 1) /api/productos/?q= encuentra por código secundario
        inventario = self.login("inventario")
        list_resp = inventario.get("/api/productos/?q=BOLSA-ALITAS-SEC")
        self.assertEqual(list_resp.status_code, 200, list_resp.content)
        results = list_resp.data["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], self.producto_a.id)
        self.assertEqual(len(results[0]["codigos_barra"]), 2)

        # 2) /api/mobile/v1/products/general/?q= encuentra por código secundario
        vendedor = self.login("vendedor")
        mob_resp = vendedor.get("/api/mobile/v1/products/general/?q=BOLSA-ALITAS-SEC")
        self.assertEqual(mob_resp.status_code, 200, mob_resp.content)
        self.assertEqual(len(mob_resp.data["results"]), 1)
        self.assertEqual(mob_resp.data["results"][0]["id"], self.producto_a.id)

        # 3) /api/bodega/opciones/ incluye codigos_barra
        bod_resp = inventario.get("/api/bodega/opciones/")
        self.assertEqual(bod_resp.status_code, 200, bod_resp.content)
        prod_a_opt = next(p for p in bod_resp.data["productos"] if p["id"] == self.producto_a.id)
        self.assertEqual(prod_a_opt["codigo_barra"], "7421000910022")
        self.assertEqual(
            {cb["codigo"] for cb in prod_a_opt["codigos_barra"]},
            {"7421000910022", "BOLSA-ALITAS-SEC"},
        )

        # 4) _pendientes incluye codigo_barra y codigos_barra
        ubic_pdv, _ = Ubicacion.objects.get_or_create(
            codigo="PDV-SALA-TEST",
            defaults={
                "nombre": "Sala Test",
                "tipo": TipoUbicacion.PUNTO_VENTA,
                "punto_venta": self.punto,
                "activa": True,
            },
        )
        Existencia.objects.create(
            ubicacion=ubic_pdv,
            producto=self.producto_a,
            lote="L-TEST",
            clave=clave_de("L-TEST", None, ubic_pdv.id),
            cantidad=Decimal("10.000"),
        )
        pendientes = _pendientes(self.punto, self.cliente)
        item_a = next(p for p in pendientes if p["producto_nombre"] == self.producto_a.nombre)
        self.assertEqual(item_a["codigo_barra"], "7421000910022")
        self.assertEqual(set(item_a["codigos_barra"]), {"7421000910022", "BOLSA-ALITAS-SEC"})
