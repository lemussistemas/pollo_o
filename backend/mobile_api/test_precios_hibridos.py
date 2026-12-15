import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import Movimiento, TipoMovimiento
from bodega.services import aplicar_movimiento
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, CargaLinea, EstadoCarga, Vehiculo
from facturacion.models import Factura, FacturaLinea, TipoPrecioLinea
from productos.models import Categoria, PrecioEspecialCliente, Producto

User = get_user_model()


class EsquemaPreciosHibridoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.vendedor = User.objects.get(username="vendedor")
        cls.gerencia = User.objects.get(username="gerencia")

        cls.vehiculo = Vehiculo.objects.get(codigo="camion-1")
        cls.vehiculo.vendedor = cls.vendedor
        cls.vehiculo.save(update_fields=["vendedor"])

        cls.punto_ruta = PuntoVenta.objects.filter(code="ruta_foranea").first() or PuntoVenta.objects.first()
        cls.cliente_a = Cliente.objects.create(
            nombre="Pulpería El Centro",
            telefono="99001122",
            zona="24_de_mayo",
            ruta="olanchito",
            punto=cls.punto_ruta,
            vendedor=cls.vendedor,
            activo=True,
        )
        cls.cliente_b = Cliente.objects.create(
            nombre="Abarrotería La Esquina",
            telefono="99003344",
            zona="24_de_mayo",
            ruta="olanchito",
            punto=cls.punto_ruta,
            vendedor=cls.vendedor,
            activo=True,
        )

        cls.cat = Categoria.objects.create(nombre="POLLO", activa=True)
        cls.prod_con_min = Producto.objects.create(
            codigo="P-100",
            nombre="Pollo Entero Premium",
            categoria=cls.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            precio_base=Decimal("100.00"),
            precio_minimo=Decimal("85.00"),
            activo=True,
        )
        cls.prod_sin_min = Producto.objects.create(
            codigo="P-200",
            nombre="Menudo Fresco",
            categoria=cls.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            precio_base=Decimal("70.00"),
            precio_minimo=None,
            activo=True,
        )

        for prod in (cls.prod_con_min, cls.prod_sin_min):
            mov = Movimiento.objects.create(
                tipo=TipoMovimiento.INGRESO,
                producto=prod,
                cantidad=Decimal("100.000"),
                nota="Stock inicial tests precios",
                creado_por=cls.gerencia,
            )
            aplicar_movimiento(mov)

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def _auth_client(self, username):
        client = APIClient()
        res = client.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def _mobile_client(self, username="vendedor"):
        client = APIClient()
        res = client.post(
            "/api/mobile/v1/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def _crear_carga_en_ruta(self):
        client = self._mobile_client("vendedor")
        res = client.post(
            "/api/mobile/v1/transfers/",
            {
                "mobile_uuid": str(uuid.uuid4()),
                "fecha": timezone.localdate().isoformat(),
                "items": [
                    {"producto_id": self.prod_con_min.id, "cantidad": "30.000"},
                    {"producto_id": self.prod_sin_min.id, "cantidad": "20.000"},
                ],
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        transfer_id = res.data["transfer"]["transfer_id"]
        conf = client.post(f"/api/mobile/v1/transfers/{transfer_id}/confirm/", format="json")
        self.assertEqual(conf.status_code, 200, conf.content)
        return client, transfer_id

    def test_bloqueo_precio_debajo_del_minimo_y_auditoria_manual(self):
        client, transfer_id = self._crear_carga_en_ruta()

        # 1. Precio por debajo de precio_minimo (80 < 85) debe rechazarse con 400
        bad_res = client.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "transfer_id": transfer_id,
                "cliente_id": self.cliente_a.id,
                "forma_pago": "efectivo",
                "lineas": [
                    {
                        "producto_id": self.prod_con_min.id,
                        "cantidad": "2.000",
                        "libras": "2.000",
                        "unidad_medida": "LB",
                        "precio_unitario": "80.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(bad_res.status_code, 400, bad_res.content)
        self.assertEqual(bad_res.data["status"], "rejected")
        self.assertEqual(bad_res.data["reason"], "precio_bajo_minimo")

        # 2. Precio nominal >= mínimo pero con descuento que baja el neto debajo del mínimo -> 400
        sneaky_res = client.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "transfer_id": transfer_id,
                "cliente_id": self.cliente_a.id,
                "forma_pago": "efectivo",
                "lineas": [
                    {
                        "producto_id": self.prod_con_min.id,
                        "cantidad": "1.000",
                        "libras": "1.000",
                        "unidad_medida": "LB",
                        "precio_unitario": "90.00",
                        "descuento": "10.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(sneaky_res.status_code, 400, sneaky_res.content)
        self.assertEqual(sneaky_res.data["reason"], "precio_bajo_minimo")

        # 3. Producto sin precio_minimo: el piso es precio_base (70.00)
        bad_sin_min = client.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "transfer_id": transfer_id,
                "cliente_id": self.cliente_a.id,
                "forma_pago": "efectivo",
                "lineas": [
                    {
                        "producto_id": self.prod_sin_min.id,
                        "cantidad": "1.000",
                        "libras": "1.000",
                        "unidad_medida": "LB",
                        "precio_unitario": "65.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(bad_sin_min.status_code, 400, bad_sin_min.content)
        self.assertEqual(bad_sin_min.data["reason"], "precio_bajo_minimo")

        # 4. Precio dentro del rango permitido [85.00, 100.00] -> 201 y auditoría manual
        ok_res = client.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "transfer_id": transfer_id,
                "cliente_id": self.cliente_a.id,
                "forma_pago": "efectivo",
                "lineas": [
                    {
                        "producto_id": self.prod_con_min.id,
                        "cantidad": "2.000",
                        "libras": "2.000",
                        "unidad_medida": "LB",
                        "precio_unitario": "88.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(ok_res.status_code, 201, ok_res.content)
        fac = Factura.objects.get(pk=ok_res.data["factura_id"])
        self.assertEqual(fac.total_documento, Decimal("176.00"))
        linea = fac.lineas.first()
        self.assertEqual(linea.precio_lista, Decimal("100.00"))
        self.assertEqual(linea.precio_aplicado, Decimal("88.00"))
        self.assertEqual(linea.descuento_unitario, Decimal("12.00"))
        self.assertEqual(linea.descuento_total, Decimal("24.00"))
        self.assertEqual(linea.tipo_precio, TipoPrecioLinea.DESCUENTO_MANUAL)
        self.assertTrue(linea.uso_descuento_manual)
        self.assertFalse(linea.uso_precio_especial)

    def test_precios_especiales_permisos_autorizacion_y_facturacion(self):
        vendedor_web = self._auth_client("vendedor")
        gerencia_web = self._auth_client("gerencia")

        # 1. Vendedor no puede crear precios especiales -> 403
        denied = vendedor_web.post(
            "/api/productos/precios-especiales/",
            {
                "cliente_id": self.cliente_a.id,
                "producto_id": self.prod_con_min.id,
                "precio_especial": "90.00",
            },
            format="json",
        )
        self.assertEqual(denied.status_code, 403)

        # 2. Gerencia intenta precio bajo mínimo sin autorización explícita -> 400
        blocked = gerencia_web.post(
            "/api/productos/precios-especiales/",
            {
                "cliente_id": self.cliente_a.id,
                "producto_id": self.prod_con_min.id,
                "precio_especial": "80.00",
            },
            format="json",
        )
        self.assertEqual(blocked.status_code, 400)

        # 3. Gerencia autoriza explícitamente bajo mínimo -> 201
        created = gerencia_web.post(
            "/api/productos/precios-especiales/",
            {
                "cliente_id": self.cliente_a.id,
                "producto_id": self.prod_con_min.id,
                "precio_especial": "80.00",
                "autorizar_bajo_minimo": True,
                "motivo_autorizacion": "Cliente mayorista autorizado por Gerencia",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertTrue(created.data["autorizado_bajo_minimo"])

        # 4. Vendedor factura a cliente_a al precio especial autorizado (80.00) -> 201
        mobile, transfer_id = self._crear_carga_en_ruta()
        ok_esp = mobile.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "transfer_id": transfer_id,
                "cliente_id": self.cliente_a.id,
                "forma_pago": "efectivo",
                "lineas": [
                    {
                        "producto_id": self.prod_con_min.id,
                        "cantidad": "3.000",
                        "libras": "3.000",
                        "unidad_medida": "LB",
                        "precio_unitario": "80.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(ok_esp.status_code, 201, ok_esp.content)
        fac = Factura.objects.get(pk=ok_esp.data["factura_id"])
        self.assertEqual(fac.total_documento, Decimal("240.00"))
        linea = fac.lineas.first()
        self.assertEqual(linea.precio_lista, Decimal("100.00"))
        self.assertEqual(linea.precio_aplicado, Decimal("80.00"))
        self.assertEqual(linea.descuento_unitario, Decimal("20.00"))
        self.assertEqual(linea.descuento_total, Decimal("60.00"))
        self.assertEqual(linea.tipo_precio, TipoPrecioLinea.ESPECIAL_CLIENTE)
        self.assertTrue(linea.uso_precio_especial)
        self.assertFalse(linea.uso_descuento_manual)

        # 5. Cliente B (sin precio especial) NO puede facturarse a 80.00 -> 400
        bad_b = mobile.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "transfer_id": transfer_id,
                "cliente_id": self.cliente_b.id,
                "forma_pago": "efectivo",
                "lineas": [
                    {
                        "producto_id": self.prod_con_min.id,
                        "cantidad": "1.000",
                        "libras": "1.000",
                        "unidad_medida": "LB",
                        "precio_unitario": "80.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(bad_b.status_code, 400, bad_b.content)
        self.assertEqual(bad_b.data["reason"], "precio_bajo_minimo")

        # 6. Cierre del día refleja auditoría de descuentos por vendedor
        cierre = gerencia_web.get(f"/api/contabilidad/cierre-dia/?fecha={timezone.localdate().isoformat()}")
        self.assertEqual(cierre.status_code, 200, cierre.content)
        aud = cierre.data["auditoria_descuentos"]
        self.assertEqual(aud["totales"]["descuento_especial"], "60.00")
        self.assertEqual(aud["totales"]["descuento_total"], "60.00")
        self.assertEqual(len(aud["por_vendedor"]), 1)

    def test_sync_movil_incluye_precio_minimo_y_precios_especiales_activos(self):
        PrecioEspecialCliente.objects.create(
            cliente=self.cliente_a,
            producto=self.prod_con_min,
            precio_especial=Decimal("90.00"),
            activo=True,
            actualizado_por=self.gerencia,
        )
        PrecioEspecialCliente.objects.create(
            cliente=self.cliente_b,
            producto=self.prod_con_min,
            precio_especial=Decimal("88.00"),
            activo=False,
            actualizado_por=self.gerencia,
        )

        mobile = self._mobile_client("vendedor")
        res = mobile.get("/api/mobile/v1/products/")
        self.assertEqual(res.status_code, 200, res.content)

        by_id = {p["id"]: p for p in res.data["results"]}
        self.assertEqual(by_id[self.prod_con_min.id]["precio_minimo"], "85.00")
        self.assertEqual(by_id[self.prod_con_min.id]["descuento_maximo_porcentaje"], "15.00")
        self.assertEqual(by_id[self.prod_sin_min.id]["precio_minimo"], "70.00")
        self.assertEqual(by_id[self.prod_sin_min.id]["descuento_maximo_porcentaje"], "0.00")

        # Solo precios especiales activos
        esp_list = res.data["precios_especiales"]
        self.assertEqual(len(esp_list), 1)
        self.assertEqual(esp_list[0]["cliente_id"], self.cliente_a.id)
        self.assertEqual(esp_list[0]["producto_id"], self.prod_con_min.id)
        self.assertEqual(esp_list[0]["precio_especial"], "90.00")

        # Agrupado por cliente_id y producto_id
        agrupado = res.data["precios_especiales_por_cliente"]
        self.assertIn(str(self.cliente_a.id), agrupado)
        self.assertNotIn(str(self.cliente_b.id), agrupado)
        self.assertEqual(agrupado[str(self.cliente_a.id)][str(self.prod_con_min.id)], "90.00")

    def test_estrategia_proteccion_costo_categoria_5_siempre_gana(self):
        # Caso 1: Producto de margen ajustado (ej. Menudos: venta L 22.00, costo L 18.00, margen mín 5%)
        # Con -18% ciego sería L 18.04 (0.2% ganancia); con protección, piso = 18 * 1.05 = L 18.90
        prod_ajustado = Producto.objects.create(
            codigo="P-300",
            nombre="Menudos Margen Ajustado",
            categoria=self.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            costo_ultimo=Decimal("18.0000"),
            costo_promedio=Decimal("18.0000"),
            precio_base=Decimal("22.00"),
            margen_minimo_porcentaje=Decimal("5.00"),
            precio_minimo=None,
            activo=True,
        )
        # Caso 2: Producto de buen margen (ej. Choripollo: venta L 40.00, costo L 25.40)
        # Con -18% Cat 5 = L 32.80 > 25.40 * 1.05 (26.67), habilita negociación real [32.80, 40.00]
        prod_holgado = Producto.objects.create(
            codigo="P-400",
            nombre="Choripollo Buen Margen",
            categoria=self.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            costo_ultimo=Decimal("25.4000"),
            costo_promedio=Decimal("25.4000"),
            precio_base=Decimal("40.00"),
            margen_minimo_porcentaje=Decimal("5.00"),
            precio_minimo=None,
            activo=True,
        )
        for p in (prod_ajustado, prod_holgado):
            mov = Movimiento.objects.create(
                tipo=TipoMovimiento.INGRESO,
                producto=p,
                cantidad=Decimal("20.000"),
                costo_unitario=p.costo_ultimo,
                nota="Ingreso test estrategia costo",
                creado_por=self.gerencia,
            )
            aplicar_movimiento(mov)

        mobile = self._mobile_client("vendedor")
        res = mobile.get("/api/mobile/v1/products/")
        self.assertEqual(res.status_code, 200, res.content)
        by_id = {p["id"]: p for p in res.data["results"]}

        # Menudos: precio_minimo protegido = 18.90 (Cat 5 nunca baja de costo + 5%)
        m = by_id[prod_ajustado.id]
        self.assertEqual(m["precio_minimo"], "18.90")
        cat5_m = next(n for n in m["precios_niveles"] if n["nivel"] == 5)
        self.assertEqual(cat5_m["precio"], "18.90")
        self.assertEqual(cat5_m["ganancia_unitaria"], "0.90")
        self.assertTrue(cat5_m["protegido_por_costo"])
        # Todas las categorías 1..5 estrictamente decrecientes y todas ganando > 0
        precios_m = [Decimal(n["precio"]) for n in m["precios_niveles"]]
        self.assertEqual(precios_m[0], Decimal("22.00"))
        self.assertEqual(precios_m[-1], Decimal("18.90"))
        self.assertTrue(all(precios_m[i] > precios_m[i + 1] for i in range(len(precios_m) - 1)))
        self.assertTrue(all(Decimal(n["ganancia_unitaria"]) >= Decimal("0.90") for n in m["precios_niveles"]))

        # Choripollo: vendedor ahora SÍ tiene margen para negociar hasta L 32.80 (-18%)
        c = by_id[prod_holgado.id]
        self.assertEqual(c["precio_minimo"], "32.80")
        self.assertEqual(c["descuento_maximo_porcentaje"], "18.00")
        cat5_c = next(n for n in c["precios_niveles"] if n["nivel"] == 5)
        self.assertEqual(cat5_c["precio"], "32.80")
        self.assertEqual(cat5_c["ganancia_unitaria"], "7.40")

        # Gerencia NO puede guardar un precio_minimo manual debajo del piso de rentabilidad
        ger = self._auth_client("gerencia")
        bad_min = ger.patch(
            f"/api/productos/{prod_ajustado.id}/",
            {"precio_minimo": "18.20"},
            format="json",
        )
        self.assertEqual(bad_min.status_code, 400, bad_min.content)
        # Gerencia SÍ puede editar costo_ultimo y margen_minimo_porcentaje
        ok_edit = ger.patch(
            f"/api/productos/{prod_ajustado.id}/",
            {"costo_ultimo": "19.00", "margen_minimo_porcentaje": "10.00"},
            format="json",
        )
        self.assertEqual(ok_edit.status_code, 200, ok_edit.content)
        self.assertEqual(ok_edit.data["costo_referencia"], "19.00")
        self.assertEqual(ok_edit.data["piso_rentabilidad"], "20.90")
        self.assertEqual(ok_edit.data["precio_piso"], "20.90")
