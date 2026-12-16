import logging
import os
import statistics
import tempfile
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal
import os
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import OperationalError, connections
from django.db.models import Q, Sum
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuditLog, Role, RoleCode
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import (
    Compra,
    EstadoCompra,
    Existencia,
    TipoUbicacion,
    Ubicacion,
)
from clientes.models import Cliente, PuntoVenta
from distribucion.models import CargaLinea, EstadoCarga, Vehiculo
from facturacion.models import (
    EstadoFactura,
    Factura,
    FacturaLinea,
    RangoFiscal,
    TipoFiscal,
)
from facturacion.services import en_camion
from libros.models import PartidaContable
from productos.models import NivelPrecio, PrecioCliente, Producto, TipoImpuesto, UnidadMedida

User = get_user_model()


class FullMonthStressE2ETest(TestCase):
    """
    Batería de estrés QA/Rendimiento de 1 mes completo (30 días operativos consecutivos)
    usando APIClient sobre la base de datos de pruebas aislada, sin modificar la lógica
    de negocio. Registra fallos, HTTP 500, lentitud (> 1.5s), trazas y auditorías.
    """

    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        self.base_date = date(2026, 12, 1)
        self.tz = timezone.get_current_timezone()
        self.current_dt = timezone.make_aware(datetime.combine(self.base_date, dt_time(8, 0, 0)), self.tz)

        self.bugs = []
        self.findings = []
        self.http_500_count = 0
        self.total_requests = 0
        self.timings = []  # list of (elapsed_s, method, path, status_code, label, area)
        self.slow_requests = []  # requests > 1.5s

        # Patch django.utils.timezone.now so operational date advances Day 1 -> Day 30
        self._now_patcher = patch("django.utils.timezone.now", side_effect=self._mock_now)
        self._now_patcher.start()
        self.addCleanup(self._now_patcher.stop)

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
        self.ub_pos, _ = Ubicacion.objects.get_or_create(
            codigo=f"pos-{self.punto_pdv.code}",
            defaults={
                "nombre": f"POS · {self.punto_pdv.name}",
                "tipo": TipoUbicacion.PUNTO_VENTA,
                "punto_venta": self.punto_pdv,
                "activa": True,
            },
        )

        # 5 Productos variados con control de lote/vencimiento
        self.prod_pollo = Producto.objects.create(
            codigo="MSTR-PE",
            nombre="Pollo Entero Fresco Mes",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("45.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_pechuga = Producto.objects.create(
            codigo="MSTR-PCH",
            nombre="Pechuga Sin Hueso Mes",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("72.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_chorizo = Producto.objects.create(
            codigo="MSTR-CHR",
            nombre="Chorizo Parrillero Mes",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("110.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_alitas = Producto.objects.create(
            codigo="MSTR-ALI",
            nombre="Alitas Picantes Mes",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("95.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_muslo = Producto.objects.create(
            codigo="MSTR-MUS",
            nombre="Muslo de Pollo Mes",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("54.00"),
            controla_lote=True,
            activo=True,
        )
        self.productos = [
            self.prod_pollo,
            self.prod_pechuga,
            self.prod_chorizo,
            self.prod_alitas,
            self.prod_muslo,
        ]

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

        # 10 Clientes: 5 PDV (3 con crédito, 2 sin crédito) y 5 Ruta (3 con crédito, 2 sin crédito), Cat. 1..5
        self.clientes_pdv = []
        self.clientes_ruta = []
        for idx in range(1, 6):
            desc_pct = self.niveles[idx - 1].descuento_porcentaje
            es_cred_pdv = idx <= 3
            es_cred_ruta = idx <= 3
            cli_pdv = Cliente.objects.create(
                codigo=f"MPDV-C{idx}",
                nombre=f"Cliente PDV Mes Cat.{idx} ({'Cred' if es_cred_pdv else 'Cont'})",
                rtn=f"0801199100010{idx}",
                punto=self.punto_pdv,
                telefono=f"9910-010{idx}",
                zona="centro",
                credito_habilitado=es_cred_pdv,
                limite_credito=Decimal("250000.00") if es_cred_pdv else None,
                dias_credito=15,
                activo=True,
            )
            cli_ruta = Cliente.objects.create(
                codigo=f"MRUT-C{idx}",
                nombre=f"Cliente Ruta Mes Cat.{idx} ({'Cred' if es_cred_ruta else 'Cont'})",
                rtn=f"0801199100020{idx}",
                punto=self.punto_ruta,
                vendedor=self.vendedor1 if idx % 2 == 1 else self.vendedor2,
                telefono=f"9910-020{idx}",
                zona="norte",
                ruta="olanchito" if idx % 2 == 1 else "valle_arriba",
                credito_habilitado=es_cred_ruta,
                limite_credito=Decimal("250000.00") if es_cred_ruta else None,
                dias_credito=15,
                activo=True,
            )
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

        # Rangos fiscales SAR/CAI amplios para todo el mes (hasta=5000)
        limite_cai = (self.base_date + timedelta(days=120)).isoformat()
        for punto, serie, cai, desc_lbl in [
            (self.punto_pdv, "000-001-01", "A1B2C3-D4E5F6-010203-040506-070809-11", "PDV"),
            (self.punto_ruta, "000-002-01", "B1B2C3-D4E5F6-010203-040506-070809-22", "Ruta"),
            (self.punto_foranea, "000-003-01", "C1B2C3-D4E5F6-010203-040506-070809-33", "Foranea"),
        ]:
            self._req(
                self.cli_gerencia,
                "post",
                "/api/facturacion/rangos/",
                {
                    "punto_id": punto.id,
                    "tipo": TipoFiscal.FACTURA,
                    "serie": serie,
                    "cai": cai,
                    "fecha_limite": limite_cai,
                    "desde": 1,
                    "hasta": 5000,
                },
                label=f"Setup Rango Fiscal {desc_lbl}",
                expected_statuses=(201,),
                area="0. Setup",
            )

    def _mock_now(self):
        return self.current_dt

    def _set_day(self, day_num, hour=9, minute=0):
        d = self.base_date + timedelta(days=day_num - 1)
        self.current_dt = timezone.make_aware(datetime.combine(d, dt_time(hour, minute, 0)), self.tz)
        return d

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

    def _record_finding(self, category, detail):
        self.findings.append({"category": category, "detail": detail})

    def _req(
        self,
        client,
        method,
        path,
        data=None,
        label="",
        expected_statuses=None,
        area="General",
        headers=None,
    ):
        self.total_requests += 1
        fn = getattr(client, method.lower())
        extra = headers or {}
        t0 = time.perf_counter()
        try:
            if data is not None and method.lower() in ("post", "put", "patch", "delete"):
                resp = fn(path, data, format="json", **extra)
            else:
                resp = fn(path, data or {}, **extra)
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            self.timings.append((elapsed, method.upper(), path, 500, label, area))
            if elapsed > 1.5:
                self.slow_requests.append((elapsed, method.upper(), path, 500, label, area))
            self.http_500_count += 1
            tb = traceback.format_exc()
            self._record_bug(area, path, method, 500, f"[{label}] Excepción no controlada: {exc}", tb)
            return None

        elapsed = time.perf_counter() - t0
        self.timings.append((elapsed, method.upper(), path, resp.status_code, label, area))
        if elapsed > 1.5:
            self.slow_requests.append((elapsed, method.upper(), path, resp.status_code, label, area))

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

    def test_full_month_operational_stress(self):
        t_suite_start = time.perf_counter()

        # =====================================================================
        # 0. CREAR 4 PROVEEDORES (3 CRÉDITO, 1 CONTADO)
        # =====================================================================
        proveedores_cfg = [
            ("Avícola del Norte S.A.", "08019001112233", "credito", 30),
            ("Embutidos Valle S.A.", "08019002223344", "credito", 15),
            ("Granja El Sol Contado", "08019003334455", "contado", 0),
            ("Procesadora Central S.A.", "08019004445566", "credito", 45),
        ]
        prov_ids = []
        for idx, (nom, rtn, cond, dias) in enumerate(proveedores_cfg, start=1):
            p_resp = self._req(
                self.cli_gerencia,
                "post",
                "/api/proveedores/",
                {
                    "nombre": nom,
                    "rtn": rtn,
                    "contacto": f"Contacto {idx}",
                    "telefono": f"2230-00{idx}0",
                    "condicion_pago": cond,
                    "dias_credito": dias,
                },
                label=f"Crear proveedor {idx}",
                expected_statuses=(201,),
                area="0. Proveedores",
            )
            if p_resp is not None and p_resp.status_code == 201:
                prov_ids.append((p_resp.json()["proveedor"]["id"], cond))

        prov_cred_ids = [pid for pid, c in prov_ids if c == "credito"]
        prov_cont_ids = [pid for pid, c in prov_ids if c == "contado"]

        # Contadores acumulados de inventario y facturación del mes
        inicial_por_prod = {
            p.id: (Existencia.objects.filter(producto=p).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000"))
            for p in self.productos
        }
        total_comprado_por_prod = {p.id: Decimal("0.000") for p in self.productos}
        mermas_totales_por_prod = {p.id: Decimal("0.000") for p in self.productos}

        total_facturas_emitidas = 0
        total_facturas_anuladas = 0
        expired_ex_id_test = None
        expired_test_qty = Decimal("5.000")

        # =====================================================================
        # SIMULACIÓN DE 30 DÍAS CONSECUTIVOS (DÍA 1 AL DÍA 30)
        # =====================================================================
        for day_num in range(1, 31):
            dia = self._set_day(day_num, hour=8, minute=30)
            dia_str = dia.isoformat()
            area_dia = f"Día {day_num:02d}"

            # -----------------------------------------------------------------
            # a) Abrir Caja PDV, Caja Ruta y Jornada de Bodega
            # -----------------------------------------------------------------
            caja_pdv_resp = self._req(
                self.cli_facturacion,
                "post",
                "/api/caja/turnos/",
                {
                    "punto_id": self.punto_pdv.id,
                    "desglose_inicial": {
                        "500": 2,
                        "200": 4,
                        "100": 10,
                        "50": 10,
                        "20": 15,
                        "10": 10,
                        "5": 10,
                        "1": 20,
                    },
                },
                label=f"D{day_num} Abrir caja PDV",
                expected_statuses=(201,),
                area=f"{area_dia} Apertura",
            )
            turno_pdv_id = caja_pdv_resp.json()["turno"]["id"] if caja_pdv_resp and caja_pdv_resp.status_code == 201 else None

            caja_ruta_resp = self._req(
                self.cli_facturacion,
                "post",
                "/api/caja/turnos/",
                {"punto_id": self.punto_ruta.id, "monto_inicial": "0.00"},
                label=f"D{day_num} Abrir caja Ruta",
                expected_statuses=(201,),
                area=f"{area_dia} Apertura",
            )
            turno_ruta_id = caja_ruta_resp.json()["turno"]["id"] if caja_ruta_resp and caja_ruta_resp.status_code == 201 else None

            self._req(
                self.cli_inventario,
                "post",
                "/api/bodega/jornada/abrir/",
                {},
                label=f"D{day_num} Abrir jornada Bodega",
                expected_statuses=(201,),
                area=f"{area_dia} Apertura",
            )

            # -----------------------------------------------------------------
            # b) Compras (contado y crédito) + Recepción Bodega + Pagos CxP
            # -----------------------------------------------------------------
            # Dos compras diarias con distintos lotes y vencimientos dentro de horizonte > 30 días
            # (el lote corto que vence dentro del mes se prueba en Día 8 -> Día 10 como Edge Case FEFO)
            compras_dia = []
            for c_idx in (1, 2):
                es_contado = c_idx == 1
                prov_id = prov_cont_ids[0] if es_contado else prov_cred_ids[(day_num + c_idx) % len(prov_cred_ids)]
                vence_corto = (dia + timedelta(days=35)).isoformat()
                vence_largo = (dia + timedelta(days=45)).isoformat()
                vence_use = vence_corto if c_idx == 1 else vence_largo

                # Cantidades generosas para abastecer PDV y 2 rutas diarias sin agotar lote corto en Bodega
                lineas_c = [
                    {
                        "producto_id": self.prod_pollo.id,
                        "cantidad": "250.000",
                        "costo_unitario": "32.0000",
                        "lote": f"L-PE-D{day_num:02d}-{c_idx}",
                        "fecha_vencimiento": vence_use,
                    },
                    {
                        "producto_id": self.prod_pechuga.id,
                        "cantidad": "180.000",
                        "costo_unitario": "50.0000",
                        "lote": f"L-PCH-D{day_num:02d}-{c_idx}",
                        "fecha_vencimiento": vence_use,
                    },
                    {
                        "producto_id": self.prod_chorizo.id,
                        "cantidad": "140.000",
                        "costo_unitario": "75.0000",
                        "lote": f"L-CHR-D{day_num:02d}-{c_idx}",
                        "fecha_vencimiento": vence_use,
                    },
                    {
                        "producto_id": self.prod_alitas.id,
                        "cantidad": "130.000",
                        "costo_unitario": "65.0000",
                        "lote": f"L-ALI-D{day_num:02d}-{c_idx}",
                        "fecha_vencimiento": vence_use,
                    },
                    {
                        "producto_id": self.prod_muslo.id,
                        "cantidad": "160.000",
                        "costo_unitario": "38.0000",
                        "lote": f"L-MUS-D{day_num:02d}-{c_idx}",
                        "fecha_vencimiento": vence_use,
                    },
                ]
                comp_resp = self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/compras/",
                    {
                        "proveedor_id": prov_id,
                        "numero_factura": f"FAC-D{day_num:02d}-{c_idx:02d}",
                        "fecha": dia_str,
                        "condicion_pago": "contado" if es_contado else "credito",
                        "forma_pago": "transferencia" if es_contado else "",
                        "ubicacion_destino_id": self.bp.id,
                        "cestas_facturadas": 12,
                        "lineas": lineas_c,
                    },
                    label=f"D{day_num} Compra #{c_idx}",
                    expected_statuses=(201,),
                    area=f"{area_dia} Compras",
                )
                if comp_resp is not None and comp_resp.status_code == 201:
                    c_obj = comp_resp.json()["compra"]
                    compras_dia.append(c_obj)

            # En Día 8 compramos un lote especial de Muslo que vence el Día 9 para probar bloqueo FEFO en Día 10
            if day_num == 8:
                vence_d9 = (self.base_date + timedelta(days=8)).isoformat()  # Day 9
                exp_comp = self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/compras/",
                    {
                        "proveedor_id": prov_cont_ids[0],
                        "numero_factura": "FAC-EXP-TEST-08",
                        "fecha": dia_str,
                        "condicion_pago": "contado",
                        "forma_pago": "transferencia",
                        "ubicacion_destino_id": self.bp.id,
                        "cestas_facturadas": 1,
                        "lineas": [
                            {
                                "producto_id": self.prod_muslo.id,
                                "cantidad": f"{expired_test_qty:.3f}",
                                "costo_unitario": "38.0000",
                                "lote": "LOTE-VENCE-D9",
                                "fecha_vencimiento": vence_d9,
                            }
                        ],
                    },
                    label="D8 Compra lote vencimiento corto (test FEFO)",
                    expected_statuses=(201,),
                    area="Edge Case FEFO",
                )
                if exp_comp is not None and exp_comp.status_code == 201:
                    ec_id = exp_comp.json()["compra"]["id"]
                    rec_exp = self._req(
                        self.cli_inventario,
                        "post",
                        f"/api/bodega/recepciones-pendientes/{ec_id}/confirmar/",
                        {"cestas_recibidas": 1, "nota_recepcion": "Recepción lote prueba FEFO"},
                        label="D8 Confirmar recepción lote corto",
                        expected_statuses=(200,),
                        area="Edge Case FEFO",
                    )
                    if rec_exp is not None and rec_exp.status_code == 200:
                        total_comprado_por_prod[self.prod_muslo.id] += expired_test_qty
                        ex_exp = Existencia.objects.filter(
                            ubicacion=self.bp, producto=self.prod_muslo, lote="LOTE-VENCE-D9"
                        ).first()
                        if ex_exp:
                            expired_ex_id_test = ex_exp.id

            # Confirmar recepción física en Bodega de las compras normales
            for c_obj in compras_dia:
                rec_resp = self._req(
                    self.cli_inventario,
                    "post",
                    f"/api/bodega/recepciones-pendientes/{c_obj['id']}/confirmar/",
                    {"cestas_recibidas": 12, "nota_recepcion": f"Recepción D{day_num}"},
                    label=f"D{day_num} Confirmar recepción {c_obj['codigo']}",
                    expected_statuses=(200,),
                    area=f"{area_dia} Bodega",
                )
                if rec_resp is not None and rec_resp.status_code == 200:
                    total_comprado_por_prod[self.prod_pollo.id] += Decimal("250.000")
                    total_comprado_por_prod[self.prod_pechuga.id] += Decimal("180.000")
                    total_comprado_por_prod[self.prod_chorizo.id] += Decimal("140.000")
                    total_comprado_por_prod[self.prod_alitas.id] += Decimal("130.000")
                    total_comprado_por_prod[self.prod_muslo.id] += Decimal("160.000")

            # Edge Case (Día 10): Bloqueo al despachar lote vencido (FEFO)
            if day_num == 10 and expired_ex_id_test is not None:
                ex_chk = Existencia.objects.filter(pk=expired_ex_id_test).first()
                if ex_chk and ex_chk.cantidad > 0:
                    # 1. Intentar traslado directo a PDV con el lote vencido -> debe dar 400
                    self._req(
                        self.cli_inventario,
                        "post",
                        "/api/bodega/traslado-punto/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "existencia_id": expired_ex_id_test,
                            "cantidad": f"{ex_chk.cantidad:.3f}",
                            "nota": "Intento traslado lote vencido",
                        },
                        label="Edge Case: Traslado lote vencido a PDV (debe dar 400)",
                        expected_statuses=(400,),
                        area="Edge Case FEFO",
                    )

                    # 2. Probar también si chequear-salida FEFO falla con 400 si hay un lote vencido en Bodega
                    #    y luego dar de baja el lote vencido por ajuste autorizado para no bloquear D10..D30
                    sol_fefo_resp = self._req(
                        self.cli_vendedor1,
                        "post",
                        "/api/mobile/v1/requests/",
                        {
                            "vehiculo_id": self.vehiculo1.id,
                            "ruta_solicitada": "olanchito",
                            "modalidad_jornada": "ruta_comercial",
                            "fecha_solicitada": dia_str,
                            "mobile_uuid": str(uuid.uuid4()),
                            "lineas": [{"producto_id": self.prod_muslo.id, "cantidad": "10.000"}],
                        },
                        label="Edge Case FEFO: Solicitud carga con lote vencido presente",
                        expected_statuses=(201,),
                        area="Edge Case FEFO",
                    )
                    if sol_fefo_resp is not None and sol_fefo_resp.status_code == 201:
                        sf_id = (sol_fefo_resp.json().get("request") or sol_fefo_resp.json().get("solicitud") or {}).get("id")
                        self._req(
                            self.cli_gerencia,
                            "post",
                            f"/api/distribucion/solicitudes/{sf_id}/decidir/",
                            {"decision": "aprobar", "instrucciones": "Prueba FEFO lote vencido"},
                            label="Edge Case FEFO: Aprobar solicitud prueba",
                            expected_statuses=(200,),
                            area="Edge Case FEFO",
                        )
                        desp_fefo = self._req(
                            self.cli_inventario,
                            "post",
                            f"/api/distribucion/solicitudes/{sf_id}/chequear-salida/",
                            {"notas_bodega": "Prueba FEFO con lote vencido en bodega"},
                            label="Edge Case FEFO: Chequear salida con lote vencido en bodega",
                            expected_statuses=(400, 200),
                            area="Edge Case FEFO",
                        )
                        if desp_fefo is not None and desp_fefo.status_code == 400:
                            self._record_finding(
                                "FEFO / Lote vencido en Bodega",
                                "chequear-salida bloqueó con HTTP 400 al haber un lote vencido en bodega aunque existían lotes vigentes "
                                "(distribucion/workflow.py:400 no filtra fecha_vencimiento >= hoy en el queryset FEFO). "
                                f"Respuesta: {desp_fefo.json()}",
                            )
                            # Limpiar la solicitud rechazada por FEFO rechazándola/dejándola fuera y dar de baja el lote vencido
                            # vía flujo oficial de ajuste autorizado para continuar el mes
                        elif desp_fefo is not None and desp_fefo.status_code == 200:
                            self._record_finding(
                                "FEFO / Lote vencido en Bodega",
                                "chequear-salida omitió el lote vencido o ya había sido consumido.",
                            )
                            c_fefo_id = desp_fefo.json().get("carga_id")
                            if c_fefo_id:
                                self._req(
                                    self.cli_vendedor1,
                                    "post",
                                    f"/api/mobile/v1/transfers/{c_fefo_id}/finish/",
                                    {"finish_uuid": str(uuid.uuid4()), "observaciones": "Fin carga prueba FEFO"},
                                    label="Edge Case FEFO: Finalizar ruta prueba",
                                    expected_statuses=(200,),
                                    area="Edge Case FEFO",
                                )
                                lineas_fefo = [
                                    {"linea_id": cl.id, "regresado": f"{en_camion(cl)[2]:.3f}"}
                                    for cl in CargaLinea.objects.filter(carga_id=c_fefo_id).order_by("id")
                                ]
                                liq_fefo = self._req(
                                    self.cli_inventario,
                                    "post",
                                    f"/api/distribucion/cargas/{c_fefo_id}/liquidar/",
                                    {
                                        "efectivo_entregado": "0.00",
                                        "transferencias_reportadas": "0.00",
                                        "observaciones": "Liquidación carga prueba FEFO",
                                        "lineas": lineas_fefo,
                                    },
                                    label="Edge Case FEFO: Liquidar carga prueba",
                                    expected_statuses=(201,),
                                    area="Edge Case FEFO",
                                )
                                if liq_fefo is not None and liq_fefo.status_code == 201:
                                    self._req(
                                        self.cli_gerencia,
                                        "post",
                                        f"/api/distribucion/liquidaciones/{liq_fefo.json()['liquidacion_id']}/decidir/",
                                        {"decision": "aprobar", "motivo": "Aprobado prueba FEFO"},
                                        label="Edge Case FEFO: Aprobar liquidación prueba",
                                        expected_statuses=(200,),
                                        area="Edge Case FEFO",
                                    )

                    # Dar de baja el lote vencido mediante flujo oficial de Solicitud de Ajuste + Aprobación Gerencia
                    aj_resp = self._req(
                        self.cli_inventario,
                        "post",
                        "/api/bodega/ajustes-solicitud/",
                        {
                            "existencia_id": expired_ex_id_test,
                            "cantidad_propuesta": "0.000",
                            "motivo": "Baja por vencimiento de lote LOTE-VENCE-D9 (FEFO)",
                        },
                        label="D10 Solicitud baja lote vencido",
                        expected_statuses=(201,),
                        area="Edge Case FEFO",
                    )
                    if aj_resp is not None and aj_resp.status_code == 201:
                        aj_id = aj_resp.json()["id"]
                        dec_aj = self._req(
                            self.cli_gerencia,
                            "post",
                            f"/api/bodega/ajustes-solicitud/{aj_id}/decidir/",
                            {"decision": "aprobar", "comentario": "Baja autorizada lote vencido"},
                            label="D10 Aprobar baja lote vencido",
                            expected_statuses=(200,),
                            area="Edge Case FEFO",
                        )
                        if dec_aj is not None and dec_aj.status_code == 200:
                            mermas_totales_por_prod[self.prod_muslo.id] += ex_chk.cantidad

            # Pago parcial a CxP (compra a crédito pendiente más antigua)
            compra_cred = (
                Compra.objects.filter(condicion_pago="credito", estado=EstadoCompra.CONFIRMADA)
                .order_by("fecha", "id")
                .first()
            )
            if compra_cred is not None and compra_cred.saldo_pendiente() >= Decimal("250.00"):
                self._req(
                    self.cli_contador,
                    "post",
                    f"/api/cxp/{compra_cred.id}/abonos/",
                    {
                        "fecha": dia_str,
                        "forma_pago": "transferencia",
                        "banco": "BAC",
                        "monto": "250.00",
                        "referencia": f"PAGO-CXP-D{day_num:02d}",
                    },
                    label=f"D{day_num} Pago parcial CxP",
                    expected_statuses=(201,),
                    area=f"{area_dia} CxP",
                    headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                )

            # Edge Case (Día 12): Eliminar proveedor CON compras (debe dar 400)
            if day_num == 12 and prov_cred_ids:
                self._req(
                    self.cli_gerencia,
                    "delete",
                    f"/api/proveedores/{prov_cred_ids[0]}/",
                    label="Edge Case: Eliminar proveedor con compras (debe dar 400)",
                    expected_statuses=(400,),
                    area="Edge Case Proveedor",
                )

            # -----------------------------------------------------------------
            # c) Despachar 2 Cargas de Ruta + Traslado PDV + Facturación Mixta (18 facturas/día)
            # -----------------------------------------------------------------
            self._set_day(day_num, hour=10, minute=0)
            pos_antes_despacho = (
                Existencia.objects.filter(ubicacion=self.ub_pos).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            carga_ids = [None, None]
            for v_idx, (cli_v, veh, ruta_nom, mult) in enumerate(
                [
                    (self.cli_vendedor1, self.vehiculo1, "olanchito", Decimal("1")),
                    (self.cli_vendedor2, self.vehiculo2, "valle_arriba", Decimal("1")),
                ]
            ):
                sol_resp = self._req(
                    cli_v,
                    "post",
                    "/api/mobile/v1/requests/",
                    {
                        "vehiculo_id": veh.id,
                        "ruta_solicitada": ruta_nom,
                        "modalidad_jornada": "ruta_comercial",
                        "fecha_solicitada": dia_str,
                        "mobile_uuid": str(uuid.uuid4()),
                        "lineas": [
                            {"producto_id": self.prod_pollo.id, "cantidad": f"{Decimal('70.000') * mult:.3f}"},
                            {"producto_id": self.prod_pechuga.id, "cantidad": f"{Decimal('50.000') * mult:.3f}"},
                            {"producto_id": self.prod_chorizo.id, "cantidad": f"{Decimal('35.000') * mult:.3f}"},
                            {"producto_id": self.prod_alitas.id, "cantidad": f"{Decimal('30.000') * mult:.3f}"},
                            {"producto_id": self.prod_muslo.id, "cantidad": f"{Decimal('40.000') * mult:.3f}"},
                        ],
                    },
                    label=f"D{day_num} Solicitud carga V{v_idx + 1}",
                    expected_statuses=(201,),
                    area=f"{area_dia} Distribución",
                )
                if sol_resp is None or sol_resp.status_code != 201:
                    continue
                sol_data = sol_resp.json()
                sol_id = (sol_data.get("request") or sol_data.get("solicitud") or {}).get("id")
                if not sol_id:
                    continue
                self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/distribucion/solicitudes/{sol_id}/decidir/",
                    {"decision": "aprobar", "instrucciones": f"Aprobada D{day_num} V{v_idx + 1}"},
                    label=f"D{day_num} Aprobar solicitud V{v_idx + 1}",
                    expected_statuses=(200,),
                    area=f"{area_dia} Distribución",
                )
                desp_resp = self._req(
                    self.cli_inventario,
                    "post",
                    f"/api/distribucion/solicitudes/{sol_id}/chequear-salida/",
                    {"notas_bodega": f"Despacho D{day_num} V{v_idx + 1}"},
                    label=f"D{day_num} Chequear salida V{v_idx + 1}",
                    expected_statuses=(200,),
                    area=f"{area_dia} Distribución",
                )
                if desp_resp is not None and desp_resp.status_code == 200:
                    c_id = desp_resp.json().get("carga_id")
                    carga_ids[v_idx] = c_id
                    if c_id:
                        from distribucion.models import Carga

                        carga_obj = Carga.objects.get(pk=c_id)
                        if carga_obj.estado in (EstadoCarga.PENDIENTE_CHEQUEO_SALIDA, EstadoCarga.CONFIRMADA):
                            self._req(
                                cli_v,
                                "post",
                                f"/api/mobile/v1/transfers/{c_id}/confirm/",
                                {},
                                label=f"D{day_num} V{v_idx + 1} confirma carga",
                                expected_statuses=(200,),
                                area=f"{area_dia} Móvil",
                            )

            pos_despues_despacho = (
                Existencia.objects.filter(ubicacion=self.ub_pos).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            if pos_despues_despacho < pos_antes_despacho and not any(
                f["category"] == "Despacho toma stock de POS (workflow.py)" for f in self.findings
            ):
                self._record_finding(
                    "Despacho toma stock de POS (workflow.py)",
                    f"El día {day_num}, chequear-salida redujo el stock de POS Sala de Ventas "
                    f"de {pos_antes_despacho} a {pos_despues_despacho} porque "
                    "distribucion/workflow.py:400 consulta Existencia sin filtrar ubicacion=bodega-principal.",
                )

            # Trasladar mercadería a POS Sala de Ventas después del despacho de camiones (FEFO)
            for prod, qty_traslado in [
                (self.prod_pollo, Decimal("60.000")),
                (self.prod_pechuga, Decimal("45.000")),
                (self.prod_chorizo, Decimal("35.000")),
                (self.prod_alitas, Decimal("30.000")),
                (self.prod_muslo, Decimal("40.000")),
            ]:
                restante = qty_traslado
                qs_ex = (
                    Existencia.objects.filter(
                        ubicacion=self.bp,
                        producto=prod,
                        cantidad__gt=0,
                    )
                    .filter(Q(fecha_vencimiento__isnull=True) | Q(fecha_vencimiento__gte=dia))
                    .order_by("fecha_vencimiento", "id")
                )
                for ex in qs_ex:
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
                            "nota": f"Abastecimiento PDV D{day_num}",
                        },
                        label=f"D{day_num} Traslado PDV {prod.codigo}",
                        expected_statuses=(201,),
                        area=f"{area_dia} Bodega",
                    )
                    restante -= mover

            # Facturación del día: 7 PDV + 6 Móvil + 5 Ruta Web = 18 facturas/día (540 en el mes)
            pdv_contado_ids = []
            pdv_credito_ids = []
            ruta_contado_ids = []
            ruta_credito_ids = []

            self._set_day(day_num, hour=11, minute=30)

            # 7 Facturas PDV (4 contado, 3 crédito con clientes habilitados, Cat. 1..5)
            for i in range(7):
                es_cred = i >= 4
                cli = self.clientes_pdv[i % 3] if es_cred else self.clientes_pdv[(day_num + i) % 5]
                prod = self.productos[(day_num + i) % 5]
                ex = (
                    Existencia.objects.filter(ubicacion=self.ub_pos, producto=prod, cantidad__gte=3)
                    .filter(Q(fecha_vencimiento__isnull=True) | Q(fecha_vencimiento__gte=dia))
                    .order_by("fecha_vencimiento", "id")
                    .first()
                )
                if ex is None:
                    self._record_bug(
                        f"{area_dia} Facturación PDV",
                        "/api/facturacion/facturas/",
                        "post",
                        0,
                        f"Sin existencia disponible en POS para {prod.codigo} el día {day_num}",
                    )
                    continue
                qty = Decimal("3.000")
                precio_u = prod.precio_para(cli)
                tasa = prod.tasa_impuesto
                base = (qty * precio_u).quantize(Decimal("0.01"))
                imp = (base * tasa / Decimal("100")).quantize(Decimal("0.01"))
                tot = base + imp
                pagos = (
                    []
                    if es_cred
                    else [{"forma": "efectivo" if i % 2 == 0 else "transferencia", "monto": f"{tot:.2f}"}]
                )
                f_resp = self._req(
                    self.cli_facturacion,
                    "post",
                    "/api/facturacion/facturas/",
                    {
                        "punto_id": self.punto_pdv.id,
                        "cliente_id": cli.id,
                        "fecha": dia_str,
                        "lleva_cai": True,
                        "nota": f"PDV D{day_num} #{i + 1}",
                        "lineas": [{"existencia_id": ex.id, "cantidad": f"{qty:.3f}"}],
                        "pagos": pagos,
                    },
                    label=f"D{day_num} Factura PDV #{i + 1}",
                    expected_statuses=(201,),
                    area=f"{area_dia} Facturación PDV",
                )
                if f_resp is not None and f_resp.status_code == 201:
                    fid = f_resp.json()["factura_id"]
                    total_facturas_emitidas += 1
                    if es_cred:
                        pdv_credito_ids.append(fid)
                    else:
                        pdv_contado_ids.append(fid)

            # Mapas de líneas de carga para Ruta Móvil y Ruta Web
            c1_map = {}
            c2_map = {}
            if carga_ids[0]:
                for cl in CargaLinea.objects.filter(carga_id=carga_ids[0]).order_by("id"):
                    c1_map.setdefault(cl.producto_id, []).append(cl)
            if carga_ids[1]:
                for cl in CargaLinea.objects.filter(carga_id=carga_ids[1]).order_by("id"):
                    c2_map.setdefault(cl.producto_id, []).append(cl)

            def _pick_cl(cl_map, prod_id, needed):
                for cl in cl_map.get(prod_id, []):
                    _d, _v, pend = en_camion(cl)
                    if pend >= needed:
                        return cl
                return None

            # 6 Facturas Móvil (precios manuales + Cat. 1..5, contado efectivo/transferencia)
            seq_v = [1, 1]
            idempotency_sample = None
            for i in range(6):
                v_idx = i % 2
                cli_v = self.cli_vendedor1 if v_idx == 0 else self.cli_vendedor2
                c_id = carga_ids[v_idx]
                cl_map = c1_map if v_idx == 0 else c2_map
                if not c_id or not cl_map:
                    continue
                cli = self.clientes_ruta[[0, 2, 4][(day_num + i) % 3]] if v_idx == 0 else self.clientes_ruta[[1, 3][(day_num + i) % 2]]
                prod = self.productos[(day_num + i) % 5]
                qty = Decimal("3.000")
                cl = _pick_cl(cl_map, prod.id, qty)
                if cl is None:
                    continue
                precio_u = prod.precio_para(cli)
                uid = str(uuid.uuid4())
                seq = seq_v[v_idx]
                seq_v[v_idx] += 1
                payload_mov = {
                    "uuid": uid,
                    "client_uuid": uid,
                    "secuencia_local": seq,
                    "dispositivo_id": f"ANDROID-MSTR-V{v_idx + 1}",
                    "transfer_id": c_id,
                    "cliente_id": cli.id,
                    "fecha": dia_str,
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
                            "precio_unitario": f"{precio_u:.2f}",
                            "descuento": "0.00",
                        }
                    ],
                }
                if day_num == 18 and i == 0:
                    idempotency_sample = (cli_v, payload_mov)
                m_resp = self._req(
                    cli_v,
                    "post",
                    "/api/mobile/v1/invoices/",
                    payload_mov,
                    label=f"D{day_num} Factura Móvil #{i + 1}",
                    expected_statuses=(201,),
                    area=f"{area_dia} Facturación Móvil",
                )
                if m_resp is not None and m_resp.status_code == 201:
                    total_facturas_emitidas += 1
                    ruta_contado_ids.append(m_resp.json()["factura_id"])

            # 5 Facturas Ruta Web (2 contado, 3 crédito con clientes autorizados)
            for i in range(5):
                es_cred = i >= 2
                v_idx = i % 2
                c_id = carga_ids[v_idx]
                cl_map = c1_map if v_idx == 0 else c2_map
                if not c_id or not cl_map:
                    continue
                if es_cred:
                    # Clientes ruta con crédito: idx 0, 2 (vendedor1) y idx 1 (vendedor2)
                    cli = self.clientes_ruta[0 if (i % 2 == 0) else 2] if v_idx == 0 else self.clientes_ruta[1]
                else:
                    cli = self.clientes_ruta[[0, 2, 4][i % 3]] if v_idx == 0 else self.clientes_ruta[[1, 3][i % 2]]
                prod = self.productos[(day_num + i + 2) % 5]
                qty = Decimal("3.000")
                cl = _pick_cl(cl_map, prod.id, qty)
                if cl is None:
                    continue
                precio_u = prod.precio_para(cli)
                tasa = prod.tasa_impuesto
                base = (qty * precio_u).quantize(Decimal("0.01"))
                imp = (base * tasa / Decimal("100")).quantize(Decimal("0.01"))
                tot = base + imp
                pagos = [] if es_cred else [{"forma": "efectivo", "monto": f"{tot:.2f}"}]
                rw_resp = self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/facturacion/ruta/",
                    {
                        "cliente_id": cli.id,
                        "fecha": dia_str,
                        "lleva_cai": True,
                        "lineas": [{"carga_linea_id": cl.id, "cantidad": f"{qty:.3f}"}],
                        "pagos": pagos,
                    },
                    label=f"D{day_num} Factura Ruta Web #{i + 1}",
                    expected_statuses=(201,),
                    area=f"{area_dia} Facturación Ruta",
                )
                if rw_resp is not None and rw_resp.status_code == 201:
                    fid = rw_resp.json()["factura_id"]
                    total_facturas_emitidas += 1
                    if es_cred:
                        ruta_credito_ids.append(fid)
                    else:
                        ruta_contado_ids.append(fid)

            # Anulaciones periódicas (días pares: anular 1 factura PDV; días múltiplos de 3: anular 1 factura Ruta Web)
            if day_num % 2 == 0 and pdv_contado_ids:
                an_pdv = self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/facturacion/facturas/{pdv_contado_ids[-1]}/anular/",
                    {"motivo": f"Anulación operativa PDV Día {day_num}", "accion": "anular"},
                    label=f"D{day_num} Anular factura PDV",
                    expected_statuses=(200,),
                    area=f"{area_dia} Anulación",
                )
                if an_pdv is not None and an_pdv.status_code == 200:
                    total_facturas_anuladas += 1

            if day_num % 3 == 0 and ruta_credito_ids:
                an_rut = self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/facturacion/ruta/{ruta_credito_ids[-1]}/anular/",
                    {"motivo": f"Anulación operativa Ruta Día {day_num}", "accion": "anular"},
                    label=f"D{day_num} Anular factura Ruta",
                    expected_statuses=(200,),
                    area=f"{area_dia} Anulación",
                )
                if an_rut is not None and an_rut.status_code == 200:
                    total_facturas_anuladas += 1
                    ruta_credito_ids.pop()

            # -----------------------------------------------------------------
            # CASOS LÍMITE INTERCALADOS EN EL MES
            # -----------------------------------------------------------------
            # Día 3: Facturar con stock insuficiente (debe responder 400, nunca 500)
            if day_num == 3:
                ex_lim = Existencia.objects.filter(ubicacion=self.ub_pos, producto=self.prod_pollo, cantidad__gt=0).first()
                if ex_lim:
                    self._req(
                        self.cli_facturacion,
                        "post",
                        "/api/facturacion/facturas/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "cliente_id": self.clientes_pdv[0].id,
                            "fecha": dia_str,
                            "lleva_cai": False,
                            "lineas": [{"existencia_id": ex_lim.id, "cantidad": "999999.000"}],
                            "pagos": [],
                        },
                        label="Edge Case: Stock insuficiente PDV (debe dar 400)",
                        expected_statuses=(400,),
                        area="Edge Case Stock",
                    )
                if carga_ids[0] and c1_map.get(self.prod_pollo.id):
                    cl_lim = c1_map[self.prod_pollo.id][0]
                    self._req(
                        self.cli_vendedor1,
                        "post",
                        "/api/mobile/v1/invoices/",
                        {
                            "uuid": str(uuid.uuid4()),
                            "client_uuid": str(uuid.uuid4()),
                            "secuencia_local": 99,
                            "dispositivo_id": "ANDROID-MSTR-V1",
                            "transfer_id": carga_ids[0],
                            "cliente_id": self.clientes_ruta[0].id,
                            "fecha": dia_str,
                            "tipo_documento": "COMPROBANTE_INTERNO",
                            "lleva_cai": False,
                            "forma_pago": "efectivo",
                            "lineas": [
                                {
                                    "carga_linea_id": cl_lim.id,
                                    "producto_id": self.prod_pollo.id,
                                    "cantidad": "999999.000",
                                    "precio_unitario": "45.00",
                                }
                            ],
                        },
                        label="Edge Case: Stock insuficiente Móvil (400/409)",
                        expected_statuses=(400, 409),
                        area="Edge Case Stock",
                    )

            # Día 5: Facturar crédito a cliente NO autorizado (debe responder 400, nunca 500)
            if day_num == 5:
                cli_sin_cred_pdv = self.clientes_pdv[3]  # idx 4: credito_habilitado=False
                ex_nc = Existencia.objects.filter(ubicacion=self.ub_pos, producto=self.prod_pollo, cantidad__gte=1).first()
                if ex_nc:
                    self._req(
                        self.cli_facturacion,
                        "post",
                        "/api/facturacion/facturas/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "cliente_id": cli_sin_cred_pdv.id,
                            "fecha": dia_str,
                            "lleva_cai": False,
                            "lineas": [{"existencia_id": ex_nc.id, "cantidad": "1.000"}],
                            "pagos": [],
                        },
                        label="Edge Case: Crédito a cliente PDV no autorizado (debe dar 400)",
                        expected_statuses=(400,),
                        area="Edge Case Crédito",
                    )
                cli_sin_cred_ruta = self.clientes_ruta[4]  # idx 5 -> vendedor1, credito_habilitado=False
                cl_nc = _pick_cl(c1_map, self.prod_pollo.id, Decimal("1.000"))
                if cl_nc:
                    self._req(
                        self.cli_gerencia,
                        "post",
                        "/api/facturacion/ruta/",
                        {
                            "cliente_id": cli_sin_cred_ruta.id,
                            "fecha": dia_str,
                            "lleva_cai": False,
                            "lineas": [{"carga_linea_id": cl_nc.id, "cantidad": "1.000"}],
                            "pagos": [],
                        },
                        label="Edge Case: Crédito a cliente Ruta no autorizado (debe dar 400)",
                        expected_statuses=(400,),
                        area="Edge Case Crédito",
                    )
                    self._req(
                        self.cli_vendedor1,
                        "post",
                        "/api/mobile/v1/invoices/",
                        {
                            "uuid": str(uuid.uuid4()),
                            "secuencia_local": 88,
                            "dispositivo_id": "ANDROID-MSTR-V1",
                            "transfer_id": carga_ids[0],
                            "cliente_id": cli_sin_cred_ruta.id,
                            "fecha": dia_str,
                            "forma_pago": "credito",
                            "lineas": [
                                {
                                    "carga_linea_id": cl_nc.id,
                                    "producto_id": self.prod_pollo.id,
                                    "cantidad": "1.000",
                                    "precio_unitario": "45.00",
                                }
                            ],
                        },
                        label="Edge Case: Crédito desde Móvil (debe dar 400)",
                        expected_statuses=(400,),
                        area="Edge Case Crédito",
                    )

            # Día 18: Reenviar misma factura móvil (client_uuid duplicado -> idempotencia)
            if day_num == 18 and idempotency_sample is not None:
                cli_idem, pay_idem = idempotency_sample
                idem_resp = self._req(
                    cli_idem,
                    "post",
                    "/api/mobile/v1/invoices/",
                    pay_idem,
                    label="Edge Case: Reenviar factura móvil (client_uuid duplicado)",
                    expected_statuses=(200, 400),
                    area="Edge Case Idempotencia",
                )
                if idem_resp is not None:
                    self._record_finding(
                        "Idempotencia Móvil (client_uuid duplicado)",
                        f"POST /api/mobile/v1/invoices/ respondió HTTP {idem_resp.status_code}: {idem_resp.json()}",
                    )

            # -----------------------------------------------------------------
            # d) Abonos CxC, Egresos de Caja y Liquidaciones de Ruta
            # -----------------------------------------------------------------
            self._set_day(day_num, hour=15, minute=30)

            if pdv_credito_ids:
                self._req(
                    self.cli_facturacion,
                    "post",
                    f"/api/facturacion/facturas/{pdv_credito_ids[0]}/abonos/",
                    {"forma": "efectivo", "monto": "50.00", "referencia": f"AB-PDV-D{day_num:02d}"},
                    label=f"D{day_num} Abono CxC PDV",
                    expected_statuses=(201,),
                    area=f"{area_dia} CxC",
                    headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                )
            if ruta_credito_ids:
                self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/facturacion/ruta/{ruta_credito_ids[0]}/abonos/",
                    {"forma": "transferencia", "monto": "40.00", "referencia": f"AB-RUT-D{day_num:02d}"},
                    label=f"D{day_num} Abono CxC Ruta",
                    expected_statuses=(201,),
                    area=f"{area_dia} CxC",
                    headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                )

            if turno_pdv_id is not None:
                self._req(
                    self.cli_facturacion,
                    "post",
                    f"/api/caja/turnos/{turno_pdv_id}/egresos/",
                    {
                        "monto": "25.00",
                        "nota": f"Compra hielo / insumos D{day_num}",
                        "referencia": f"EGR-D{day_num:02d}",
                    },
                    label=f"D{day_num} Egreso caja PDV",
                    expected_statuses=(201,),
                    area=f"{area_dia} Caja",
                    headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                )

            # Finalizar y liquidar las 2 rutas (sobrantes buenos + mermas en días pares)
            self._set_day(day_num, hour=17, minute=0)
            for v_idx, (cli_v, c_id) in enumerate([(self.cli_vendedor1, carga_ids[0]), (self.cli_vendedor2, carga_ids[1])], start=1):
                if not c_id:
                    continue
                self._req(
                    cli_v,
                    "post",
                    f"/api/mobile/v1/transfers/{c_id}/finish/",
                    {"finish_uuid": str(uuid.uuid4()), "observaciones": f"Fin de ruta D{day_num} V{v_idx}"},
                    label=f"D{day_num} Finalizar ruta V{v_idx}",
                    expected_statuses=(200,),
                    area=f"{area_dia} Fin Ruta",
                )
                liq_info = self._req(
                    self.cli_inventario,
                    "get",
                    f"/api/distribucion/cargas/{c_id}/liquidar/",
                    label=f"D{day_num} Consultar liquidación V{v_idx}",
                    expected_statuses=(200,),
                    area=f"{area_dia} Liquidación",
                )
                ef_esp = liq_info.json()["efectivo_esperado"] if liq_info and liq_info.status_code == 200 else "0.00"
                tr_esp = liq_info.json()["transferencias_esperadas"] if liq_info and liq_info.status_code == 200 else "0.00"

                lineas_liq = []
                merma_aplicada = False
                for cl in CargaLinea.objects.filter(carga_id=c_id).order_by("id"):
                    _d, _v, pend = en_camion(cl)
                    regresado = pend
                    if (day_num % 2 == 0) and not merma_aplicada and pend >= Decimal("1.000"):
                        regresado = pend - Decimal("1.000")
                        mermas_totales_por_prod[cl.producto_id] += Decimal("1.000")
                        merma_aplicada = True
                    lineas_liq.append({"linea_id": cl.id, "regresado": f"{regresado:.3f}"})

                liq_post = self._req(
                    self.cli_inventario,
                    "post",
                    f"/api/distribucion/cargas/{c_id}/liquidar/",
                    {
                        "efectivo_entregado": ef_esp,
                        "transferencias_reportadas": tr_esp,
                        "observaciones": f"Liquidación D{day_num} V{v_idx}",
                        "lineas": lineas_liq,
                    },
                    label=f"D{day_num} Liquidar carga V{v_idx}",
                    expected_statuses=(201,),
                    area=f"{area_dia} Liquidación",
                )
                if liq_post is not None and liq_post.status_code == 201:
                    liq_id = liq_post.json()["liquidacion_id"]
                    self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/distribucion/liquidaciones/{liq_id}/decidir/",
                        {"decision": "aprobar", "motivo": f"Aprobado D{day_num}"},
                        label=f"D{day_num} Aprobar liquidación V{v_idx}",
                        expected_statuses=(200,),
                        area=f"{area_dia} Liquidación",
                    )

            # -----------------------------------------------------------------
            # e) Edge Case Día 15: Cerrar día con caja abierta sin forzar -> 400
            #    Luego Cierre de Cajas, Cierre Jornada Bodega y Cierre del Día
            # -----------------------------------------------------------------
            self._set_day(day_num, hour=18, minute=30)

            if day_num == 15:
                self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/contabilidad/cierre-dia/",
                    {"fecha": dia_str},
                    label="Edge Case: Cerrar día con caja abierta sin forzar (debe dar 400)",
                    expected_statuses=(400,),
                    area="Edge Case Cierre Día",
                )

            # Consultar estado cajas y cerrar PDV + Ruta
            caja_list = self._req(
                self.cli_facturacion,
                "get",
                "/api/caja/turnos/",
                label=f"D{day_num} Consultar turnos caja",
                expected_statuses=(200,),
                area=f"{area_dia} Cierre Caja",
            )
            turnos_data = caja_list.json().get("turnos", []) if caja_list and caja_list.status_code == 200 else []
            for tid, label_c in [(turno_pdv_id, "PDV"), (turno_ruta_id, "Ruta")]:
                if tid is None:
                    continue
                t_row = next((t for t in turnos_data if t["id"] == tid), None)
                ef_esp_c = t_row["efectivo_esperado"] if t_row else "0.00"
                self._req(
                    self.cli_facturacion,
                    "post",
                    f"/api/caja/turnos/{tid}/cerrar/",
                    {"efectivo_contado": ef_esp_c, "notas_cierre": f"Cierre {label_c} D{day_num}"},
                    label=f"D{day_num} Cerrar caja {label_c}",
                    expected_statuses=(200,),
                    area=f"{area_dia} Cierre Caja",
                )

            self._req(
                self.cli_inventario,
                "post",
                "/api/bodega/jornada/cerrar/",
                {},
                label=f"D{day_num} Cerrar jornada Bodega",
                expected_statuses=(200,),
                area=f"{area_dia} Cierre Bodega",
            )

            self._req(
                self.cli_gerencia,
                "get",
                f"/api/contabilidad/cierre-dia/?fecha={dia_str}",
                label=f"D{day_num} Panel Cierre Día",
                expected_statuses=(200,),
                area=f"{area_dia} Cierre Día",
            )
            self._req(
                self.cli_gerencia,
                "post",
                "/api/contabilidad/cierre-dia/",
                {"fecha": dia_str},
                label=f"D{day_num} Ejecutar Cierre Día",
                expected_statuses=(200,),
                area=f"{area_dia} Cierre Día",
            )

            # Consultas periódicas de rendimiento (Días 10, 20, 30)
            if day_num in (10, 20, 30):
                d1_str = self.base_date.isoformat()
                for ep_path, ep_lbl, ep_cli in [
                    ("/api/bodega/existencias/", "Existencias Bodega", self.cli_inventario),
                    (f"/api/contabilidad/balanza/?desde={d1_str}&hasta={dia_str}", "Balanza Comprobación", self.cli_contador),
                    (f"/api/contabilidad/balance-general/?fecha_corte={dia_str}", "Balance General", self.cli_contador),
                    (f"/api/contabilidad/estado-resultados/?desde={d1_str}&hasta={dia_str}", "Estado Resultados", self.cli_contador),
                    (f"/api/contabilidad/libro-ventas-sar/?desde={d1_str}&hasta={dia_str}", "Libro Ventas SAR", self.cli_contador),
                    (f"/api/contabilidad/libro-compras-sar/?desde={d1_str}&hasta={dia_str}", "Libro Compras SAR", self.cli_contador),
                    (f"/api/contabilidad/kardex/?desde={d1_str}&hasta={dia_str}", "Kardex Valorizado", self.cli_contador),
                    ("/api/auditoria/en-vivo/", "Auditoría En Vivo", self.cli_gerencia),
                    ("/api/gerencia/operacion-vivo/", "Operación En Vivo", self.cli_gerencia),
                ]:
                    self._req(
                        ep_cli,
                        "get",
                        ep_path,
                        label=f"D{day_num} {ep_lbl}",
                        expected_statuses=(200,),
                        area=f"{area_dia} Reportes/Vivo",
                    )

        # =====================================================================
        # 3. AUDITORÍA FINAL DEL MES COMPLETO (DÍA 30)
        # =====================================================================
        d_inicio_str = self.base_date.isoformat()
        d_fin_str = (self.base_date + timedelta(days=29)).isoformat()

        # Auditoría A: Cero HTTP 500
        audit_a_ok = self.http_500_count == 0
        if not audit_a_ok:
            self._record_bug(
                "Auditoría A (HTTP 500)",
                "GLOBAL",
                "ALL",
                500,
                f"Se registraron {self.http_500_count} respuestas HTTP 500 durante el mes.",
            )

        # Auditoría B: Inventario exacto por producto
        # Inicial + Compras - Ventas Netas - Mermas == Stock Final en Bodega/Sistema
        audit_b_rows = []
        audit_b_ok = True
        for prod in self.productos:
            inicial = inicial_por_prod[prod.id]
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
            esperado_total = inicial + comprado - vendido_neto - merma
            real_total = Existencia.objects.filter(producto=prod).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
            ok_p = real_total == esperado_total
            if not ok_p:
                audit_b_ok = False
                self._record_bug(
                    "Auditoría B (Inventario)",
                    "Existencia",
                    "DB",
                    0,
                    f"Descuadre en {prod.codigo} ({prod.nombre}): "
                    f"Inicial={inicial}, Compras={comprado}, VentasNetas={vendido_neto}, Mermas={merma} -> "
                    f"Esperado={esperado_total}, Real={real_total}",
                )
            audit_b_rows.append((prod.codigo, inicial, comprado, vendido_neto, merma, esperado_total, real_total, ok_p))

        # Auditoría C: Contabilidad cuadrada (Partidas + Balanza + Balance General + Consistencia Ventas/Móvil)
        audit_c_partidas_ok = True
        partidas_qs = PartidaContable.objects.prefetch_related("lineas").all()
        partidas_count = partidas_qs.count()
        for partida in partidas_qs:
            sum_debe = sum((l.debe for l in partida.lineas.all()), Decimal("0.00"))
            sum_haber = sum((l.haber for l in partida.lineas.all()), Decimal("0.00"))
            if sum_debe != sum_haber or partida.total_debe != partida.total_haber or sum_debe != partida.total_debe:
                audit_c_partidas_ok = False
                self._record_bug(
                    "Auditoría C (Contabilidad)",
                    f"Partida {partida.numero}",
                    "DB",
                    0,
                    f"Asiento descuadrado {partida.numero} ({partida.origen_modulo}/{partida.origen_evento}): "
                    f"sum(debe)={sum_debe}, sum(haber)={sum_haber}, "
                    f"cabecera debe={partida.total_debe}, haber={partida.total_haber}",
                )

        bal_resp = self._req(
            self.cli_contador,
            "get",
            f"/api/contabilidad/balanza/?desde={d_inicio_str}&hasta={d_fin_str}",
            label="Auditoría C Balanza final",
            expected_statuses=(200,),
            area="Auditoría C",
        )
        bg_resp = self._req(
            self.cli_contador,
            "get",
            f"/api/contabilidad/balance-general/?fecha_corte={d_fin_str}",
            label="Auditoría C Balance General final",
            expected_statuses=(200,),
            area="Auditoría C",
        )
        bal_ok = False
        bg_ok = False
        if bal_resp is not None and bal_resp.status_code == 200:
            tot_bal = bal_resp.json().get("totales", {})
            bal_ok = bool(tot_bal.get("cuadra_movimientos") and tot_bal.get("cuadra_saldos"))
            if not bal_ok:
                self._record_bug("Auditoría C (Balanza)", "/api/contabilidad/balanza/", "get", 200, f"Balanza no cuadra: {tot_bal}")
        if bg_resp is not None and bg_resp.status_code == 200:
            bg_json = bg_resp.json()
            bg_ok = bool(bg_json.get("cuadra"))
            if not bg_ok:
                self._record_bug(
                    "Auditoría C (Balance General)",
                    "/api/contabilidad/balance-general/",
                    "get",
                    200,
                    f"Balance General no cuadra: Activos={bg_json.get('total_activos')} vs P+P={bg_json.get('total_pasivo_patrimonio')}",
                )

        # Verificar también si facturas móviles generaron partidas contables (hallazgo QA si falta contabilización móvil)
        movil_vigentes = Factura.objects.filter(origen="android", estado=EstadoFactura.VIGENTE).count()
        movil_con_partida = PartidaContable.objects.filter(origen_modulo="facturacion", concepto__icontains="móvil").count()
        if movil_vigentes > 0 and movil_con_partida == 0:
            self._record_finding(
                "Brecha Contable Móvil (mobile_api/views_invoices.py)",
                f"Se emitieron {movil_vigentes} facturas móviles vigentes (ANDROID) durante el mes, "
                "pero procesar_factura_movil() en backend/mobile_api/views_invoices.py no invoca contabilizar_factura() "
                "ni registra ingreso en TurnoCaja, por lo que esas ventas aparecen en Facturas/Libro Ventas SAR "
                "pero no generan PartidaContable automática.",
            )

        # Auditoría D: Correlativos SAR/CAI 100% secuenciales sin saltos ni duplicados
        audit_d_ok = True
        sar_summary = []
        for rango in RangoFiscal.objects.all().order_by("serie"):
            facturas_rango = list(
                Factura.objects.filter(cai=rango.cai, serie=rango.serie, numero__isnull=False)
                .order_by("numero", "id")
                .values_list("id", "numero", "codigo")
            )
            corrs = [int(f[1]) for f in facturas_rango]
            dups = len(corrs) != len(set(corrs))
            esperados = list(range(rango.desde, rango.desde + len(corrs))) if corrs else []
            gaps = corrs != esperados
            if dups or gaps:
                audit_d_ok = False
                self._record_bug(
                    "Auditoría D (SAR/CAI)",
                    f"Rango {rango.serie}",
                    "DB",
                    0,
                    f"Inconsistencia SAR en {rango.serie}: count={len(corrs)}, dups={dups}, gaps={gaps}, "
                    f"min={min(corrs) if corrs else None}, max={max(corrs) if corrs else None}",
                )
            sar_summary.append((rango.serie, len(corrs), corrs[0] if corrs else None, corrs[-1] if corrs else None, not dups and not gaps))

        # Auditoría E: AuditLog registró eventos del mes sin errores
        audit_log_count = AuditLog.objects.count()
        audit_modulos = dict(
            AuditLog.objects.values_list("modulo").annotate(c=Sum(1)) if False else []
        )
        from django.db.models import Count

        audit_modulos = {
            row["modulo"]: row["c"]
            for row in AuditLog.objects.values("modulo").annotate(c=Count("id")).order_by("-c")
        }
        audit_e_ok = audit_log_count > 0 and "FACTURACION" in audit_modulos and "BODEGA" in audit_modulos and "CAJA" in audit_modulos
        if not audit_e_ok:
            self._record_bug(
                "Auditoría E (AuditLog)",
                "AuditLog",
                "DB",
                0,
                f"AuditLog incompleto: total={audit_log_count}, módulos={audit_modulos}",
            )

        total_elapsed = time.perf_counter() - t_suite_start

        # Estadísticas de latencia por grupo crítico y por endpoint
        critical_groups = [
            ("/facturas (PDV + Ruta + Móvil)", lambda p: "/facturacion/" in p or "/mobile/v1/invoices" in p),
            ("/cierre-dia", lambda p: "/cierre-dia" in p),
            ("/contabilidad (Balanza/BG/ER/SAR/Kardex)", lambda p: "/contabilidad/" in p and "/cierre-dia" not in p),
            ("/bodega (Compras/Recep/Traslado/Jornada)", lambda p: "/bodega/" in p or "/compras/" in p or "/cxp/" in p),
            ("/auditoria/en-vivo + /gerencia/operacion-vivo", lambda p: "/auditoria/en-vivo" in p or "/operacion-vivo" in p),
            ("/distribucion (Solicitudes/Cargas/Liquidar)", lambda p: "/distribucion/" in p or "/mobile/v1/requests" in p or "/mobile/v1/transfers" in p),
            ("/caja (Turnos/Egresos/Cierre)", lambda p: "/caja/" in p),
        ]
        group_stats = []
        for g_name, pred in critical_groups:
            vals = [el for el, _m, p, _sc, _lbl, _ar in self.timings if pred(p)]
            if vals:
                group_stats.append((g_name, len(vals), statistics.mean(vals), max(vals), sum(1 for v in vals if v > 1.5)))

        by_endpoint = {}
        for elapsed, method, path, sc, lbl, area in self.timings:
            clean_path = path.split("?")[0]
            by_endpoint.setdefault(f"{method} {clean_path}", []).append(elapsed)

        slowest_avg = sorted(
            [
                (statistics.mean(vals), max(vals), len(vals), ep)
                for ep, vals in by_endpoint.items()
            ],
            reverse=True,
        )[:15]

        # Imprimir reporte estructurado
        print("\n" + "=" * 90)
        print("REPORTE QA RENDIMIENTO & ESTRÉS — 1 MES COMPLETO (30 DÍAS OPERATIVOS)")
        print("=" * 90)
        print(f"Total requests HTTP ejecutados : {self.total_requests}")
        print(f"Tiempo total de simulación     : {total_elapsed:.2f}s")
        print(f"Facturas emitidas / anuladas   : {total_facturas_emitidas} / {total_facturas_anuladas}")
        print(f"Respuestas HTTP 500            : {self.http_500_count}")
        print(f"Requests > 1.5s                : {len(self.slow_requests)}")
        print(f"Bugs/fallos en aserciones      : {len(self.bugs)}")
        print(f"Hallazgos funcionales/arquitec.: {len(self.findings)}")

        print("\n--- RESUMEN DE TIEMPOS POR GRUPO CRÍTICO ---")
        for g_name, cnt, avg_t, max_t, over_15 in group_stats:
            print(f"  {g_name:48s} | n={cnt:4d} | avg={avg_t*1000:6.2f} ms | max={max_t*1000:6.2f} ms | >1.5s={over_15}")

        print("\n--- TOP 15 ENDPOINTS MÁS LENTOS (promedio / máx) ---")
        for avg_t, max_t, cnt, ep in slowest_avg:
            print(f"  {avg_t*1000:7.2f} ms avg | {max_t*1000:7.2f} ms max | n={cnt:4d} | {ep}")

        if self.slow_requests:
            print("\n--- REQUESTS QUE SUPERARON 1.5s ---")
            for el, m, p, sc, lbl, ar in self.slow_requests:
                print(f"  [{el:.3f}s] {m} {p} -> HTTP {sc} ({ar} / {lbl})")

        print("\n--- AUDITORÍAS FINALES DÍA 30 ---")
        print(f"  [A] Cero HTTP 500          : {'OK' if audit_a_ok else 'FALLÓ'} ({self.http_500_count} errores 500)")
        print(f"  [B] Inventario exacto      : {'OK' if audit_b_ok else 'FALLÓ'}")
        for cod, ini, comp, vta, mer, esp, real, ok_p in audit_b_rows:
            print(f"      - {cod}: Ini={ini} + Comp={comp} - Vta={vta} - Merma={mer} => Esp={esp} | Real={real} [{'OK' if ok_p else 'DIFF'}]")
        print(f"  [C] Contabilidad cuadrada  : Partidas({'OK' if audit_c_partidas_ok else 'FALLÓ'}, n={partidas_count}) | Balanza({'OK' if bal_ok else 'FALLÓ'}) | BalanceGeneral({'OK' if bg_ok else 'FALLÓ'})")
        print(f"  [D] Correlativos SAR/CAI   : {'OK' if audit_d_ok else 'FALLÓ'}")
        for ser, cnt, cmin, cmax, ok_s in sar_summary:
            print(f"      - Serie {ser}: {cnt} docs ({cmin}..{cmax}) [{'OK' if ok_s else 'FAIL'}]")
        print(f"  [E] AuditLog               : {'OK' if audit_e_ok else 'FALLÓ'} (total={audit_log_count}, módulos={audit_modulos})")

        if self.findings:
            print("\n--- HALLAZGOS TÉCNICOS / ARQUITECTÓNICOS DETECTADOS ---")
            for idx, f in enumerate(self.findings, start=1):
                print(f"  ({idx}) [{f['category']}] {f['detail']}")

        if self.bugs:
            print("\n--- LISTA DE FALLOS / EXCEPCIONES / ERRORES DETECTADOS ---")
            for idx, b in enumerate(self.bugs, start=1):
                print(f"\n  [{idx}] Área: {b['area']} | Endpoint: {b['endpoint']} | Status: {b['status_code']}")
                print(f"      Detalle: {b['detail']}")
                if b["traceback"]:
                    print(f"      Traceback:\n{b['traceback']}")
        print("=" * 90 + "\n")

        self.assertEqual(self.http_500_count, 0, f"Se detectaron {self.http_500_count} HTTP 500 durante el mes.")
        self.assertEqual(len(self.bugs), 0, f"Se detectaron {len(self.bugs)} fallos en la corrida mensual.")


