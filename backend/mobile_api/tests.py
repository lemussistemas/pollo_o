import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import Existencia, Movimiento, TipoMovimiento
from bodega.services import aplicar_movimiento
from distribucion.models import Carga, EstadoCarga, MovimientoVehiculo, TipoMovimientoVehiculo, Vehiculo
from facturacion.models import EstadoSincronizacion, Factura, IncidenteSincronizacion, OrigenFactura
from productos.models import Categoria, Producto

User = get_user_model()


class MobileApiIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.vendedor = User.objects.get(username="vendedor")
        cls.gerencia = User.objects.get(username="gerencia")
        cls.contador = User.objects.get(username="contador")

        cls.vehiculo = Vehiculo.objects.get(codigo="camion-1")
        cls.vehiculo.vendedor = cls.vendedor
        cls.vehiculo.save(update_fields=["vendedor"])
        cls.otro_vehiculo = Vehiculo.objects.get(codigo="camion-2")

        cls.cat_avicola = Categoria.objects.create(nombre="AVICOLA", activa=True)
        cls.cat_emb = Categoria.objects.create(nombre="EMBUTIDOS", activa=True)

        cls.prod_lb = Producto.objects.create(
            codigo="0112",
            nombre="ALAS DE POLLO PROG",
            categoria=cls.cat_avicola,
            categoria_confirmada=True,
            unidad="libra",
            precio_base=Decimal("68.00"),
            precio_minimo=Decimal("60.00"),
            activo=True,
        )
        cls.prod_un = Producto.objects.create(
            codigo="1024",
            nombre="MEDALLONES DE POLLO 20 U",
            categoria=cls.cat_emb,
            categoria_confirmada=True,
            unidad="unidad",
            precio_base=Decimal("76.00"),
            activo=True,
        )
        cls.prod_inactivo = Producto.objects.create(
            codigo="1551",
            nombre="Distribucion de Productos en Olanchito Yoro",
            unidad="unidad",
            precio_base=Decimal("1.96"),
            activo=False,
        )

        # Put real stock in warehouse
        for prod, qty in ((cls.prod_lb, Decimal("50.000")), (cls.prod_un, Decimal("30.000"))):
            mov = Movimiento.objects.create(
                tipo=TipoMovimiento.INGRESO,
                producto=prod,
                cantidad=qty,
                nota="Ingreso inicial",
                creado_por=cls.gerencia,
            )
            aplicar_movimiento(mov)

    def mobile_login(self, username="vendedor", password=DEMO_PASSWORD):
        client = APIClient()
        res = client.post(
            "/api/mobile/v1/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        return client, res

    def test_auth_catalogs_customers_and_permissions(self):
        # 1. Contador is blocked from mobile API
        _, denied = self.mobile_login("contador")
        self.assertEqual(denied.status_code, 403)

        # 2. Vendedor login succeeds with full mobile profile
        client, res = self.mobile_login("vendedor")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["vehiculo_asignado"]["codigo"], "camion-1")
        self.assertEqual(res.data["punto_venta"]["code"], "ruta_foranea")
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")

        # Refresh & me & logout
        ref = client.post("/api/mobile/v1/auth/refresh/", {"refresh": res.data["refresh"]}, format="json")
        self.assertEqual(ref.status_code, 200)
        me = client.get("/api/mobile/v1/users/me/")
        self.assertEqual(me.status_code, 200)
        veh = client.get("/api/mobile/v1/vehicles/assigned/")
        self.assertEqual(veh.status_code, 200)
        self.assertEqual(veh.data["vehiculo"]["id"], self.vehiculo.id)

        # 3. Products: only active, exact leading zeros, incremental sync
        prods = client.get("/api/mobile/v1/products/")
        self.assertEqual(prods.status_code, 200)
        codes = [p["codigo"] for p in prods.data["results"]]
        self.assertIn("0112", codes)
        self.assertNotIn("1551", codes)

        inc = client.get("/api/mobile/v1/products/", {"updated_after": timezone.now().isoformat()})
        self.assertEqual(inc.status_code, 200)
        self.assertEqual(inc.data["count"], 0)

        # 4. Categories
        cats = client.get("/api/mobile/v1/categories/")
        self.assertEqual(cats.status_code, 200)
        self.assertEqual(cats.data["count"], 2)

        # 5. Customer creation, validation & offline UUID idempotency
        bad_cli = client.post("/api/mobile/v1/customers/", {"nombre": "Sin Tel"}, format="json")
        self.assertEqual(bad_cli.status_code, 400)

        cli_uuid = str(uuid.uuid4())
        created = client.post(
            "/api/mobile/v1/customers/",
            {
                "mobile_uuid": cli_uuid,
                "nombre": "Pulpería Ruta 1",
                "telefono": "99112233",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "direccion": "Centro",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        cli_id = created.data["cliente"]["id"]

        # Resending same UUID is idempotent
        again = client.post(
            "/api/mobile/v1/customers/",
            {
                "mobile_uuid": cli_uuid,
                "nombre": "Pulpería Ruta 1",
                "telefono": "99112233",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
            },
            format="json",
        )
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.data["status"], "already_synced")
        self.assertEqual(again.data["cliente"]["id"], cli_id)

        # Logout
        out = client.post("/api/mobile/v1/auth/logout/")
        self.assertEqual(out.status_code, 200)

    def test_catalog_includes_bodega_stock_and_customers_unfiltered(self):
        from clientes.models import Cliente, PuntoVenta

        # Producto inactivo pero con existencia positiva en bodega debe incluirse en catálogo móvil
        prod_con_stock_inactivo = Producto.objects.create(
            codigo="9991",
            nombre="PRODUCTO BODEGA INACTIVO",
            unidad="libra",
            precio_base=Decimal("100.00"),
            activo=False,
        )
        mov = Movimiento.objects.create(
            tipo=TipoMovimiento.INGRESO,
            producto=prod_con_stock_inactivo,
            cantidad=Decimal("12.500"),
            nota="Ingreso bodega",
            creado_por=self.gerencia,
        )
        aplicar_movimiento(mov)

        # Cliente sin vendedor y cliente de otro vendedor en distinta zona/ruta
        punto = PuntoVenta.objects.filter(code="ruta_foranea").first() or PuntoVenta.objects.first()
        otro_vendedor = User.objects.create_user(
            username="otro_vend",
            password=DEMO_PASSWORD,
            role=self.vendedor.role,
            is_active=True,
        )
        Cliente.objects.create(
            nombre="Cliente Sin Vendedor",
            telefono="99000001",
            zona="24_de_mayo",
            ruta="olanchito",
            punto=punto,
            vendedor=None,
            activo=True,
        )
        Cliente.objects.create(
            nombre="Cliente Otro Vendedor",
            telefono="99000002",
            zona="tierra_blanca",
            ruta="valle_arriba",
            punto=punto,
            vendedor=otro_vendedor,
            activo=True,
        )

        client, res = self.mobile_login("vendedor")
        self.assertEqual(res.status_code, 200)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")

        prods = client.get("/api/mobile/v1/products/")
        self.assertEqual(prods.status_code, 200)
        by_code = {p["codigo"]: p for p in prods.data["results"]}
        self.assertIn("9991", by_code)
        self.assertEqual(by_code["9991"]["existencia_bodega"], 12.5)
        self.assertEqual(set(by_code["9991"]["precios_categoria"].keys()), {"1", "2", "3", "4", "5"})

        custs = client.get("/api/mobile/v1/customers/")
        self.assertEqual(custs.status_code, 200, custs.content)
        by_name = {c["nombre"]: c for c in custs.data["results"]}
        self.assertIn("Cliente Sin Vendedor", by_name)
        self.assertIn("Cliente Otro Vendedor", by_name)
        self.assertEqual(by_name["Cliente Sin Vendedor"]["zona"], "24 de Mayo")
        self.assertEqual(by_name["Cliente Sin Vendedor"]["ruta"], "Olanchito")
        self.assertEqual(by_name["Cliente Otro Vendedor"]["zona"], "Tierra Blanca")
        self.assertEqual(by_name["Cliente Otro Vendedor"]["ruta"], "Valle Arriba")

        # Producto activo sin stock en bodega NO sale en /products/, SÍ sale en /api/movil/productos-generales/
        prod_sin_stock = Producto.objects.create(
            codigo="8880",
            nombre="PRODUCTO SIN STOCK ACTIVO",
            unidad="unidad",
            precio_base=Decimal("55.00"),
            activo=True,
        )
        prods_after = client.get("/api/mobile/v1/products/")
        self.assertNotIn("8880", [p["codigo"] for p in prods_after.data["results"]])

        gen_prods = client.get("/api/movil/productos-generales/", {"q": "8880"})
        self.assertEqual(gen_prods.status_code, 200)
        self.assertEqual(gen_prods.data["count"], 1)
        self.assertEqual(gen_prods.data["results"][0]["existencia_bodega"], 0.0)

        # Vendedor solicita producto agotado; Gerencia lo habilita en Bodega
        req_res = client.post(
            "/api/movil/solicitudes-productos/",
            {
                "producto_id": prod_sin_stock.id,
                "cantidad_solicitada": "15.000",
                "nota_vendedor": "Cliente lo pide para mañana",
            },
            format="json",
        )
        self.assertEqual(req_res.status_code, 201, req_res.content)
        sol_id = req_res.data["solicitud"]["id"]

        my_reqs = client.get("/api/movil/solicitudes-productos/")
        self.assertEqual(my_reqs.status_code, 200)
        self.assertEqual(my_reqs.data["count"], 1)

        ger_client = APIClient()
        ger_client.force_authenticate(user=self.gerencia)
        list_ger = ger_client.get("/api/distribucion/solicitudes-productos/?estado=PENDIENTE")
        self.assertEqual(list_ger.status_code, 200)
        self.assertEqual(list_ger.data["pendientes_count"], 1)

        resp_ger = ger_client.post(
            f"/api/distribucion/solicitudes-productos/{sol_id}/responder/",
            {"estado": "DISPONIBLE_EN_BODEGA", "respuesta_gerencia": "Listo en bodega"},
            format="json",
        )
        self.assertEqual(resp_ger.status_code, 200, resp_ger.content)
        self.assertEqual(resp_ger.data["solicitud"]["estado"], "DISPONIBLE_EN_BODEGA")

        # Ahora 8880 ya aparece en el catálogo móvil con existencia_bodega == 15.0
        prods_enabled = client.get("/api/mobile/v1/products/")
        enabled_by_code = {p["codigo"]: p for p in prods_enabled.data["results"]}
        self.assertIn("8880", enabled_by_code)
        self.assertEqual(enabled_by_code["8880"]["existencia_bodega"], 15.0)

        # ClientePreciosView responde 200 sin error 500
        cli_id = by_name["Cliente Sin Vendedor"]["id"]
        cli_prices = ger_client.get(f"/api/clientes/{cli_id}/precios/")
        self.assertEqual(cli_prices.status_code, 200, cli_prices.content)
        self.assertGreaterEqual(len(cli_prices.data["niveles_precio"]), 5)
        self.assertGreater(cli_prices.data["productos"][0]["existencia_bodega"], 0)

    def test_transfers_offline_invoicing_idempotency_conflicts_and_react_integration(self):
        client, res = self.mobile_login("vendedor")
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        today = timezone.localdate().isoformat()

        # 1. Requesting more than warehouse stock fails cleanly
        too_much = client.post(
            "/api/mobile/v1/transfers/",
            {"fecha": today, "items": [{"producto_id": self.prod_lb.id, "cantidad": "999.000"}]},
            format="json",
        )
        self.assertEqual(too_much.status_code, 400)

        # 2. Valid warehouse -> vehicle transfer
        transfer_uuid = str(uuid.uuid4())
        tr = client.post(
            "/api/mobile/v1/transfers/",
            {
                "mobile_uuid": transfer_uuid,
                "fecha": today,
                "items": [
                    {"producto_id": self.prod_lb.id, "cantidad": "20.000"},
                    {"producto_id": self.prod_un.id, "cantidad": "10.000"},
                ],
            },
            format="json",
        )
        self.assertEqual(tr.status_code, 201, tr.content)
        transfer_id = tr.data["transfer"]["transfer_id"]
        # Warehouse stock dropped from 50 -> 30 and 30 -> 20
        self.assertEqual(Existencia.objects.get(producto=self.prod_lb).cantidad, Decimal("30.000"))
        self.assertEqual(Existencia.objects.get(producto=self.prod_un).cantidad, Decimal("20.000"))

        # Confirm receipt & start route
        conf = client.post(f"/api/mobile/v1/transfers/{transfer_id}/confirm/")
        self.assertEqual(conf.status_code, 200, conf.content)
        self.assertEqual(conf.data["status"], "en_ruta")
        self.assertEqual(Carga.objects.get(pk=transfer_id).estado, EstadoCarga.EN_RUTA)

        # Create customer
        cli_res = client.post(
            "/api/mobile/v1/customers/",
            {
                "nombre": "Cliente Foráneo Test",
                "telefono": "98001122",
                "zona": "tierra_blanca",
                "ruta": "valle_arriba",
            },
            format="json",
        )
        cliente_id = cli_res.data["cliente"]["id"]

        # 3. Credit payment MUST be rejected for vendedores foráneos
        inv_credit = client.post(
            "/api/mobile/v1/invoices/",
            {
                "uuid": str(uuid.uuid4()),
                "vehiculo_id": self.vehiculo.id,
                "transfer_id": transfer_id,
                "cliente_id": cliente_id,
                "secuencia_local": 1,
                "forma_pago": "credito",
                "lineas": [
                    {
                        "producto_id": self.prod_lb.id,
                        "codigo_producto": "0112",
                        "descripcion": "ALAS DE POLLO PROG",
                        "categoria": "AVICOLA",
                        "unidad_medida": "LB",
                        "unidades": "0",
                        "libras": "5.000",
                        "precio_unitario": "68.00",
                        "importe": "340.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(inv_credit.status_code, 400)
        self.assertEqual(inv_credit.data["reason"], "credito_no_permitido")

        # 4. Online invoice succeeds (efectivo) & deducts ONLY from vehicle, NOT warehouse!
        uid1 = str(uuid.uuid4())
        inv1_payload = {
            "uuid": uid1,
            "vehiculo_id": self.vehiculo.id,
            "transfer_id": transfer_id,
            "cliente_id": cliente_id,
            "emitida_local_en": timezone.now().isoformat(),
            "secuencia_local": 1,
            "dispositivo_id": "S23-ULTRA",
            "forma_pago": "efectivo",
            "lineas": [
                {
                    "producto_id": self.prod_lb.id,
                    "codigo_producto": "0112",
                    "descripcion": "ALAS DE POLLO PROG",
                    "categoria": "AVICOLA",
                    "unidad_medida": "LB",
                    "unidades": "0",
                    "libras": "5.000",
                    "precio_unitario": "65.00",  # historical price preserved!
                    "importe": "325.00",
                }
            ],
        }
        inv1 = client.post("/api/mobile/v1/invoices/", inv1_payload, format="json")
        self.assertEqual(inv1.status_code, 201, inv1.content)
        self.assertEqual(inv1.data["status"], "synced")
        self.assertFalse(inv1.data["es_documento_fiscal"])

        # Warehouse STILL 30.000 (unchanged!), vehicle dropped from 20 -> 15!
        self.assertEqual(Existencia.objects.get(producto=self.prod_lb).cantidad, Decimal("30.000"))
        inv_check = client.get("/api/mobile/v1/inventory/vehicle/", {"fecha": today})
        lb_line = next(l for l in inv_check.data["carga"]["lineas"] if l["codigo"] == "0112")
        self.assertEqual(Decimal(lb_line["disponible"]), Decimal("15.000"))
        self.assertEqual(
            MovimientoVehiculo.objects.filter(tipo=TipoMovimientoVehiculo.VENTA_RUTA, vehiculo=self.vehiculo).count(),
            1,
        )

        # 5. Batch sync: duplicate uid1 + valid out-of-order seq #3 + inventory conflict (asking 99 lb)
        uid_seq3 = str(uuid.uuid4())
        uid_conflict = str(uuid.uuid4())
        batch = client.post(
            "/api/mobile/v1/invoices/batch/",
            {
                "invoices": [
                    inv1_payload,  # duplicate -> already_synced
                    {
                        "uuid": uid_seq3,
                        "vehiculo_id": self.vehiculo.id,
                        "transfer_id": transfer_id,
                        "cliente_id": cliente_id,
                        "secuencia_local": 3,  # gap from 1 -> 3: fuera_de_orden!
                        "dispositivo_id": "S23-ULTRA",
                        "forma_pago": "transferencia",
                        "referencia_pago": "TRF-881",
                        "lineas": [
                            {
                                "producto_id": self.prod_un.id,
                                "codigo_producto": "1024",
                                "descripcion": "MEDALLONES DE POLLO 20 U",
                                "categoria": "EMBUTIDOS",
                                "unidad_medida": "UN",
                                "unidades": "2.000",
                                "libras": "0.000",
                                "precio_unitario": "76.00",
                                "importe": "152.00",
                            }
                        ],
                    },
                    {
                        "uuid": uid_conflict,
                        "vehiculo_id": self.vehiculo.id,
                        "transfer_id": transfer_id,
                        "cliente_id": cliente_id,
                        "secuencia_local": 4,
                        "forma_pago": "efectivo",
                        "lineas": [
                            {
                                "producto_id": self.prod_lb.id,
                                "codigo_producto": "0112",
                                "descripcion": "ALAS DE POLLO PROG",
                                "categoria": "AVICOLA",
                                "unidad_medida": "LB",
                                "unidades": "0",
                                "libras": "99.000",  # exceeds remaining 15.000!
                                "precio_unitario": "68.00",
                                "importe": "6732.00",
                            }
                        ],
                    },
                ]
            },
            format="json",
        )
        self.assertEqual(batch.status_code, 200, batch.content)
        self.assertEqual(batch.data["summary"]["already_synced"], 1)
        self.assertEqual(batch.data["summary"]["synced"], 1)
        self.assertEqual(batch.data["summary"]["conflict"], 1)

        by_uuid = {r["uuid"]: r for r in batch.data["results"]}
        self.assertEqual(by_uuid[uid1]["status"], "already_synced")
        self.assertEqual(by_uuid[uid_seq3]["estado_sincronizacion"], EstadoSincronizacion.FUERA_DE_ORDEN)
        self.assertEqual(by_uuid[uid_conflict]["status"], "conflict")
        self.assertTrue(IncidenteSincronizacion.objects.filter(mobile_uuid=uid_conflict).exists())

        # Duplicate uid1 did NOT deduct vehicle stock twice (still 15.000 lb left!)
        inv_after = client.get("/api/mobile/v1/inventory/vehicle/", {"fecha": today})
        lb_after = next(l for l in inv_after.data["carga"]["lineas"] if l["codigo"] == "0112")
        self.assertEqual(Decimal(lb_after["disponible"]), Decimal("15.000"))

        # 6. Sync status reflects synced invoices + pending conflict
        st = client.get("/api/mobile/v1/sync/status/")
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.data["facturas_sincronizadas_hoy"], 2)
        self.assertEqual(len(st.data["conflictos_pendientes"]), 1)

        # 7. React Integration: Gerencia sees mobile invoices in /api/reportes/categorias/ & /api/facturacion/ruta/
        gerencia_client, g_res = self.mobile_login("gerencia")
        gerencia_client.credentials(HTTP_AUTHORIZATION=f"Bearer {g_res.data['access']}")
        rep = gerencia_client.get("/api/reportes/categorias/", {"ruta": "valle_arriba"})
        self.assertEqual(rep.status_code, 200, rep.content)
        cats = {r["categoria"]: r for r in rep.data["general"]}
        self.assertEqual(Decimal(cats["AVICOLA"]["total"]), Decimal("325.00"))
        self.assertEqual(Decimal(cats["EMBUTIDOS"]["total"]), Decimal("152.00"))

        ruta_web = gerencia_client.get("/api/facturacion/ruta/", {"vehiculo": self.vehiculo.id, "fecha": today})
        self.assertEqual(ruta_web.status_code, 200)
        android_facs = [f for f in ruta_web.data["facturas"] if f["origen"] == OrigenFactura.ANDROID]
        self.assertEqual(len(android_facs), 2)
