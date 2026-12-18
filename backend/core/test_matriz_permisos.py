import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.catalog import PERMISSIONS
from accounts.models import AccessLevel, Role, RoleCode
from accounts.serializers import UserSerializer
from bodega.models import Existencia, TipoUbicacion, Ubicacion
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, EstadoCarga, LiquidacionRuta, Vehiculo
from libros.models import Proveedor
from productos.models import Categoria, Producto, UnidadMedida

User = get_user_model()


class MatrizPermisosTests(TestCase):
    def setUp(self):
        self.role_admin = Role.objects.get(code=RoleCode.ADMIN)
        self.role_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        self.role_facturacion = Role.objects.get(code=RoleCode.FACTURACION)
        self.role_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)
        self.role_bodega = Role.objects.get(code=RoleCode.INVENTARIO)

        self.gerente = User.objects.create_user(
            username="matriz_gerencia",
            password="Password123!",
            first_name="Gerencia",
            last_name="Matriz",
            role=self.role_gerencia,
            is_staff=True,
            is_superuser=False,
        )
        self.admin_user = User.objects.create_user(
            username="matriz_admin",
            password="Password123!",
            first_name="Admin",
            last_name="Matriz",
            role=self.role_admin,
            is_staff=True,
            is_superuser=False,
        )
        self.superuser = User.objects.create_superuser(
            username="matriz_super",
            password="Password123!",
            email="super@matriz.local",
            first_name="Super",
            last_name="Matriz",
        )
        self.facturacion = User.objects.create_user(
            username="matriz_facturacion",
            password="Password123!",
            first_name="Facturacion",
            last_name="Matriz",
            role=self.role_facturacion,
        )
        self.vendedor = User.objects.create_user(
            username="matriz_vendedor",
            password="Password123!",
            first_name="Vendedor",
            last_name="Matriz",
            role=self.role_vendedor,
        )
        self.bodega = User.objects.create_user(
            username="matriz_bodega",
            password="Password123!",
            first_name="Bodega",
            last_name="Matriz",
            role=self.role_bodega,
        )

        self.bodega_ubic = Ubicacion.objects.create(
            nombre="Bodega Principal Matriz",
            codigo="BOD-MATRIZ",
            tipo=TipoUbicacion.BODEGA_PRINCIPAL,
            activa=True,
        )
        self.pv_gerencia = PuntoVenta.objects.create(code="pv_m_ger", name="PDV Gerencia", activo=True)
        self.pv_admin = PuntoVenta.objects.create(code="pv_m_adm", name="PDV Admin", activo=True)
        self.pv_super = PuntoVenta.objects.create(code="pv_m_sup", name="PDV Super", activo=True)
        self.pv_fact = PuntoVenta.objects.create(code="pv_m_fac", name="PDV Facturación", activo=True)

        self.ubic_pdv = Ubicacion.objects.create(
            nombre="Sala PDV Matriz",
            codigo="UB-PDV-MATRIZ",
            tipo=TipoUbicacion.PUNTO_VENTA,
            punto_venta=self.pv_fact,
            activa=True,
        )

        self.categoria = Categoria.objects.create(nombre="Pollo Matriz")
        self.producto = Producto.objects.create(
            codigo="PROD-MATRIZ-01",
            nombre="Pollo Entero Matriz",
            categoria=self.categoria,
            unidad=UnidadMedida.LIBRA,
        )
        for punto, ubic in [
            (self.pv_gerencia, Ubicacion.objects.create(nombre="Sala Ger", codigo="UB-GER", tipo=TipoUbicacion.PUNTO_VENTA, punto_venta=self.pv_gerencia)),
            (self.pv_admin, Ubicacion.objects.create(nombre="Sala Adm", codigo="UB-ADM", tipo=TipoUbicacion.PUNTO_VENTA, punto_venta=self.pv_admin)),
            (self.pv_super, Ubicacion.objects.create(nombre="Sala Sup", codigo="UB-SUP", tipo=TipoUbicacion.PUNTO_VENTA, punto_venta=self.pv_super)),
            (self.pv_fact, self.ubic_pdv),
        ]:
            Existencia.objects.create(
                ubicacion=ubic,
                producto=self.producto,
                cantidad=Decimal("50.000"),
            )
            Cliente.objects.create(
                punto=punto,
                codigo=f"CLI-{punto.code}",
                nombre=f"Cliente {punto.name}",
                rtn="08011990123456",
                dias_credito=15,
                limite_credito=Decimal("5000.00"),
            )

        self.proveedor = Proveedor.objects.create(
            nombre="Proveedor Matriz S.A.",
            rtn="08019999000111",
            activo=True,
        )
        self.vehiculo = Vehiculo.objects.create(codigo="CAM-MATRIZ", nombre="Camión Matriz")

    def _client(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_migracion_catalogo_poblo_permisos_sin_duplicados(self):
        expected_codes = {code for code, *_ in PERMISSIONS}
        gerencia_perms = {p["code"]: p["level"] for p in UserSerializer(self.gerente).data["permissions"]}
        self.assertTrue(expected_codes.issubset(gerencia_perms.keys()))
        for code in expected_codes:
            self.assertEqual(gerencia_perms[code], AccessLevel.FULL, f"Permiso {code} no es FULL para gerencia")

    def test_gerencia_admin_y_superuser_acceso_full(self):
        fecha_hoy = timezone.localdate().isoformat()
        fecha_limite = (timezone.localdate() + timedelta(days=90)).isoformat()

        for idx, (user, punto) in enumerate(
            [
                (self.gerente, self.pv_gerencia),
                (self.admin_user, self.pv_admin),
                (self.superuser, self.pv_super),
            ],
            start=1,
        ):
            cli = self._client(user)

            # 1. Caja: ver y abrir turno
            self.assertEqual(cli.get("/api/caja/turnos/").status_code, 200)
            resp_caja = cli.post(
                "/api/caja/turnos/",
                {"punto_id": punto.id, "monto_inicial": "300.00"},
                format="json",
            )
            self.assertEqual(resp_caja.status_code, 201, resp_caja.data)

            # 2. Compras: consultar y crear compra
            self.assertEqual(cli.get("/api/compras/").status_code, 200)
            resp_compra = cli.post(
                "/api/compras/",
                {
                    "proveedor_id": self.proveedor.id,
                    "numero_factura": f"FAC-COMP-{idx}-{uuid.uuid4().hex[:6]}",
                    "fecha": fecha_hoy,
                    "condicion_pago": "credito",
                    "ubicacion_destino_id": self.bodega_ubic.id,
                    "lineas": [
                        {
                            "producto_id": self.producto.id,
                            "cantidad": "10.000",
                            "costo_unitario": "40.00",
                        }
                    ],
                },
                format="json",
            )
            self.assertEqual(resp_compra.status_code, 201, resp_compra.data)

            # 3. Facturas: consultar y emitir factura
            self.assertEqual(cli.get("/api/facturacion/facturas/", {"punto": punto.id}).status_code, 200)
            cliente = Cliente.objects.get(punto=punto)
            existencia = Existencia.objects.get(ubicacion__punto_venta=punto, producto=self.producto)
            resp_fac = cli.post(
                "/api/facturacion/facturas/",
                {
                    "client_uuid": str(uuid.uuid4()),
                    "is_offline_sync": True,
                    "punto_id": punto.id,
                    "cliente_id": cliente.id,
                    "fecha": fecha_hoy,
                    "lineas": [
                        {
                            "existencia_id": existencia.id,
                            "cantidad": "2.000",
                            "precio_unitario": "50.00",
                        }
                    ],
                    "pagos": [{"forma": "transferencia", "monto": "115.00"}],
                },
                format="json",
            )
            self.assertEqual(resp_fac.status_code, 201, resp_fac.data)

            # 4. Configuración SAR (emisor y rango por punto)
            resp_sar_emisor = cli.put(
                "/api/facturacion/configuracion-fiscal/",
                {"nombre_comercial": f"Pollo Rey {idx}"},
                format="json",
            )
            self.assertEqual(resp_sar_emisor.status_code, 200, resp_sar_emisor.data)

            resp_sar_rango = cli.put(
                f"/api/facturacion/configuracion-fiscal/puntos/{punto.id}/",
                {
                    "tipo": "FACTURA",
                    "serie": f"00{idx}-001-01",
                    "cai": f"ABCDEF-123456-789012-345678-901234-0{idx}",
                    "fecha_limite_emision": fecha_limite,
                    "desde": 1,
                    "hasta": 100,
                },
                format="json",
            )
            self.assertEqual(resp_sar_rango.status_code, 200, resp_sar_rango.data)

            # 5. Auto-aprobación de cierre de ruta
            carga = Carga.objects.create(
                vehiculo=self.vehiculo,
                fecha=timezone.localdate(),
                estado=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
                creado_por=user,
            )
            liq = LiquidacionRuta.objects.create(
                carga=carga,
                efectivo_esperado=Decimal("200.00"),
                efectivo_entregado=Decimal("200.00"),
                diferencia_monetaria=Decimal("0.00"),
                creado_por=user,
            )
            resp_liq = cli.post(
                f"/api/distribucion/liquidaciones/{liq.id}/decidir/",
                {"decision": "aprobar", "comentario": f"Auto-aprobación {user.username}"},
                format="json",
            )
            self.assertEqual(resp_liq.status_code, 200, resp_liq.data)

    def test_facturacion_caja_y_facturas_ok_pero_sar_403(self):
        cli = self._client(self.facturacion)
        fecha_hoy = timezone.localdate().isoformat()
        fecha_limite = (timezone.localdate() + timedelta(days=90)).isoformat()

        # Puede ver y abrir Caja
        self.assertEqual(cli.get("/api/caja/turnos/").status_code, 200)
        resp_caja = cli.post(
            "/api/caja/turnos/",
            {"punto_id": self.pv_fact.id, "monto_inicial": "200.00"},
            format="json",
        )
        self.assertEqual(resp_caja.status_code, 201, resp_caja.data)

        # Puede emitir facturas
        cliente = Cliente.objects.get(punto=self.pv_fact)
        existencia = Existencia.objects.get(ubicacion=self.ubic_pdv, producto=self.producto)
        resp_fac = cli.post(
            "/api/facturacion/facturas/",
            {
                "client_uuid": str(uuid.uuid4()),
                "is_offline_sync": True,
                "punto_id": self.pv_fact.id,
                "cliente_id": cliente.id,
                "fecha": fecha_hoy,
                "lineas": [
                    {
                        "existencia_id": existencia.id,
                        "cantidad": "1.000",
                        "precio_unitario": "50.00",
                    }
                ],
                "pagos": [{"forma": "efectivo", "monto": "57.50"}],
            },
            format="json",
        )
        self.assertEqual(resp_fac.status_code, 201, resp_fac.data)

        # 403 en Configuración SAR de Gerencia
        resp_sar_emisor = cli.put(
            "/api/facturacion/configuracion-fiscal/",
            {"nombre_comercial": "Intento Facturación"},
            format="json",
        )
        self.assertEqual(resp_sar_emisor.status_code, 403)

        resp_sar_rango = cli.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.pv_fact.id}/",
            {
                "tipo": "factura",
                "serie": "009-001-01",
                "cai": "ABCDEF-123456-789012-345678-901234-99",
                "fecha_limite_emision": fecha_limite,
                "desde": 1,
                "hasta": 50,
            },
            format="json",
        )
        self.assertEqual(resp_sar_rango.status_code, 403)

    def test_vendedor_y_bodega_reciben_403_en_sar_y_aprobaciones_gerencia(self):
        fecha_limite = (timezone.localdate() + timedelta(days=90)).isoformat()
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
            creado_por=self.vendedor,
        )
        liq = LiquidacionRuta.objects.create(
            carga=carga,
            efectivo_esperado=Decimal("100.00"),
            efectivo_entregado=Decimal("100.00"),
            diferencia_monetaria=Decimal("0.00"),
            creado_por=self.vendedor,
        )

        for user in (self.vendedor, self.bodega):
            cli = self._client(user)

            # 403 en Configuración SAR (emisor y rango)
            self.assertEqual(
                cli.put(
                    "/api/facturacion/configuracion-fiscal/",
                    {"nombre_comercial": f"Intento {user.username}"},
                    format="json",
                ).status_code,
                403,
            )
            self.assertEqual(
                cli.put(
                    f"/api/facturacion/configuracion-fiscal/puntos/{self.pv_fact.id}/",
                    {
                        "tipo": "FACTURA",
                        "serie": "008-001-01",
                        "cai": "ABCDEF-123456-789012-345678-901234-88",
                        "fecha_limite_emision": fecha_limite,
                        "desde": 1,
                        "hasta": 50,
                    },
                    format="json",
                ).status_code,
                403,
            )

            # 403 en aprobaciones de Gerencia (liquidación de ruta)
            self.assertEqual(
                cli.post(
                    f"/api/distribucion/liquidaciones/{liq.id}/decidir/",
                    {"decision": "aprobar", "comentario": "Intento no autorizado"},
                    format="json",
                ).status_code,
                403,
            )