class SQLiteWALConcurrencyTest(SimpleTestCase):
    """
    Prueba de concurrencia SQLite WAL real (archivo temporal SQLite con PRAGMA journal_mode=WAL):
    10 peticiones simultáneas (ThreadPoolExecutor) mezclando facturación y consultas a
    /api/gerencia/operacion-vivo/ + /api/auditoria/en-vivo/.
    """

    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._wal_db_path = os.path.join(cls._tmpdir.name, "test_wal_concurrency.sqlite3")
        connections.close_all()
        cls._orig_db_name = connections["default"].settings_dict["NAME"]
        connections["default"].settings_dict["NAME"] = cls._wal_db_path
        connections["default"].close()
        call_command("migrate", verbosity=0)

    @classmethod
    def tearDownClass(cls):
        connections.close_all()
        connections["default"].settings_dict["NAME"] = cls._orig_db_name
        connections["default"].close()
        cls._tmpdir.cleanup()
        super().tearDownClass()

    def setUp(self):
        seed()
        self.hoy = timezone.localdate()
        self.hoy_str = self.hoy.isoformat()
        self.gerencia = User.objects.get(username="gerencia")
        self.facturacion_user = User.objects.get(username="facturacion")
        self.inventario_user = User.objects.get(username="inventario")
        self.punto_pdv = PuntoVenta.objects.get(code="sala_de_ventas")

        self.ub_pos, _ = Ubicacion.objects.get_or_create(
            codigo=f"pos-{self.punto_pdv.code}",
            defaults={
                "nombre": f"POS · {self.punto_pdv.name}",
                "tipo": TipoUbicacion.PUNTO_VENTA,
                "punto_venta": self.punto_pdv,
                "activa": True,
            },
        )
        self.prod = Producto.objects.create(
            codigo="CONC-PE",
            nombre="Pollo Concurrencia WAL",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("45.00"),
            controla_lote=False,
            activo=True,
        )
        self.ex = Existencia.objects.create(
            ubicacion=self.ub_pos,
            producto=self.prod,
            cantidad=Decimal("500.000"),
            costo_unitario=Decimal("30.0000"),
        )
        self.cliente = Cliente.objects.create(
            codigo="CONC-CLI",
            nombre="Cliente Concurrencia WAL",
            rtn="08011999000999",
            punto=self.punto_pdv,
            credito_habilitado=True,
            limite_credito=Decimal("500000.00"),
            dias_credito=15,
            activo=True,
        )

        # Obtener tokens JWT
        c_ger = APIClient()
        r_g = c_ger.post("/api/auth/login/", {"username": "gerencia", "password": DEMO_PASSWORD}, format="json")
        self.token_ger = r_g.json()["access"]

        c_fac = APIClient()
        r_f = c_fac.post("/api/auth/login/", {"username": "facturacion", "password": DEMO_PASSWORD}, format="json")
        self.token_fac = r_f.json()["access"]

        c_ger.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_ger}")
        c_ger.post(
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto_pdv.id,
                "tipo": TipoFiscal.FACTURA,
                "serie": "000-009-01",
                "cai": "D1B2C3-D4E5F6-010203-040506-070809-99",
                "fecha_limite": (self.hoy + timedelta(days=90)).isoformat(),
                "desde": 1,
                "hasta": 500,
            },
            format="json",
        )
        c_fac.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_fac}")
        c_fac.post("/api/caja/turnos/", {"punto_id": self.punto_pdv.id, "monto_inicial": "1000.00"}, format="json")

    def test_concurrent_10_requests_sqlite_wal(self):
        # Verificar modo journal SQLite actual
        with connections["default"].cursor() as cur:
            cur.execute("PRAGMA journal_mode;")
            journal_mode = cur.fetchone()[0]

        def worker(idx):
            try:
                client = APIClient()
                t0 = time.perf_counter()
                if idx < 6:
                    # 6 facturaciones concurrentes
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_fac}")
                    resp = client.post(
                        "/api/facturacion/facturas/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "cliente_id": self.cliente.id,
                            "fecha": self.hoy_str,
                            "lleva_cai": True,
                            "nota": f"Concurrente #{idx}",
                            "lineas": [{"existencia_id": self.ex.id, "cantidad": "2.000"}],
                            "pagos": [{"forma": "efectivo", "monto": "90.00"}],
                        },
                        format="json",
                    )
                    op = "POST /api/facturacion/facturas/"
                elif idx < 8:
                    # 2 consultas concurrentes a operacion-vivo
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_ger}")
                    resp = client.get("/api/gerencia/operacion-vivo/")
                    op = "GET /api/gerencia/operacion-vivo/"
                else:
                    # 2 consultas concurrentes a auditoria/en-vivo
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_ger}")
                    resp = client.get("/api/auditoria/en-vivo/")
                    op = "GET /api/auditoria/en-vivo/"

                elapsed = time.perf_counter() - t0
                body = ""
                if resp.status_code >= 400:
                    body = resp.content.decode("utf-8", errors="replace")[:400]
                return {"idx": idx, "op": op, "status": resp.status_code, "elapsed": elapsed, "error": None, "body": body}
            except OperationalError as exc:
                return {"idx": idx, "op": "SQLite", "status": 500, "elapsed": 0.0, "error": f"OperationalError: {exc}", "body": traceback.format_exc()}
            except Exception as exc:
                return {"idx": idx, "op": "Unknown", "status": 500, "elapsed": 0.0, "error": f"{type(exc).__name__}: {exc}", "body": traceback.format_exc()}
            finally:
                connections.close_all()

        captured_lock_logs = []

        class _LockCaptureHandler(logging.Handler):
            def emit(self, record):
                msg = self.format(record)
                if "database is locked" in msg or "OperationalError" in msg:
                    captured_lock_logs.append(msg)

        exc_logger = logging.getLogger("config.exceptions")
        lock_handler = _LockCaptureHandler()
        exc_logger.addHandler(lock_handler)

        t_start = time.perf_counter()
        results = []
        try:
            with ThreadPoolExecutor(max_workers=10) as executor:
                futures = [executor.submit(worker, i) for i in range(10)]
                for fut in as_completed(futures):
                    results.append(fut.result())
        finally:
            exc_logger.removeHandler(lock_handler)
        total_t = time.perf_counter() - t_start

        locked_errors = [r for r in results if r["error"] and "locked" in r["error"].lower()]
        locked_total = max(len(locked_errors), len(captured_lock_logs))
        other_errors = [r for r in results if r["error"] or r["status"] >= 500]
        facturas_ok = [r for r in results if r["op"] == "POST /api/facturacion/facturas/" and r["status"] == 201]
        corrs = list(
            Factura.objects.filter(serie="000-009-01", numero__isnull=False)
            .order_by("numero")
            .values_list("numero", flat=True)
        )

        print("\n" + "=" * 90)
        print("REPORTE PRUEBA DE CONCURRENCIA SQLITE WAL (10 PETICIONES SIMULTÁNEAS)")
        print("=" * 90)
        print(f"PRAGMA journal_mode         : {journal_mode}")
        print(f"Tiempo total ráfaga (10 req): {total_t:.3f}s")
        print(f"Facturas 201 exitosas       : {len(facturas_ok)}/6 | Correlativos SAR: {corrs}")
        print(f"Errores database is locked  : {locked_total} (capturados en excepción DRF: {len(captured_lock_logs)})")
        print(f"Otros errores / HTTP 500    : {len(other_errors)}")
        for r in sorted(results, key=lambda x: x["idx"]):
            print(f"  [W{r['idx']}] {r['op']:36s} -> HTTP {r['status']} ({r['elapsed']*1000:6.1f} ms) {r['error'] or ''} {r['body']}")
        print("=" * 90 + "\n")

        self.assertEqual(locked_total, 0, f"Se detectaron {locked_total} bloqueos SQLite WAL (database is locked).")
        self.assertEqual(len(other_errors), 0, f"Se detectaron errores en concurrencia: {other_errors}")
