import json
import traceback
import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Q, Sum
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import (
    Compra,
    EstadoCompra,
    Existencia,
    TipoUbicacion,
    Ubicacion,
)
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, CargaLinea, EstadoCarga, Vehiculo
from facturacion.models import (
    EstadoFactura,
    Factura,
    FacturaLinea,
    RangoFiscal,
    TipoFiscal,
)
from libros.models import PartidaContable, Proveedor
from productos.models import NivelPrecio, PrecioCliente, Producto, TipoImpuesto, UnidadMedida

User = get_user_model()


class FullDayStressE2ETest(TestCase):
    """
    Batería E2E de día operativo completo usando APIClient (endpoints reales React + Android).
    No modifica lógica de negocio; registra cualquier fallo, HTTP 500, inconsistencia contable,
    de inventario o correlativos SAR en un reporte detallado.
    """

    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        self.hoy = timezone.localdate()
        self.hoy_str = self.hoy.isoformat()
        self.bugs = []
        self.http_500_count = 0
        self.total_requests = 0

        self.gerencia = User.objects.get(username="gerencia")
        self.contador = User.objects.get(username="contador")
        self.inventario_user = User.objects.get(username="inventario")
        self.facturacion_user = User.objects.get(username="facturacion")
        self.vendedor1 = User.objects.get(username="vendedor")

        rol_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)
        self.vendedor2, created = User.objects.get_or_create(
            username="vendedor2",
            defaults={
                "first_name": "Vendedor",
                "last_name": "Dos",
                "role": rol_vendedor,
                "is_active": True,
            },
        )
        if created:
            self.vendedor2.set_password(DEMO_PASSWORD)
            self.vendedor2.save(update_fields=["password"])

        self.vehiculo1 = Vehiculo.objects.get(codigo="camion-1")
        self.vehiculo1.vendedor = self.vendedor1
        self.vehiculo1.ruta_predeterminada = "olanchito"
        self.vehiculo1.save(update_fields=["vendedor", "ruta_predeterminada"])

        self.vehiculo2 = Vehiculo.objects.get(codigo="camion-2")
        self.vehiculo2.vendedor = self.vendedor2
        self.vehiculo2.ruta_predeterminada = "valle_arriba"
        self.vehiculo2.save(update_fields=["vendedor", "ruta_predeterminada"])

        self.vendedor1.vehiculo_asignado = self.vehiculo1
        self.vendedor1.save(update_fields=["vehiculo_asignado"])
        self.vendedor2.vehiculo_asignado = self.vehiculo2
        self.vendedor2.save(update_fields=["vehiculo_asignado"])

        self.punto_pdv = PuntoVenta.objects.get(code="sala_de_ventas")
        self.punto_ruta = PuntoVenta.objects.get(code="pulperias")
        self.punto_foranea = PuntoVenta.objects.get(code="ruta_foranea")

        self.bp, _ = Ubicacion.objects.get_or_create(
            codigo="bodega-principal",
            defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL, "activa": True},
        )

        # Productos variados (libra exento, unidad isv_15)
        self.prod_pollo = Producto.objects.create(
            codigo="STRESS-PE",
            nombre="Pollo Entero Fresco",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("45.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_pechuga = Producto.objects.create(
            codigo="STRESS-PCH",
            nombre="Pechuga Sin Hueso",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("72.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_chorizo = Producto.objects.create(
            codigo="STRESS-CHR",
            nombre="Chorizo Parrillero Paquete",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("110.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_alitas = Producto.objects.create(
            codigo="STRESS-ALI",
            nombre="Alitas Picantes Bandeja",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("95.00"),
            controla_lote=False,
            activo=True,
        )
        self.productos = [self.prod_pollo, self.prod_pechuga, self.prod_chorizo, self.prod_alitas]

        # Niveles de precio Cat. 1 a Cat. 5
        self.niveles = []
        defaults_niv = [
            (1, "Cat. 1", Decimal("0.00")),
            (2, "Cat. 2", Decimal("3.00")),
            (3, "Cat. 3", Decimal("6.00")),
            (4, "Cat. 4", Decimal("12.00")),
            (5, "Cat. 5", Decimal("18.00")),
        ]
        for lvl, nom, desc in defaults_niv:
            np_obj, _ = NivelPrecio.objects.get_or_create(
                nivel=lvl, defaults={"nombre": nom, "descuento_porcentaje": desc}
            )
            self.niveles.append(np_obj)

        # Clientes PDV y Ruta (contado y crédito) + categorías de descuento Cat. 1..5
        self.clientes_pdv = []
        self.clientes_ruta = []
        for idx in range(1, 6):
            desc_pct = self.niveles[idx - 1].descuento_porcentaje
            es_cred = True  # Habilitar crédito en clientes de prueba para combinar contado y crédito
            cli_pdv = Cliente.objects.create(
                codigo=f"PDV-CAT{idx}",
                nombre=f"Cliente PDV Cat.{idx}",
                rtn=f"0801199000010{idx}",
                punto=self.punto_pdv,
                telefono=f"9900-010{idx}",
                zona="centro",
                credito_habilitado=es_cred,
                limite_credito=Decimal("50000.00") if es_cred else None,
                dias_credito=15,
                activo=True,
            )
            cli_ruta = Cliente.objects.create(
                codigo=f"RUT-CAT{idx}",
                nombre=f"Cliente Ruta Cat.{idx}",
                rtn=f"0801199000020{idx}",
                punto=self.punto_ruta,
                vendedor=self.vendedor1 if idx % 2 == 1 else self.vendedor2,
                telefono=f"9900-020{idx}",
                zona="norte",
                ruta="Olanchito Centro" if idx % 2 == 1 else "Olanchito Norte",
                credito_habilitado=es_cred,
                limite_credito=Decimal("50000.00") if es_cred else None,
                dias_credito=15,
                activo=True,
            )
            # Asignar precio especial por categoría usando PrecioCliente
            for prod in self.productos:
                factor = Decimal("1.00") - (desc_pct / Decimal("100.00"))
                precio_cat = (prod.precio_base * factor).quantize(Decimal("0.01"))
                PrecioCliente.objects.create(producto=prod, cliente=cli_pdv, precio=precio_cat)
                PrecioCliente.objects.create(producto=prod, cliente=cli_ruta, precio=precio_cat)
            self.clientes_pdv.append(cli_pdv)
            self.clientes_ruta.append(cli_ruta)

        # Clientes JWT
        self.cli_gerencia = self._login_web("gerencia")
        self.cli_inventario = self._login_web("inventario")
        self.cli_facturacion = self._login_web("facturacion")
        self.cli_contador = self._login_web("contador")
        self.cli_vendedor1 = self._login_mobile("vendedor")
        self.cli_vendedor2 = self._login_mobile("vendedor2")

        # Abrir rangos fiscales SAR/CAI para PDV y Ruta
        self._req(
            self.cli_gerencia,
            "post",
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto_pdv.id,
                "tipo": TipoFiscal.FACTURA,
                "serie": "000-001-01",
                "cai": "A1B2C3-D4E5F6-010203-040506-070809-10",
                "fecha_limite": (self.hoy + timedelta(days=90)).isoformat(),
                "desde": 1,
                "hasta": 500,
            },
            label="Setup Rango Fiscal PDV",
            expected_statuses=(201,),
        )
        self._req(
            self.cli_gerencia,
            "post",
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto_ruta.id,
                "tipo": TipoFiscal.FACTURA,
                "serie": "000-002-01",
                "cai": "B1B2C3-D4E5F6-010203-040506-070809-20",
                "fecha_limite": (self.hoy + timedelta(days=90)).isoformat(),
                "desde": 1,
                "hasta": 500,
            },
            label="Setup Rango Fiscal Ruta",
            expected_statuses=(201,),
        )
        self._req(
            self.cli_gerencia,
            "post",
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto_foranea.id,
                "tipo": TipoFiscal.FACTURA,
                "serie": "000-003-01",
                "cai": "C1B2C3-D4E5F6-010203-040506-070809-30",
                "fecha_limite": (self.hoy + timedelta(days=90)).isoformat(),
                "desde": 1,
                "hasta": 500,
            },
            label="Setup Rango Fiscal Foránea/Móvil",
            expected_statuses=(201,),
        )

    def _login_web(self, username):
        client = APIClient()
        resp = client.post("/api/auth/login/", {"username": username, "password": DEMO_PASSWORD}, format="json")
        self.assertEqual(resp.status_code, 200, f"Login web falló para {username}: {resp.content}")
        token = resp.json()["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def _login_mobile(self, username):
        client = APIClient()
        resp = client.post("/api/mobile/v1/auth/login/", {"username": username, "password": DEMO_PASSWORD}, format="json")
        self.assertEqual(resp.status_code, 200, f"Login móvil falló para {username}: {resp.content}")
        token = resp.json()["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def _record_bug(self, area, endpoint, method, status_code, detail, tb=None):
        self.bugs.append(
            {
                "area": area,
                "endpoint": f"{method.upper()} {endpoint}",
                "status_code": status_code,
                "detail": detail,
                "traceback": tb or "",
            }
        )

    def _req(self, client, method, path, data=None, label="", expected_statuses=None, area="General"):
        self.total_requests += 1
        fn = getattr(client, method.lower())
        try:
            if data is not None and method.lower() in ("post", "put", "patch", "delete"):
                resp = fn(path, data, format="json")
            else:
                resp = fn(path, data or {})
        except Exception as exc:
            self.http_500_count += 1
            tb = traceback.format_exc()
            self._record_bug(area, path, method, 500, f"[{label}] Excepción no controlada: {exc}", tb)
            return None

        if resp.status_code >= 500:
            self.http_500_count += 1
            body = resp.content.decode("utf-8", errors="replace")[:800]
            self._record_bug(area, path, method, resp.status_code, f"[{label}] HTTP {resp.status_code}: {body}")
            return resp

        if expected_statuses and resp.status_code not in expected_statuses:
            try:
                body = resp.json()
            except Exception:
                body = resp.content.decode("utf-8", errors="replace")[:500]
            self._record_bug(
                area,
                path,
                method,
                resp.status_code,
                f"[{label}] Esperado HTTP {expected_statuses}, recibido HTTP {resp.status_code}: {body}",
            )
        return resp

    def test_full_day_operational_stress(self):
        # =====================================================================
        # 1. PROVEEDORES Y COMPRAS (CRUD + ESTRÉS)
        # =====================================================================
        self._req(
            self.cli_inventario,
            "post",
            "/api/bodega/jornada/abrir/",
            {},
            label="Abrir jornada Bodega",
            expected_statuses=(200, 201),
            area="1. Bodega",
        )
        prov1_resp = self._req(
            self.cli_gerencia,
            "post",
            "/api/proveedores/",
            {
                "nombre": "Avícola Norte S.A.",
                "rtn": "08019001112233",
                "contacto": "Luis Mejía",
                "telefono": "2233-4455",
                "condicion_pago": "credito",
                "dias_credito": 30,
            },
            label="Crear proveedor crédito 1",
            expected_statuses=(201,),
            area="1. Proveedores",
        )
        prov2_resp = self._req(
            self.cli_gerencia,
            "post",
            "/api/proveedores/",
            {
                "nombre": "Embutidos del Valle S.A.",
                "rtn": "08019002223344",
                "contacto": "Ana Castro",
                "telefono": "2244-5566",
                "condicion_pago": "credito",
                "dias_credito": 15,
            },
            label="Crear proveedor crédito 2",
            expected_statuses=(201,),
            area="1. Proveedores",
        )
        prov3_resp = self._req(
            self.cli_gerencia,
            "post",
            "/api/proveedores/",
            {
                "nombre": "Granja El Sol Contado",
                "rtn": "08019003334455",
                "contacto": "Pedro Ruiz",
                "telefono": "2255-6677",
                "condicion_pago": "contado",
                "dias_credito": 0,
            },
            label="Crear proveedor contado 3",
            expected_statuses=(201,),
            area="1. Proveedores",
        )

        prov1_id = prov1_resp.json()["proveedor"]["id"]
        prov2_id = prov2_resp.json()["proveedor"]["id"]
        prov3_id = prov3_resp.json()["proveedor"]["id"]

        # Editar condición de pago de prov2
        self._req(
            self.cli_gerencia,
            "patch",
            f"/api/proveedores/{prov2_id}/",
            {"condicion_pago": "credito", "dias_credito": 45},
            label="Editar condición de pago proveedor",
            expected_statuses=(200,),
            area="1. Proveedores",
        )

        # Eliminar 1 proveedor sin movimientos (prov3)
        del_sin_mov = self._req(
            self.cli_gerencia,
            "delete",
            f"/api/proveedores/{prov3_id}/",
            label="Eliminar proveedor sin movimientos",
            expected_statuses=(200, 204),
            area="1. Proveedores",
        )
        # Crear otro proveedor contado si prov3 fue eliminado o usar prov1/prov2
        prov_contado_id = prov3_id
        if del_sin_mov is not None and del_sin_mov.status_code in (200, 204):
            p4 = self._req(
                self.cli_gerencia,
                "post",
                "/api/proveedores/",
                {
                    "nombre": "Distribuidora Contado Express",
                    "rtn": "08019004445566",
                    "condicion_pago": "contado",
                    "dias_credito": 0,
                },
                label="Crear proveedor contado reemplazo",
                expected_statuses=(201,),
                area="1. Proveedores",
            )
            prov_contado_id = p4.json()["proveedor"]["id"]

        # Registrar 10 compras variadas (contado y crédito) con múltiples líneas y lotes
        compras_creadas = []
        total_comprado_por_prod = {p.id: Decimal("0.000") for p in self.productos}
        vence_str = (self.hoy + timedelta(days=20)).isoformat()

        for i in range(1, 11):
            es_contado = i % 2 == 0
            prov_id = prov_contado_id if es_contado else (prov1_id if i % 4 == 1 else prov2_id)
            lineas_compra = [
                {
                    "producto_id": self.prod_pollo.id,
                    "cantidad": "120.000",
                    "costo_unitario": "32.0000",
                    "lote": f"LOTE-PE-{i:02d}",
                    "fecha_vencimiento": vence_str,
                },
                {
                    "producto_id": self.prod_pechuga.id,
                    "cantidad": "80.000",
                    "costo_unitario": "50.0000",
                    "lote": f"LOTE-PCH-{i:02d}",
                    "fecha_vencimiento": vence_str,
                },
                {
                    "producto_id": self.prod_chorizo.id,
                    "cantidad": "50.000",
                    "costo_unitario": "75.0000",
                    "lote": f"LOTE-CHR-{i:02d}",
                    "fecha_vencimiento": vence_str,
                },
                {
                    "producto_id": self.prod_alitas.id,
                    "cantidad": "40.000",
                    "costo_unitario": "65.0000",
                    "lote": "",
                },
            ]
            c_resp = self._req(
                self.cli_gerencia,
                "post",
                "/api/compras/",
                {
                    "proveedor_id": prov_id,
                    "numero_factura": f"FAC-PROV-{i:04d}",
                    "fecha": self.hoy_str,
                    "condicion_pago": "contado" if es_contado else "credito",
                    "forma_pago": "transferencia" if es_contado else "",
                    "ubicacion_destino_id": self.bp.id,
                    "cestas_facturadas": 10,
                    "lineas": lineas_compra,
                },
                label=f"Registrar compra #{i}",
                expected_statuses=(201,),
                area="1. Compras",
            )
            if c_resp is not None and c_resp.status_code == 201:
                c_data = c_resp.json()["compra"]
                compras_creadas.append(c_data)

        # Intentar eliminar 1 proveedor CON compras (debe bloquear con 400 en español, nunca 500)
        del_con_mov = self._req(
            self.cli_gerencia,
            "delete",
            f"/api/proveedores/{prov1_id}/",
            label="Eliminar proveedor con compras (debe dar 400)",
            expected_statuses=(400,),
            area="1. Proveedores",
        )

        # Confirmar recepción física en Bodega de las 10 compras
        for c_data in compras_creadas:
            rec_resp = self._req(
                self.cli_inventario,
                "post",
                f"/api/bodega/recepciones-pendientes/{c_data['id']}/confirmar/",
                {"cestas_recibidas": 10, "nota_recepcion": "Recepción conforme E2E"},
                label=f"Recepción bodega compra {c_data['codigo']}",
                expected_statuses=(200,),
                area="1. Recepción Bodega",
            )
            if rec_resp is not None and rec_resp.status_code == 200:
                total_comprado_por_prod[self.prod_pollo.id] += Decimal("120.000")
                total_comprado_por_prod[self.prod_pechuga.id] += Decimal("80.000")
                total_comprado_por_prod[self.prod_chorizo.id] += Decimal("50.000")
                total_comprado_por_prod[self.prod_alitas.id] += Decimal("40.000")

        # Trasladar mercadería suficiente a POS Sala de Ventas para facturación PDV
        for prod, qty_traslado in [
            (self.prod_pollo, Decimal("400.000")),
            (self.prod_pechuga, Decimal("250.000")),
            (self.prod_chorizo, Decimal("150.000")),
            (self.prod_alitas, Decimal("120.000")),
        ]:
            restante = qty_traslado
            for ex in Existencia.objects.filter(ubicacion=self.bp, producto=prod, cantidad__gt=0).order_by("id"):
                if restante <= 0:
                    break
                mover = min(ex.cantidad, restante)
                self._req(
                    self.cli_inventario,
                    "post",
                    "/api/bodega/traslado-punto/",
                    {
                        "punto_id": self.punto_pdv.id,
                        "existencia_id": ex.id,
                        "cantidad": f"{mover:.3f}",
                        "nota": "Abastecimiento PDV E2E",
                    },
                    label=f"Traslado a PDV {prod.codigo}",
                    expected_statuses=(201,),
                    area="1. Traslado PDV",
                )
                restante -= mover

        # =====================================================================
        # 2. APERTURA DE CAJA, CARGAS Y SOLICITUDES
        # =====================================================================
        caja_resp = self._req(
            self.cli_facturacion,
            "post",
            "/api/caja/turnos/",
            {
                "punto_id": self.punto_pdv.id,
                "desglose_inicial": {
                    "500": 4,
                    "200": 5,
                    "100": 10,
                    "50": 10,
                    "20": 20,
                    "10": 10,
                    "5": 10,
                    "1": 50,
                },
            },
            label="Abrir caja PDV con denominaciones",
            expected_statuses=(201,),
            area="2. Caja",
        )
        turno_id = caja_resp.json()["turno"]["id"] if caja_resp and caja_resp.status_code == 201 else None

        # Abrir también caja en Ruta foránea para ventas en efectivo de ruta web
        caja_ruta_resp = self._req(
            self.cli_facturacion,
            "post",
            "/api/caja/turnos/",
            {"punto_id": self.punto_ruta.id, "monto_inicial": "0.00"},
            label="Abrir caja Ruta foránea",
            expected_statuses=(201,),
            area="2. Caja",
        )
        turno_ruta_id = caja_ruta_resp.json()["turno"]["id"] if caja_ruta_resp and caja_ruta_resp.status_code == 201 else None

        # Vendedor 1 solicita carga desde móvil
        sol1_resp = self._req(
            self.cli_vendedor1,
            "post",
            "/api/mobile/v1/requests/",
            {
                "vehiculo_id": self.vehiculo1.id,
                "ruta_solicitada": "olanchito",
                "modalidad_jornada": "ruta_comercial",
                "fecha_solicitada": self.hoy_str,
                "mobile_uuid": str(uuid.uuid4()),
                "lineas": [
                    {"producto_id": self.prod_pollo.id, "cantidad": "200.000"},
                    {"producto_id": self.prod_pechuga.id, "cantidad": "120.000"},
                    {"producto_id": self.prod_chorizo.id, "cantidad": "80.000"},
                    {"producto_id": self.prod_alitas.id, "cantidad": "60.000"},
                ],
            },
            label="Solicitud carga vendedor 1 (móvil)",
            expected_statuses=(201,),
            area="2. Solicitudes Carga",
        )
        sol1_data = sol1_resp.json() if sol1_resp is not None and sol1_resp.status_code in (200, 201) else {}
        sol1_id = (sol1_data.get("request") or sol1_data.get("solicitud") or {}).get("id")

        # Vendedor 2 solicita carga
        sol2_resp = self._req(
            self.cli_vendedor2,
            "post",
            "/api/mobile/v1/requests/",
            {
                "vehiculo_id": self.vehiculo2.id,
                "ruta_solicitada": "valle_arriba",
                "modalidad_jornada": "ruta_comercial",
                "fecha_solicitada": self.hoy_str,
                "mobile_uuid": str(uuid.uuid4()),
                "lineas": [
                    {"producto_id": self.prod_pollo.id, "cantidad": "180.000"},
                    {"producto_id": self.prod_pechuga.id, "cantidad": "100.000"},
                    {"producto_id": self.prod_chorizo.id, "cantidad": "70.000"},
                    {"producto_id": self.prod_alitas.id, "cantidad": "50.000"},
                ],
            },
            label="Solicitud carga vendedor 2 (móvil)",
            expected_statuses=(201,),
            area="2. Solicitudes Carga",
        )
        sol2_data = sol2_resp.json() if sol2_resp is not None and sol2_resp.status_code in (200, 201) else {}
        sol2_id = (sol2_data.get("request") or sol2_data.get("solicitud") or {}).get("id")

        # Gerencia aprueba ambas solicitudes
        for idx, sol_id in enumerate([sol1_id, sol2_id], start=1):
            if not sol_id:
                continue
            self._req(
                self.cli_gerencia,
                "post",
                f"/api/distribucion/solicitudes/{sol_id}/decidir/",
                {"decision": "aprobar", "instrucciones": f"Aprobada ruta {idx}"},
                label=f"Gerencia aprueba solicitud {idx}",
                expected_statuses=(200,),
                area="2. Aprobación Gerencia",
            )

        # Bodega despacha ambas solicitudes
        carga1_id = None
        carga2_id = None
        if sol1_id:
            desp1 = self._req(
                self.cli_inventario,
                "post",
                f"/api/distribucion/solicitudes/{sol1_id}/chequear-salida/",
                {"notas_bodega": "Despacho completo camión 1"},
                label="Bodega despacha carga 1",
                expected_statuses=(200,),
                area="2. Despacho Bodega",
            )
            if desp1 is not None and desp1.status_code == 200:
                carga1_id = desp1.json().get("carga_id")
        if sol2_id:
            desp2 = self._req(
                self.cli_inventario,
                "post",
                f"/api/distribucion/solicitudes/{sol2_id}/chequear-salida/",
                {"notas_bodega": "Despacho completo camión 2"},
                label="Bodega despacha carga 2",
                expected_statuses=(200,),
                area="2. Despacho Bodega",
            )
            if desp2 is not None and desp2.status_code == 200:
                carga2_id = desp2.json().get("carga_id")

        # Si el estado de carga requiere confirmación del vendedor en móvil
        for cli_v, c_id, idx in [(self.cli_vendedor1, carga1_id, 1), (self.cli_vendedor2, carga2_id, 2)]:
            if not c_id:
                continue
            carga_obj = Carga.objects.get(pk=c_id)
            if carga_obj.estado in (EstadoCarga.PENDIENTE_CHEQUEO_SALIDA, EstadoCarga.CONFIRMADA):
                self._req(
                    cli_v,
                    "post",
                    f"/api/mobile/v1/transfers/{c_id}/confirm/",
                    {},
                    label=f"Vendedor {idx} confirma recepción en camión",
                    expected_statuses=(200,),
                    area="2. Confirmación Móvil",
                )

        # 1 solicitud de producto agotado / especial
        esp_resp = self._req(
            self.cli_vendedor1,
            "post",
            "/api/mobile/v1/special-requests/",
            {
                "producto_descripcion": "Hígado de Pollo Empaque 5 lb (Agotado)",
                "cantidad_solicitada": "25.000",
                "nota_vendedor": "Cliente mayorista solicita para mañana",
            },
            label="Solicitud producto especial/agotado",
            expected_statuses=(201,),
            area="2. Producto Especial",
        )
        if esp_resp is not None and esp_resp.status_code == 201:
            esp_id = esp_resp.json()["solicitud"]["id"]
            self._req(
                self.cli_gerencia,
                "post",
                f"/api/distribucion/solicitudes-productos/{esp_id}/responder/",
                {
                    "estado": "PROGRAMADO",
                    "fecha_disponibilidad": (self.hoy + timedelta(days=1)).isoformat(),
                    "respuesta_gerencia": "Se programará compra para mañana.",
                },
                label="Gerencia responde solicitud especial",
                expected_statuses=(200,),
                area="2. Producto Especial",
            )

        # =====================================================================
        # 3. FACTURACIÓN MASIVA (30 FACTURAS) Y CASOS LÍMITE
        # =====================================================================
        pdv_facturas_contado = []
        pdv_facturas_credito = []
        ruta_facturas_contado = []
        ruta_facturas_credito = []

        # Helper para obtener existencias en POS
        ub_pos = Ubicacion.objects.get(punto_venta=self.punto_pdv)

        # 3A. 12 Facturas PDV (6 contado, 6 crédito) cubriendo Cat. 1..5
        for i in range(12):
            cli = self.clientes_pdv[i % 5]
            prod = self.productos[i % 4]
            ex = Existencia.objects.filter(ubicacion=ub_pos, producto=prod, cantidad__gte=5).order_by("-cantidad").first()
            qty = Decimal("5.000")
            precio_u = prod.precio_para(cli)
            tasa = prod.tasa_impuesto
            base = (qty * precio_u).quantize(Decimal("0.01"))
            imp = (base * tasa / Decimal("100")).quantize(Decimal("0.01"))
            tot = base + imp

            es_contado = i % 2 == 0
            pagos = [{"forma": "efectivo" if i % 4 == 0 else "transferencia", "monto": f"{tot:.2f}"}] if es_contado else []
            f_resp = self._req(
                self.cli_facturacion,
                "post",
                "/api/facturacion/facturas/",
                {
                    "punto_id": self.punto_pdv.id,
                    "cliente_id": cli.id,
                    "fecha": self.hoy_str,
                    "lleva_cai": True,
                    "nota": f"PDV E2E #{i + 1} ({'Contado' if es_contado else 'Crédito'})",
                    "lineas": [{"existencia_id": ex.id, "cantidad": f"{qty:.3f}"}],
                    "pagos": pagos,
                },
                label=f"Factura PDV #{i + 1}",
                expected_statuses=(201,),
                area="3. Facturación PDV",
            )
            if f_resp is not None and f_resp.status_code == 201:
                fid = f_resp.json()["factura_id"]
                if es_contado:
                    pdv_facturas_contado.append(fid)
                else:
                    pdv_facturas_credito.append(fid)

        # 3B. 18 Facturas Ruta (combinando web /api/facturacion/ruta/ y móvil /api/mobile/v1/invoices/,
        #     contado y crédito, Cat. 1..5 y precios manuales)
        c1_lineas = {cl.producto_id: cl for cl in CargaLinea.objects.filter(carga_id=carga1_id)} if carga1_id else {}
        c2_lineas = {cl.producto_id: cl for cl in CargaLinea.objects.filter(carga_id=carga2_id)} if carga2_id else {}

        seq_v1 = 1
        seq_v2 = 1
        idempotency_payload = None

        for i in range(18):
            usa_v1 = i % 2 == 0
            cli_v = self.cli_vendedor1 if usa_v1 else self.cli_vendedor2
            carga_id_use = carga1_id if usa_v1 else carga2_id
            lineas_map = c1_lineas if usa_v1 else c2_lineas
            if not carga_id_use or not lineas_map:
                continue
            # Clientes de ruta asignados a vendedor1 (indices 0,2,4) o vendedor2 (indices 1,3)
            if usa_v1:
                cli = self.clientes_ruta[[0, 2, 4][i % 3]]
            else:
                cli = self.clientes_ruta[[1, 3][i % 2]]
            prod = self.productos[i % 4]
            cl = lineas_map[prod.id]
            qty = Decimal("4.000")
            # Precio manual en algunas facturas, o precio categoría del cliente
            precio_manual = (prod.precio_para(cli) - Decimal("1.50")).quantize(Decimal("0.01")) if i % 3 == 0 else prod.precio_para(cli)
            tasa = prod.tasa_impuesto
            base = (qty * precio_manual).quantize(Decimal("0.01"))
            imp = (base * tasa / Decimal("100")).quantize(Decimal("0.01"))
            tot = base + imp

            es_contado = i % 2 == 0

            if i < 12:
                # Móvil /api/mobile/v1/invoices/ (con precio manual y client_uuid)
                uid = str(uuid.uuid4())
                if usa_v1:
                    seq = seq_v1
                    seq_v1 += 1
                else:
                    seq = seq_v2
                    seq_v2 += 1
                payload = {
                    "uuid": uid,
                    "client_uuid": uid,
                    "secuencia_local": seq,
                    "dispositivo_id": f"ANDROID-V{1 if usa_v1 else 2}",
                    "transfer_id": carga_id_use,
                    "cliente_id": cli.id,
                    "fecha": self.hoy_str,
                    "tipo_documento": "FACTURA",
                    "lleva_cai": True,
                    "forma_pago": "efectivo" if i % 2 == 0 else "transferencia",
                    "lineas": [
                        {
                            "carga_linea_id": cl.id,
                            "producto_id": prod.id,
                            "cantidad": f"{qty:.3f}",
                            "unidades": f"{qty:.3f}" if prod.unidad == "unidad" else "0",
                            "libras": f"{qty:.3f}" if prod.unidad == "libra" else "0",
                            "unidad_medida": prod.unidad_codigo,
                            "precio_unitario": f"{precio_manual:.2f}",
                            "descuento": "0.00",
                        }
                    ],
                }
                if i == 0:
                    idempotency_payload = (cli_v, payload)
                r_resp = self._req(
                    cli_v,
                    "post",
                    "/api/mobile/v1/invoices/",
                    payload,
                    label=f"Factura Móvil Ruta #{i + 1}",
                    expected_statuses=(201,),
                    area="3. Facturación Móvil",
                )
                if r_resp is not None and r_resp.status_code == 201:
                    fid = r_resp.json()["factura_id"]
                    ruta_facturas_contado.append(fid)
            else:
                # Web /api/facturacion/ruta/
                precio_web = prod.precio_para(cli)
                base_w = (qty * precio_web).quantize(Decimal("0.01"))
                imp_w = (base_w * tasa / Decimal("100")).quantize(Decimal("0.01"))
                tot_w = base_w + imp_w
                pagos_w = [{"forma": "efectivo", "monto": f"{tot_w:.2f}"}] if es_contado else []
                r_resp = self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/facturacion/ruta/",
                    {
                        "cliente_id": cli.id,
                        "fecha": self.hoy_str,
                        "lleva_cai": True,
                        "lineas": [{"carga_linea_id": cl.id, "cantidad": f"{qty:.3f}"}],
                        "pagos": pagos_w,
                    },
                    label=f"Factura Web Ruta #{i + 1}",
                    expected_statuses=(201,),
                    area="3. Facturación Ruta Web",
                )
                if r_resp is not None and r_resp.status_code == 201:
                    fid = r_resp.json()["factura_id"]
                    ruta_facturas_contado.append(fid)

        # Caso límite 1: Idempotencia móvil (reenviar mismo client_uuid)
        if idempotency_payload is not None:
            cli_idem, pay_idem = idempotency_payload
            idem_resp = self._req(
                cli_idem,
                "post",
                "/api/mobile/v1/invoices/",
                pay_idem,
                label="Idempotencia móvil (mismo client_uuid)",
                expected_statuses=(200,),
                area="3. Idempotencia Móvil",
            )
            if idem_resp is not None and idem_resp.status_code == 200:
                if idem_resp.json().get("status") != "already_synced":
                    self._record_bug(
                        "3. Idempotencia Móvil",
                        "POST /api/mobile/v1/invoices/",
                        "post",
                        idem_resp.status_code,
                        f"Esperado status='already_synced', recibido: {idem_resp.json()}",
                    )

        # Caso límite 2: Facturar más stock del disponible (debe rechazar con 400, nunca 500)
        ex_test = Existencia.objects.filter(ubicacion=ub_pos, producto=self.prod_pollo, cantidad__gt=0).first()
        self._req(
            self.cli_facturacion,
            "post",
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto_pdv.id,
                "cliente_id": self.clientes_pdv[0].id,
                "fecha": self.hoy_str,
                "lleva_cai": False,
                "lineas": [{"existencia_id": ex_test.id, "cantidad": "999999.000"}],
                "pagos": [],
            },
            label="Sobre-facturación PDV (debe dar 400)",
            expected_statuses=(400,),
            area="3. Límite Stock PDV",
        )

        # Caso límite 3: Anular 2 facturas (1 PDV y 1 Ruta) -> revertir inventario y asiento contable
        if pdv_facturas_contado:
            fid_anular_pdv = pdv_facturas_contado[-1]
            self._req(
                self.cli_gerencia,
                "post",
                f"/api/facturacion/facturas/{fid_anular_pdv}/anular/",
                {"motivo": "Error de digitación en prueba E2E", "accion": "anular"},
                label="Anular factura PDV",
                expected_statuses=(200,),
                area="3. Anulación PDV",
            )
        if ruta_facturas_contado:
            fid_anular_ruta = ruta_facturas_contado[-1]
            self._req(
                self.cli_gerencia,
                "post",
                f"/api/facturacion/ruta/{fid_anular_ruta}/anular/",
                {"motivo": "Cliente rechazó pedido en ruta E2E", "accion": "anular"},
                label="Anular factura Ruta",
                expected_statuses=(200,),
                area="3. Anulación Ruta",
            )

        # =====================================================================
        # 4. REGRESO DE RUTA, MERMAS, ABONOS, CIERRE Y AUDITORÍA CONTABLE
        # =====================================================================
        # Finalizar ruta en móvil y liquidar ambas cargas (reportando 2 unidades dañadas en total: 1 en ruta 1, 1 en ruta 2)
        mermas_totales_por_prod = {p.id: Decimal("0.000") for p in self.productos}
        for idx, (cli_v, carga_id_use) in enumerate([(self.cli_vendedor1, carga1_id), (self.cli_vendedor2, carga2_id)], start=1):
            if not carga_id_use:
                continue
            self._req(
                cli_v,
                "post",
                f"/api/mobile/v1/transfers/{carga_id_use}/finish/",
                {"finish_uuid": str(uuid.uuid4()), "observaciones": f"Fin de ruta {idx}"},
                label=f"Finalizar ruta {idx} móvil",
                expected_statuses=(200,),
                area="4. Fin de Ruta",
            )
            liq_info = self._req(
                self.cli_inventario,
                "get",
                f"/api/distribucion/cargas/{carga_id_use}/liquidar/",
                label=f"Consultar resumen liquidación {idx}",
                expected_statuses=(200,),
                area="4. Liquidación Ruta",
            )
            ef_esp = liq_info.json()["efectivo_esperado"]
            tr_esp = liq_info.json()["transferencias_esperadas"]

            from facturacion.services import en_camion

            lineas_liq = []
            danado_aplicado = False
            for cl in CargaLinea.objects.filter(carga_id=carga_id_use).order_by("id"):
                _d, _v, pend = en_camion(cl)
                regresado = pend
                if not danado_aplicado and pend >= Decimal("1.000"):
                    regresado = pend - Decimal("1.000")
                    mermas_totales_por_prod[cl.producto_id] += Decimal("1.000")
                    danado_aplicado = True
                lineas_liq.append({"linea_id": cl.id, "regresado": f"{regresado:.3f}"})

            liq_post = self._req(
                self.cli_inventario,
                "post",
                f"/api/distribucion/cargas/{carga_id_use}/liquidar/",
                {
                    "efectivo_entregado": ef_esp,
                    "transferencias_reportadas": tr_esp,
                    "observaciones": f"Liquidación ruta {idx} con 1 merma",
                    "lineas": lineas_liq,
                },
                label=f"Liquidar carga {idx}",
                expected_statuses=(201,),
                area="4. Liquidación Ruta",
            )
            if liq_post is not None and liq_post.status_code == 201:
                liq_id = liq_post.json()["liquidacion_id"]
                self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/distribucion/liquidaciones/{liq_id}/decidir/",
                    {"decision": "aprobar", "motivo": "Cierre autorizado E2E"},
                    label=f"Gerencia aprueba liquidación {idx}",
                    expected_statuses=(200,),
                    area="4. Aprobación Liquidación",
                )

        # Abonos a CxC (PDV y Ruta)
        if pdv_facturas_credito:
            self._req(
                self.cli_facturacion,
                "post",
                f"/api/facturacion/facturas/{pdv_facturas_credito[0]}/abonos/",
                {"forma": "efectivo", "monto": "50.00", "referencia": "ABONO-PDV-1"},
                label="Abono CxC PDV",
                expected_statuses=(201,),
                area="4. Abonos CxC",
            )
        if ruta_facturas_credito:
            self._req(
                self.cli_gerencia,
                "post",
                f"/api/facturacion/ruta/{ruta_facturas_credito[0]}/abonos/",
                {"forma": "transferencia", "monto": "50.00", "referencia": "ABONO-RUTA-1"},
                label="Abono CxC Ruta",
                expected_statuses=(201,),
                area="4. Abonos CxC",
            )

        # Pago a CxP (compra a crédito)
        compra_cred = Compra.objects.filter(condicion_pago="credito", estado=EstadoCompra.CONFIRMADA).first()
        if compra_cred is not None:
            self._req(
                self.cli_contador,
                "post",
                f"/api/cxp/{compra_cred.id}/abonos/",
                {
                    "fecha": self.hoy_str,
                    "forma_pago": "transferencia",
                    "banco": "BAC",
                    "monto": "100.00",
                    "referencia": "PAGO-CXP-1",
                },
                label="Abono CxP proveedor",
                expected_statuses=(201,),
                area="4. Pagos CxP",
            )

        # Cierre de Caja
        for tid, label_c in [(turno_id, "PDV"), (turno_ruta_id, "Ruta")]:
            if tid is None:
                continue
            caja_list = self._req(
                self.cli_facturacion,
                "get",
                "/api/caja/turnos/",
                label=f"Consultar saldo esperado caja {label_c}",
                expected_statuses=(200,),
                area="4. Cierre Caja",
            )
            turno_actual = next((t for t in caja_list.json()["turnos"] if t["id"] == tid), None)
            ef_esperado_caja = turno_actual["efectivo_esperado"] if turno_actual else "0.00"
            self._req(
                self.cli_facturacion,
                "post",
                f"/api/caja/turnos/{tid}/cerrar/",
                {"efectivo_contado": ef_esperado_caja, "notas_cierre": f"Cierre cuadrado {label_c} E2E"},
                label=f"Cerrar caja {label_c}",
                expected_statuses=(200,),
                area="4. Cierre Caja",
            )

        # Cierre del Día
        self._req(
            self.cli_gerencia,
            "get",
            f"/api/contabilidad/cierre-dia/?fecha={self.hoy_str}",
            label="Panel Cierre del Día",
            expected_statuses=(200,),
            area="4. Cierre del Día",
        )

        # =====================================================================
        # ASERCIONES FINALES OBLIGATORIAS
        # =====================================================================
        # a) Cero HTTP 500
        if self.http_500_count > 0:
            self._record_bug(
                "Auditoría A (HTTP 500)",
                "GLOBAL",
                "ALL",
                500,
                f"Se registraron {self.http_500_count} respuestas HTTP 500 durante la corrida.",
            )

        # b) Stock final en Bodega (total sistema) == Compras - Ventas Netas - Mermas
        for prod in self.productos:
            comprado = total_comprado_por_prod[prod.id]
            vendido_neto = (
                FacturaLinea.objects.filter(factura__estado=EstadoFactura.VIGENTE)
                .filter(
                    Q(existencia_pos__producto=prod)
                    | Q(carga_linea__producto=prod)
                    | Q(despacho_linea__linea__producto=prod)
                )
                .aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            merma = mermas_totales_por_prod[prod.id]
            esperado_total = comprado - vendido_neto - merma
            real_total = Existencia.objects.filter(producto=prod).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
            if real_total != esperado_total:
                self._record_bug(
                    "Auditoría B (Inventario)",
                    "Existencia",
                    "DB",
                    0,
                    f"Descuadre de stock en {prod.codigo} ({prod.nombre}): "
                    f"Compras={comprado}, VentasNetas={vendido_neto}, Mermas={merma} -> "
                    f"Esperado={esperado_total}, Real={real_total}",
                )

        # c) Todos los asientos contables cuadran (sum(debe) == sum(haber))
        for partida in PartidaContable.objects.prefetch_related("lineas").all():
            sum_debe = sum((l.debe for l in partida.lineas.all()), Decimal("0.00"))
            sum_haber = sum((l.haber for l in partida.lineas.all()), Decimal("0.00"))
            if sum_debe != sum_haber or partida.total_debe != partida.total_haber or sum_debe != partida.total_debe:
                self._record_bug(
                    "Auditoría C (Contabilidad)",
                    f"Partida {partida.numero}",
                    "DB",
                    0,
                    f"Asiento descuadrado {partida.numero} ({partida.origen_modulo}/{partida.origen_evento}): "
                    f"sum(debe)={sum_debe}, sum(haber)={sum_haber}, "
                    f"cabecera debe={partida.total_debe}, haber={partida.total_haber}",
                )

        # d) Correlativos SAR/CAI estrictamente secuenciales sin saltos ni duplicados
        for rango in RangoFiscal.objects.all():
            facturas_rango = list(
                Factura.objects.filter(cai=rango.cai, serie=rango.serie, numero__isnull=False)
                .order_by("numero", "id")
                .values_list("id", "numero", "codigo")
            )
            corrs = [int(f[1]) for f in facturas_rango]
            if len(corrs) != len(set(corrs)):
                self._record_bug(
                    "Auditoría D (SAR/CAI)",
                    f"Rango {rango.serie}",
                    "DB",
                    0,
                    f"Correlativos SAR duplicados en {rango.serie}: {corrs}",
                )
            if corrs:
                esperados = list(range(rango.desde, rango.desde + len(corrs)))
                if corrs != esperados:
                    self._record_bug(
                        "Auditoría D (SAR/CAI)",
                        f"Rango {rango.serie}",
                        "DB",
                        0,
                        f"Saltos en correlativos SAR en {rango.serie}: esperados={esperados}, reales={corrs}",
                    )

        # Imprimir reporte detallado en consola
        print("\n" + "=" * 80)
        print(f"REPORTE QA E2E DÍA OPERATIVO COMPLETO ({self.total_requests} requests ejecutados)")
        print(f"Total bugs/fallos detectados: {len(self.bugs)} | HTTP 500: {self.http_500_count}")
        print("=" * 80)
        for idx, b in enumerate(self.bugs, start=1):
            print(f"\n[{idx}] Área: {b['area']} | Endpoint: {b['endpoint']} | Status: {b['status_code']}")
            print(f"    Detalle: {b['detail']}")
            if b["traceback"]:
                print(f"    Traceback:\n{b['traceback']}")
        print("=" * 80 + "\n")

        self.assertEqual(
            len(self.bugs),
            0,
            f"Se detectaron {len(self.bugs)} fallos en la corrida E2E. Revisa el reporte arriba.",
        )
