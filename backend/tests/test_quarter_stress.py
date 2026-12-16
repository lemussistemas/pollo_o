import logging
import os
import statistics
import tempfile
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import OperationalError, connections
from django.db.models import Count, Q, Sum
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
from distribucion.models import Carga, CargaLinea, EstadoCarga, TipoVehiculo, Vehiculo
from facturacion.models import (
    EstadoFactura,
    EstadoNota,
    Factura,
    FacturaLinea,
    NotaCredito,
    RangoFiscal,
    TipoFiscal,
)
from facturacion.services import en_camion
from libros.models import EstadoPartida, PartidaContable, PartidaLinea
from productos.models import NivelPrecio, PrecioCliente, Producto, TipoImpuesto, UnidadMedida

User = get_user_model()


class FullQuarterStressE2ETest(TestCase):
    """
    Batería de estrés extrema de 3 meses completos (90 días consecutivos: Oct-Dic 2026)
    con operación completa Web + Android, anulaciones/compensaciones pasadas (3d, 15d, mes anterior),
    casos límite, auditoría contable profesional (Partida Doble, Balanza, Balance General,
    Cruce SAR vs Contabilidad, Inventario, CxC/CxP, Correlativos) y medición de rendimiento.
    """

    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        # 90 días consecutivos abarcando 3 meses calendario (2026-10-01 -> 2026-12-29)
        self.base_date = date(2026, 10, 1)
        self.tz = timezone.get_current_timezone()
        self.current_dt = timezone.make_aware(datetime.combine(self.base_date, dt_time(8, 0, 0)), self.tz)

        self.bugs = []
        self.findings = []
        self.http_500_count = 0
        self.total_requests = 0
        self.timings = []  # (elapsed_s, method, path, status_code, label, module)
        self.slow_requests = []

        self._now_patcher = patch("django.utils.timezone.now", side_effect=self._mock_now)
        self._now_patcher.start()
        self.addCleanup(self._now_patcher.stop)

        self.gerencia = User.objects.get(username="gerencia")
        self.contador = User.objects.get(username="contador")
        self.inventario_user = User.objects.get(username="inventario")
        self.facturacion_user = User.objects.get(username="facturacion")
        self.vendedor1 = User.objects.get(username="vendedor")

        rol_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)
        self.vendedor2, c2 = User.objects.get_or_create(
            username="vendedor2",
            defaults={"first_name": "Vendedor", "last_name": "Dos", "role": rol_vendedor, "is_active": True},
        )
        if c2:
            self.vendedor2.set_password(DEMO_PASSWORD)
            self.vendedor2.save(update_fields=["password"])

        self.vendedor3, c3 = User.objects.get_or_create(
            username="vendedor3",
            defaults={"first_name": "Vendedor", "last_name": "Tres", "role": rol_vendedor, "is_active": True},
        )
        if c3:
            self.vendedor3.set_password(DEMO_PASSWORD)
            self.vendedor3.save(update_fields=["password"])

        self.vehiculo1 = Vehiculo.objects.get(codigo="camion-1")
        self.vehiculo1.vendedor = self.vendedor1
        self.vehiculo1.ruta_predeterminada = "olanchito"
        self.vehiculo1.save(update_fields=["vendedor", "ruta_predeterminada"])

        self.vehiculo2 = Vehiculo.objects.get(codigo="camion-2")
        self.vehiculo2.vendedor = self.vendedor2
        self.vehiculo2.ruta_predeterminada = "valle_arriba"
        self.vehiculo2.save(update_fields=["vendedor", "ruta_predeterminada"])

        self.vehiculo3, _ = Vehiculo.objects.get_or_create(
            codigo="camion-3",
            defaults={
                "nombre": "Camión 3",
                "tipo": TipoVehiculo.CAMION,
                "vendedor": self.vendedor3,
                "ruta_predeterminada": "olanchito",
                "activo": True,
            },
        )
        self.vehiculo3.vendedor = self.vendedor3
        self.vehiculo3.ruta_predeterminada = "olanchito"
        self.vehiculo3.activo = True
        self.vehiculo3.save(update_fields=["vendedor", "ruta_predeterminada", "activo"])

        self.vendedor1.vehiculo_asignado = self.vehiculo1
        self.vendedor1.save(update_fields=["vehiculo_asignado"])
        self.vendedor2.vehiculo_asignado = self.vehiculo2
        self.vendedor2.save(update_fields=["vehiculo_asignado"])
        self.vendedor3.vehiculo_asignado = self.vehiculo3
        self.vendedor3.save(update_fields=["vehiculo_asignado"])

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

        # 6 Productos (3 exentos, 3 gravados 15% ISV) con control de lote/vencimiento
        self.prod_pollo = Producto.objects.create(
            codigo="QTR-PE",
            nombre="Pollo Entero Trimestre",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("45.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_pechuga = Producto.objects.create(
            codigo="QTR-PCH",
            nombre="Pechuga Sin Hueso Trimestre",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("72.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_muslo = Producto.objects.create(
            codigo="QTR-MUS",
            nombre="Muslo de Pollo Trimestre",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("54.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_chorizo = Producto.objects.create(
            codigo="QTR-CHR",
            nombre="Chorizo Parrillero Trimestre",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("110.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_alitas = Producto.objects.create(
            codigo="QTR-ALI",
            nombre="Alitas Picantes Trimestre",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("95.00"),
            controla_lote=True,
            activo=True,
        )
        self.prod_nuggets = Producto.objects.create(
            codigo="QTR-NUG",
            nombre="Nuggets Empaque Trimestre",
            unidad=UnidadMedida.UNIDAD,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("125.00"),
            controla_lote=True,
            activo=True,
        )
        self.productos = [
            self.prod_pollo,
            self.prod_pechuga,
            self.prod_muslo,
            self.prod_chorizo,
            self.prod_alitas,
            self.prod_nuggets,
        ]

        # Niveles Cat. 1..5
        self.niveles = []
        for lvl, nom, desc in [
            (1, "Cat. 1", Decimal("0.00")),
            (2, "Cat. 2", Decimal("3.00")),
            (3, "Cat. 3", Decimal("6.00")),
            (4, "Cat. 4", Decimal("12.00")),
            (5, "Cat. 5", Decimal("18.00")),
        ]:
            np_obj, _ = NivelPrecio.objects.get_or_create(
                nivel=lvl, defaults={"nombre": nom, "descuento_porcentaje": desc}
            )
            self.niveles.append(np_obj)

        # 15 Clientes: 6 PDV (4 crédito, 2 sin crédito) y 9 Ruta (6 crédito, 3 sin crédito), Cat. 1..5
        self.clientes_pdv = []
        for idx in range(1, 7):
            es_cred = idx <= 4
            cat_idx = (idx - 1) % 5
            desc_pct = self.niveles[cat_idx].descuento_porcentaje
            cli = Cliente.objects.create(
                codigo=f"QPDV-{idx:02d}",
                nombre=f"Cliente PDV Q{idx} Cat.{cat_idx + 1}",
                rtn=f"080119920001{idx:02d}",
                punto=self.punto_pdv,
                telefono=f"9920-01{idx:02d}",
                zona="centro",
                credito_habilitado=es_cred,
                limite_credito=Decimal("500000.00") if es_cred else None,
                dias_credito=15,
                activo=True,
            )
            for prod in self.productos:
                factor = Decimal("1.00") - (desc_pct / Decimal("100.00"))
                PrecioCliente.objects.create(
                    producto=prod, cliente=cli, precio=(prod.precio_base * factor).quantize(Decimal("0.01"))
                )
            self.clientes_pdv.append(cli)

        vendedores_list = [self.vendedor1, self.vendedor2, self.vendedor3]
        self.clientes_ruta_por_vendedor = {v.id: [] for v in vendedores_list}
        for idx in range(1, 10):
            vend = vendedores_list[(idx - 1) % 3]
            es_cred = idx <= 6
            cat_idx = (idx - 1) % 5
            desc_pct = self.niveles[cat_idx].descuento_porcentaje
            cli = Cliente.objects.create(
                codigo=f"QRUT-{idx:02d}",
                nombre=f"Cliente Ruta Q{idx} Cat.{cat_idx + 1}",
                rtn=f"080119920002{idx:02d}",
                punto=self.punto_ruta,
                vendedor=vend,
                telefono=f"9920-02{idx:02d}",
                zona="norte",
                ruta="olanchito" if vend != self.vendedor2 else "valle_arriba",
                credito_habilitado=es_cred,
                limite_credito=Decimal("500000.00") if es_cred else None,
                dias_credito=15,
                activo=True,
            )
            for prod in self.productos:
                factor = Decimal("1.00") - (desc_pct / Decimal("100.00"))
                PrecioCliente.objects.create(
                    producto=prod, cliente=cli, precio=(prod.precio_base * factor).quantize(Decimal("0.01"))
                )
            self.clientes_ruta_por_vendedor[vend.id].append(cli)

        # Clientes JWT
        self.cli_gerencia = self._login_web("gerencia")
        self.cli_inventario = self._login_web("inventario")
        self.cli_facturacion = self._login_web("facturacion")
        self.cli_contador = self._login_web("contador")
        self.cli_v1 = self._login_mobile("vendedor")
        self.cli_v2 = self._login_mobile("vendedor2")
        self.cli_v3 = self._login_mobile("vendedor3")

        # Rangos fiscales SAR/CAI amplios para 90 días (hasta=20000)
        limite_cai = (self.base_date + timedelta(days=180)).isoformat()
        for punto, serie, cai, lbl in [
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
                    "hasta": 20000,
                },
                label=f"Setup Rango Fiscal {lbl}",
                expected_statuses=(201,),
                module="Setup",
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
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.json()['access']}")
        return client

    def _login_mobile(self, username):
        client = APIClient()
        resp = client.post("/api/mobile/v1/auth/login/", {"username": username, "password": DEMO_PASSWORD}, format="json")
        self.assertEqual(resp.status_code, 200, f"Login móvil falló para {username}: {resp.content}")
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.json()['access']}")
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

    def _req(
        self,
        client,
        method,
        path,
        data=None,
        label="",
        expected_statuses=None,
        module="General",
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
            self.timings.append((elapsed, method.upper(), path, 500, label, module))
            if elapsed > 1.5:
                self.slow_requests.append((elapsed, method.upper(), path, 500, label, module))
            self.http_500_count += 1
            self._record_bug(module, path, method, 500, f"[{label}] Excepción no controlada: {exc}", traceback.format_exc())
            return None

        elapsed = time.perf_counter() - t0
        self.timings.append((elapsed, method.upper(), path, resp.status_code, label, module))
        if elapsed > 1.5:
            self.slow_requests.append((elapsed, method.upper(), path, resp.status_code, label, module))

        if resp.status_code >= 500:
            self.http_500_count += 1
            body = resp.content.decode("utf-8", errors="replace")[:800]
            self._record_bug(module, path, method, resp.status_code, f"[{label}] HTTP {resp.status_code}: {body}")
            return resp

        if expected_statuses and resp.status_code not in expected_statuses:
            try:
                body = resp.json()
            except Exception:
                body = resp.content.decode("utf-8", errors="replace")[:500]
            self._record_bug(
                module,
                path,
                method,
                resp.status_code,
                f"[{label}] Esperado HTTP {expected_statuses}, recibido HTTP {resp.status_code}: {body}",
            )
        return resp

    def test_full_quarter_90_days_operational_stress(self):
        t_start = time.perf_counter()

        # =====================================================================
        # 0. CREAR 5 PROVEEDORES (3 CRÉDITO, 2 CONTADO) + TEST ELIMINAR SIN COMPRAS
        # =====================================================================
        provs_cfg = [
            ("Avícola Norte Trimestre", "08019001112201", "credito", 30),
            ("Embutidos Valle Trimestre", "08019001112202", "credito", 15),
            ("Procesadora Central Trimestre", "08019001112203", "credito", 45),
            ("Granja El Sol Contado", "08019001112204", "contado", 0),
            ("Proveedor Temporal Borrable", "08019001112205", "contado", 0),
        ]
        prov_cred_ids = []
        prov_cont_ids = []
        prov_borrable_id = None
        for idx, (nom, rtn, cond, dias) in enumerate(provs_cfg, start=1):
            r = self._req(
                self.cli_gerencia,
                "post",
                "/api/proveedores/",
                {"nombre": nom, "rtn": rtn, "condicion_pago": cond, "dias_credito": dias},
                label=f"Crear proveedor {idx}",
                expected_statuses=(201,),
                module="Bodega/Compras",
            )
            if r is not None and r.status_code == 201:
                pid = r.json()["proveedor"]["id"]
                if idx == 5:
                    prov_borrable_id = pid
                elif cond == "credito":
                    prov_cred_ids.append(pid)
                else:
                    prov_cont_ids.append(pid)

        # Eliminar proveedor SIN compras -> debe permitir 200/204
        if prov_borrable_id:
            self._req(
                self.cli_gerencia,
                "delete",
                f"/api/proveedores/{prov_borrable_id}/",
                label="Eliminar proveedor sin compras (200/204)",
                expected_statuses=(200, 204),
                module="Bodega/Compras",
            )

        inicial_por_prod = {
            p.id: (Existencia.objects.filter(producto=p).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000"))
            for p in self.productos
        }
        total_comprado_por_prod = {p.id: Decimal("0.000") for p in self.productos}
        mermas_totales_por_prod = {p.id: Decimal("0.000") for p in self.productos}

        # Historial de facturas emitidas por día para anulaciones/compensaciones pasadas (3d, 15d, mes anterior)
        pdv_cont_by_day = {}
        pdv_cred_by_day = {}
        ruta_web_by_day = {}
        movil_by_day = {}

        total_facturas = 0
        total_anuladas = 0
        total_compensadas = 0
        lote_vencido_ex_id = None
        lote_vencido_qty = Decimal("8.000")

        # =====================================================================
        # SIMULACIÓN DE 90 DÍAS CONSECUTIVOS (DÍA 1 AL DÍA 90)
        # =====================================================================
        for day_num in range(1, 91):
            dia = self._set_day(day_num, hour=8, minute=30)
            dia_str = dia.isoformat()

            # Día 20: Edge case de facturar con caja de día anterior abierta -> dejar caja día 19 abierta hasta prueba en D20
            # (Ver al final del Día 19: para D19 dejamos cerrada normalmente, y en D20 abrimos primero una caja con fecha D19 simulada o usamos D19 sin cerrar?
            # Mejor: el Día 19 cerramos solo Ruta y dejamos PDV abierta sin cerrar haciendo cierre forzado de Gerencia en D19, y el Día 20 por la mañana probamos facturar con la caja de D19 abierta -> 400 -> luego la cerramos!)
            if day_num == 20:
                # Intentar facturar PDV contado con la caja de D19 abierta de día anterior -> 400
                ex_prev = (
                    Existencia.objects.filter(ubicacion=self.ub_pos, producto=self.prod_pollo, cantidad__gte=1)
                    .filter(Q(fecha_vencimiento__isnull=True) | Q(fecha_vencimiento__gte=dia))
                    .first()
                )
                if ex_prev:
                    self._req(
                        self.cli_facturacion,
                        "post",
                        "/api/facturacion/facturas/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "cliente_id": self.clientes_pdv[0].id,
                            "fecha": dia_str,
                            "lleva_cai": False,
                            "lineas": [{"existencia_id": ex_prev.id, "cantidad": "1.000"}],
                            "pagos": [{"forma": "efectivo", "monto": "45.00"}],
                        },
                        label="D20 Edge Case: Facturar con caja de día anterior abierta (400)",
                        expected_statuses=(400,),
                        module="Facturación PDV",
                    )
                # Cerrar la caja abierta de D19 antes de abrir la de D20
                caja_d19 = self._req(self.cli_facturacion, "get", "/api/caja/turnos/", label="D20 Listar cajas", expected_statuses=(200,), module="Caja")
                if caja_d19 and caja_d19.status_code == 200:
                    for t in caja_d19.json().get("turnos", []):
                        if t["estado"] == "abierta" and t["punto_id"] == self.punto_pdv.id:
                            self._req(
                                self.cli_facturacion,
                                "post",
                                f"/api/caja/turnos/{t['id']}/cerrar/",
                                {"efectivo_contado": t["efectivo_esperado"], "notas_cierre": "Cierre diferido D19"},
                                label="D20 Cerrar caja rezagada D19",
                                expected_statuses=(200,),
                                module="Caja",
                            )

            # -----------------------------------------------------------------
            # a) Apertura de Caja (con billetes) + Jornada de Bodega
            # -----------------------------------------------------------------
            caja_pdv = self._req(
                self.cli_facturacion,
                "post",
                "/api/caja/turnos/",
                {
                    "punto_id": self.punto_pdv.id,
                    "desglose_inicial": {"500": 2, "200": 4, "100": 10, "50": 10, "20": 15, "10": 10, "5": 10, "1": 20},
                },
                label=f"D{day_num} Abrir caja PDV",
                expected_statuses=(201,),
                module="Caja",
            )
            turno_pdv_id = caja_pdv.json()["turno"]["id"] if caja_pdv and caja_pdv.status_code == 201 else None

            caja_ruta = self._req(
                self.cli_facturacion,
                "post",
                "/api/caja/turnos/",
                {"punto_id": self.punto_ruta.id, "monto_inicial": "0.00"},
                label=f"D{day_num} Abrir caja Ruta",
                expected_statuses=(201,),
                module="Caja",
            )
            turno_ruta_id = caja_ruta.json()["turno"]["id"] if caja_ruta and caja_ruta.status_code == 201 else None

            self._req(
                self.cli_inventario,
                "post",
                "/api/bodega/jornada/abrir/",
                {},
                label=f"D{day_num} Abrir jornada Bodega",
                expected_statuses=(201,),
                module="Bodega/Compras",
            )

            # Cambio de sencillo en PDV (cada 3 días)
            if day_num % 3 == 0 and turno_pdv_id is not None:
                self._req(
                    self.cli_facturacion,
                    "post",
                    f"/api/caja/turnos/{turno_pdv_id}/cambio/",
                    {"desglose_entrada": {"500": 1}, "desglose_salida": {"100": 5}, "nota": f"Cambio sencillo D{day_num}"},
                    label=f"D{day_num} Cambio sencillo",
                    expected_statuses=(200,),
                    module="Caja",
                )

            # -----------------------------------------------------------------
            # b) Compras (contado y crédito) + Recepción Bodega + Pagos CxP
            # -----------------------------------------------------------------
            compras_dia = []
            for c_idx in (1, 2):
                es_contado = c_idx == 1
                prov_id = prov_cont_ids[0] if es_contado else prov_cred_ids[(day_num + c_idx) % len(prov_cred_ids)]
                vence_use = (dia + timedelta(days=20 if c_idx == 1 else 45)).isoformat()
                lineas_c = [
                    {"producto_id": self.prod_pollo.id, "cantidad": "260.000", "costo_unitario": "32.0000", "lote": f"Q-PE-D{day_num:02d}-{c_idx}", "fecha_vencimiento": vence_use},
                    {"producto_id": self.prod_pechuga.id, "cantidad": "200.000", "costo_unitario": "50.0000", "lote": f"Q-PCH-D{day_num:02d}-{c_idx}", "fecha_vencimiento": vence_use},
                    {"producto_id": self.prod_muslo.id, "cantidad": "180.000", "costo_unitario": "38.0000", "lote": f"Q-MUS-D{day_num:02d}-{c_idx}", "fecha_vencimiento": vence_use},
                    {"producto_id": self.prod_chorizo.id, "cantidad": "140.000", "costo_unitario": "75.0000", "lote": f"Q-CHR-D{day_num:02d}-{c_idx}", "fecha_vencimiento": vence_use},
                    {"producto_id": self.prod_alitas.id, "cantidad": "130.000", "costo_unitario": "65.0000", "lote": f"Q-ALI-D{day_num:02d}-{c_idx}", "fecha_vencimiento": vence_use},
                    {"producto_id": self.prod_nuggets.id, "cantidad": "120.000", "costo_unitario": "85.0000", "lote": f"Q-NUG-D{day_num:02d}-{c_idx}", "fecha_vencimiento": vence_use},
                ]
                c_resp = self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/compras/",
                    {
                        "proveedor_id": prov_id,
                        "numero_factura": f"QFAC-D{day_num:02d}-{c_idx:02d}",
                        "fecha": dia_str,
                        "condicion_pago": "contado" if es_contado else "credito",
                        "forma_pago": "transferencia" if es_contado else "",
                        "ubicacion_destino_id": self.bp.id,
                        "cestas_facturadas": 15,
                        "lineas": lineas_c,
                    },
                    label=f"D{day_num} Compra #{c_idx}",
                    expected_statuses=(201,),
                    module="Bodega/Compras",
                )
                if c_resp and c_resp.status_code == 201:
                    compras_dia.append(c_resp.json()["compra"])

            for c_obj in compras_dia:
                rec = self._req(
                    self.cli_inventario,
                    "post",
                    f"/api/bodega/recepciones-pendientes/{c_obj['id']}/confirmar/",
                    {"cestas_recibidas": 15, "nota_recepcion": f"Recepción D{day_num}"},
                    label=f"D{day_num} Confirmar recepción",
                    expected_statuses=(200,),
                    module="Bodega/Compras",
                )
                if rec and rec.status_code == 200:
                    for p, q in [
                        (self.prod_pollo, Decimal("260.000")),
                        (self.prod_pechuga, Decimal("200.000")),
                        (self.prod_muslo, Decimal("180.000")),
                        (self.prod_chorizo, Decimal("140.000")),
                        (self.prod_alitas, Decimal("130.000")),
                        (self.prod_nuggets, Decimal("120.000")),
                    ]:
                        total_comprado_por_prod[p.id] += q

            # Lote corto para probar FEFO en Día 12 (comprado en D10, vence en D11)
            if day_num == 10:
                vence_d11 = (self.base_date + timedelta(days=10)).isoformat()
                ec = self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/compras/",
                    {
                        "proveedor_id": prov_cont_ids[0],
                        "numero_factura": "QFAC-EXP-D10",
                        "fecha": dia_str,
                        "condicion_pago": "contado",
                        "forma_pago": "transferencia",
                        "ubicacion_destino_id": self.bp.id,
                        "cestas_facturadas": 1,
                        "lineas": [
                            {
                                "producto_id": self.prod_muslo.id,
                                "cantidad": f"{lote_vencido_qty:.3f}",
                                "costo_unitario": "38.0000",
                                "lote": "QLOTE-EXP-D11",
                                "fecha_vencimiento": vence_d11,
                            }
                        ],
                    },
                    label="D10 Compra lote corto (FEFO)",
                    expected_statuses=(201,),
                    module="Bodega/Compras",
                )
                if ec and ec.status_code == 201:
                    ec_id = ec.json()["compra"]["id"]
                    rc = self._req(
                        self.cli_inventario,
                        "post",
                        f"/api/bodega/recepciones-pendientes/{ec_id}/confirmar/",
                        {"cestas_recibidas": 1, "nota_recepcion": "Lote corto FEFO"},
                        label="D10 Recepción lote corto",
                        expected_statuses=(200,),
                        module="Bodega/Compras",
                    )
                    if rc and rc.status_code == 200:
                        total_comprado_por_prod[self.prod_muslo.id] += lote_vencido_qty
                        ex_exp = Existencia.objects.filter(
                            ubicacion=self.bp, producto=self.prod_muslo, lote="QLOTE-EXP-D11"
                        ).first()
                        if ex_exp:
                            lote_vencido_ex_id = ex_exp.id

            # Día 12: probar bloqueo traslado lote vencido (400) y comprobar que chequear-salida lo omite!
            if day_num == 12 and lote_vencido_ex_id is not None:
                self._req(
                    self.cli_inventario,
                    "post",
                    "/api/bodega/traslado-punto/",
                    {
                        "punto_id": self.punto_pdv.id,
                        "existencia_id": lote_vencido_ex_id,
                        "cantidad": f"{lote_vencido_qty:.3f}",
                        "nota": "Intento traslado lote vencido",
                    },
                    label="D12 Edge Case: Traslado lote vencido (400)",
                    expected_statuses=(400,),
                    module="Bodega/Compras",
                )
                # Dar de baja oficial el lote vencido para mantener inventario cuadrado
                aj = self._req(
                    self.cli_inventario,
                    "post",
                    "/api/bodega/ajustes-solicitud/",
                    {"existencia_id": lote_vencido_ex_id, "cantidad_propuesta": "0.000", "motivo": "Baja lote vencido D11"},
                    label="D12 Solicitud baja lote vencido",
                    expected_statuses=(201,),
                    module="Bodega/Compras",
                )
                if aj and aj.status_code == 201:
                    dec = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/bodega/ajustes-solicitud/{aj.json()['id']}/decidir/",
                        {"decision": "aprobar", "comentario": "Aprobado baja lote vencido"},
                        label="D12 Aprobar baja lote vencido",
                        expected_statuses=(200,),
                        module="Bodega/Compras",
                    )
                    if dec and dec.status_code == 200:
                        mermas_totales_por_prod[self.prod_muslo.id] += lote_vencido_qty

            # Día 14: eliminar proveedor CON compras -> 400
            if day_num == 14 and prov_cred_ids:
                self._req(
                    self.cli_gerencia,
                    "delete",
                    f"/api/proveedores/{prov_cred_ids[0]}/",
                    label="D14 Edge Case: Eliminar proveedor con compras (400)",
                    expected_statuses=(400,),
                    module="Bodega/Compras",
                )

            # Pago parcial a CxP
            compra_cred = (
                Compra.objects.filter(condicion_pago="credito", estado=EstadoCompra.CONFIRMADA)
                .order_by("fecha", "id")
                .first()
            )
            if compra_cred is not None and compra_cred.saldo_pendiente() >= Decimal("500.00"):
                self._req(
                    self.cli_contador,
                    "post",
                    f"/api/cxp/{compra_cred.id}/abonos/",
                    {
                        "fecha": dia_str,
                        "forma_pago": "transferencia",
                        "banco": "BAC",
                        "monto": "500.00",
                        "referencia": f"QCXP-D{day_num:02d}",
                    },
                    label=f"D{day_num} Pago parcial CxP",
                    expected_statuses=(201,),
                    module="Bodega/Compras",
                    headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                )

            # -----------------------------------------------------------------
            # c) 3 Cargas de Ruta (chequear-salida ahora filtra Bodega + vigentes FEFO!)
            #    + Traslados a PDV + Sincronización App Android + Facturación
            # -----------------------------------------------------------------
            self._set_day(day_num, hour=10, minute=0)
            vendedores_clients = [
                (self.cli_v1, self.vendedor1, self.vehiculo1, "olanchito"),
                (self.cli_v2, self.vendedor2, self.vehiculo2, "valle_arriba"),
                (self.cli_v3, self.vendedor3, self.vehiculo3, "olanchito"),
            ]
            carga_ids = [None, None, None]
            for v_idx, (cli_v, vend_u, veh, ruta_nom) in enumerate(vendedores_clients):
                sol_r = self._req(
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
                            {"producto_id": self.prod_pollo.id, "cantidad": "45.000"},
                            {"producto_id": self.prod_pechuga.id, "cantidad": "35.000"},
                            {"producto_id": self.prod_muslo.id, "cantidad": "30.000"},
                            {"producto_id": self.prod_chorizo.id, "cantidad": "25.000"},
                            {"producto_id": self.prod_alitas.id, "cantidad": "25.000"},
                            {"producto_id": self.prod_nuggets.id, "cantidad": "20.000"},
                        ],
                    },
                    label=f"D{day_num} Solicitud carga V{v_idx + 1}",
                    expected_statuses=(201,),
                    module="Distribución",
                )
                if not sol_r or sol_r.status_code != 201:
                    continue
                sol_id = (sol_r.json().get("request") or sol_r.json().get("solicitud") or {}).get("id")
                if not sol_id:
                    continue
                self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/distribucion/solicitudes/{sol_id}/decidir/",
                    {"decision": "aprobar", "instrucciones": f"Ruta D{day_num} V{v_idx + 1}"},
                    label=f"D{day_num} Aprobar carga V{v_idx + 1}",
                    expected_statuses=(200,),
                    module="Distribución",
                )
                desp_r = self._req(
                    self.cli_inventario,
                    "post",
                    f"/api/distribucion/solicitudes/{sol_id}/chequear-salida/",
                    {"notas_bodega": f"Despacho D{day_num} V{v_idx + 1}"},
                    label=f"D{day_num} Chequear salida V{v_idx + 1}",
                    expected_statuses=(200,),
                    module="Distribución",
                )
                if desp_r and desp_r.status_code == 200:
                    c_id = desp_r.json().get("carga_id")
                    carga_ids[v_idx] = c_id
                    if c_id:
                        c_obj = Carga.objects.get(pk=c_id)
                        if c_obj.estado in (EstadoCarga.PENDIENTE_CHEQUEO_SALIDA, EstadoCarga.CONFIRMADA):
                            self._req(
                                cli_v,
                                "post",
                                f"/api/mobile/v1/transfers/{c_id}/confirm/",
                                {},
                                label=f"D{day_num} V{v_idx + 1} confirma carga",
                                expected_statuses=(200,),
                                module="Móvil",
                            )

            # Traslado a PDV (FEFO orden ascendente)
            for prod, qty_t in [
                (self.prod_pollo, Decimal("50.000")),
                (self.prod_pechuga, Decimal("40.000")),
                (self.prod_muslo, Decimal("35.000")),
                (self.prod_chorizo, Decimal("30.000")),
                (self.prod_alitas, Decimal("25.000")),
                (self.prod_nuggets, Decimal("25.000")),
            ]:
                rest = qty_t
                qs_ex = (
                    Existencia.objects.filter(ubicacion=self.bp, producto=prod, cantidad__gt=0)
                    .filter(Q(fecha_vencimiento__isnull=True) | Q(fecha_vencimiento__gte=dia))
                    .order_by("fecha_vencimiento", "id")
                )
                for ex in qs_ex:
                    if rest <= 0:
                        break
                    mover = min(ex.cantidad, rest)
                    self._req(
                        self.cli_inventario,
                        "post",
                        "/api/bodega/traslado-punto/",
                        {"punto_id": self.punto_pdv.id, "existencia_id": ex.id, "cantidad": f"{mover:.3f}", "nota": f"PDV D{day_num}"},
                        label=f"D{day_num} Traslado PDV {prod.codigo}",
                        expected_statuses=(201,),
                        module="Bodega/Compras",
                    )
                    rest -= mover

            # Solicitud de producto agotado/especial cada 15 días
            if day_num in (15, 45, 75):
                esp = self._req(
                    self.cli_v1,
                    "post",
                    "/api/mobile/v1/special-requests/",
                    {
                        "producto_descripcion": f"Menudos Especiales D{day_num}",
                        "cantidad_solicitada": "15.000",
                        "nota_vendedor": "Pedido especial clientes",
                    },
                    label=f"D{day_num} Solicitud producto especial",
                    expected_statuses=(201,),
                    module="Móvil",
                )
                if esp and esp.status_code == 201:
                    self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/distribucion/solicitudes-productos/{esp.json()['solicitud']['id']}/responder/",
                        {"estado": "PROGRAMADO", "fecha_disponibilidad": (dia + timedelta(days=2)).isoformat(), "respuesta_gerencia": "Programado"},
                        label=f"D{day_num} Gerencia responde producto especial",
                        expected_statuses=(200,),
                        module="Distribución",
                    )

            # Sincronización periódica catálogo y clientes desde App Android (cada 5 días)
            if day_num % 5 == 1:
                self._req(self.cli_v1, "get", "/api/mobile/v1/products/", label=f"D{day_num} Sync catálogo móvil", expected_statuses=(200,), module="Móvil")
                self._req(self.cli_v1, "get", "/api/mobile/v1/customers/", label=f"D{day_num} Sync clientes móvil", expected_statuses=(200,), module="Móvil")
                self._req(self.cli_v1, "get", "/api/mobile/v1/inventory/vehicle/", {"fecha": dia_str}, label=f"D{day_num} Sync inventario móvil", expected_statuses=(200,), module="Móvil")

            # -----------------------------------------------------------------
            # Facturación diaria (~14 facturas/día = ~1,260 facturas en 90 días)
            # -----------------------------------------------------------------
            self._set_day(day_num, hour=11, minute=30)
            pdv_cont_ids = []
            pdv_cred_ids = []
            ruta_web_ids = []
            movil_ids = []

            # 5 Facturas PDV (3 contado, 2 crédito)
            for i in range(5):
                es_cred = i >= 3
                cli = self.clientes_pdv[i % 4] if es_cred else self.clientes_pdv[(day_num + i) % 6]
                prod = self.productos[(day_num + i) % 6]
                ex = (
                    Existencia.objects.filter(ubicacion=self.ub_pos, producto=prod, cantidad__gte=3)
                    .filter(Q(fecha_vencimiento__isnull=True) | Q(fecha_vencimiento__gte=dia))
                    .order_by("fecha_vencimiento", "id")
                    .first()
                )
                if ex is None:
                    self._record_bug("Facturación PDV", "/api/facturacion/facturas/", "post", 0, f"D{day_num} Sin stock POS para {prod.codigo}")
                    continue
                qty = Decimal("3.000")
                pu = prod.precio_para(cli)
                base = (qty * pu).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                imp = (base * prod.tasa_impuesto / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                tot = base + imp
                pagos = [] if es_cred else [{"forma": "efectivo" if i % 2 == 0 else "transferencia", "monto": f"{tot:.2f}"}]
                fr = self._req(
                    self.cli_facturacion,
                    "post",
                    "/api/facturacion/facturas/",
                    {
                        "punto_id": self.punto_pdv.id,
                        "cliente_id": cli.id,
                        "fecha": dia_str,
                        "lleva_cai": True,
                        "nota": f"Q-PDV D{day_num} #{i+1}",
                        "lineas": [{"existencia_id": ex.id, "cantidad": f"{qty:.3f}"}],
                        "pagos": pagos,
                    },
                    label=f"D{day_num} Factura PDV #{i+1}",
                    expected_statuses=(201,),
                    module="Facturación PDV",
                )
                if fr and fr.status_code == 201:
                    fid = fr.json()["factura_id"]
                    total_facturas += 1
                    if es_cred:
                        pdv_cred_ids.append(fid)
                    else:
                        pdv_cont_ids.append(fid)

            # Mapas de CargaLinea por vendedor
            cl_maps = []
            for c_id in carga_ids:
                mp = {}
                if c_id:
                    for cl in CargaLinea.objects.filter(carga_id=c_id).order_by("id"):
                        mp.setdefault(cl.producto_id, []).append(cl)
                cl_maps.append(mp)

            def _pick_cl(mp, prod_id, needed):
                for cl in mp.get(prod_id, []):
                    _d, _v, pend = en_camion(cl)
                    if pend >= needed:
                        return cl
                return None

            # 6 Facturas Móvil Android (3 por lote /batch/ en V1 y 3 individuales en V2/V3, mezclando exentos e ISV 15%)
            batch_payloads = []
            batch_idem_sample = None
            for i in range(3):
                if not carga_ids[0]:
                    break
                prod = self.productos[(day_num + i) % 6]
                cli = self.clientes_ruta_por_vendedor[self.vendedor1.id][i % 3]
                cl = _pick_cl(cl_maps[0], prod.id, Decimal("2.000"))
                if not cl:
                    continue
                pu = (prod.precio_para(cli) - Decimal("0.50")).quantize(Decimal("0.01")) if i == 0 else prod.precio_para(cli)
                uid = str(uuid.uuid4())
                pay = {
                    "uuid": uid,
                    "client_uuid": uid,
                    "secuencia_local": i + 1,
                    "dispositivo_id": "ANDROID-Q-V1",
                    "transfer_id": carga_ids[0],
                    "cliente_id": cli.id,
                    "fecha": dia_str,
                    "tipo_documento": "FACTURA",
                    "lleva_cai": True,
                    "forma_pago": "efectivo" if i % 2 == 0 else "transferencia",
                    "lineas": [
                        {
                            "carga_linea_id": cl.id,
                            "producto_id": prod.id,
                            "cantidad": "2.000",
                            "unidades": "2.000" if prod.unidad == "unidad" else "0",
                            "libras": "2.000" if prod.unidad == "libra" else "0",
                            "unidad_medida": prod.unidad_codigo,
                            "precio_unitario": f"{pu:.2f}",
                            "descuento": "0.00",
                        }
                    ],
                }
                batch_payloads.append(pay)
                if i == 0:
                    batch_idem_sample = pay

            if batch_payloads:
                br = self._req(
                    self.cli_v1,
                    "post",
                    "/api/mobile/v1/invoices/batch/",
                    {"invoices": batch_payloads},
                    label=f"D{day_num} Batch Móvil V1 (3 docs)",
                    expected_statuses=(200,),
                    module="Móvil",
                )
                if br and br.status_code == 200:
                    for item in br.json().get("results", []):
                        if item.get("status") == "synced" and item.get("factura_id"):
                            total_facturas += 1
                            movil_ids.append(item["factura_id"])

            # Reintento duplicado offline (idempotencia) cada 10 días
            if day_num % 10 == 0 and batch_idem_sample is not None:
                idem = self._req(
                    self.cli_v1,
                    "post",
                    "/api/mobile/v1/invoices/",
                    batch_idem_sample,
                    label=f"D{day_num} Idempotencia móvil",
                    expected_statuses=(200,),
                    module="Móvil",
                )
                if idem and idem.status_code == 200 and idem.json().get("status") != "already_synced":
                    self._record_bug("Móvil", "/api/mobile/v1/invoices/", "post", 200, f"Idempotencia falló: {idem.json()}")

            # 3 Facturas Móvil individuales (V2 y V3)
            for i in range(3):
                v_idx = 1 if i < 2 else 2
                cli_v = self.cli_v2 if v_idx == 1 else self.cli_v3
                vend_u = self.vendedor2 if v_idx == 1 else self.vendedor3
                c_id = carga_ids[v_idx]
                if not c_id:
                    continue
                prod = self.productos[(day_num + i + 3) % 6]
                cli = self.clientes_ruta_por_vendedor[vend_u.id][i % 3]
                cl = _pick_cl(cl_maps[v_idx], prod.id, Decimal("2.000"))
                if not cl:
                    continue
                uid = str(uuid.uuid4())
                mr = self._req(
                    cli_v,
                    "post",
                    "/api/mobile/v1/invoices/",
                    {
                        "uuid": uid,
                        "client_uuid": uid,
                        "secuencia_local": i + 1,
                        "dispositivo_id": f"ANDROID-Q-V{v_idx+1}",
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
                                "cantidad": "2.000",
                                "unidades": "2.000" if prod.unidad == "unidad" else "0",
                                "libras": "2.000" if prod.unidad == "libra" else "0",
                                "unidad_medida": prod.unidad_codigo,
                                "precio_unitario": f"{prod.precio_para(cli):.2f}",
                                "descuento": "0.00",
                            }
                        ],
                    },
                    label=f"D{day_num} Factura Móvil V{v_idx+1}",
                    expected_statuses=(201,),
                    module="Móvil",
                )
                if mr and mr.status_code == 201:
                    total_facturas += 1
                    movil_ids.append(mr.json()["factura_id"])

            # 3 Facturas Ruta Web (1 contado, 2 crédito)
            for i in range(3):
                v_idx = i % 3
                vend_u = vendedores_clients[v_idx][1]
                c_id = carga_ids[v_idx]
                if not c_id:
                    continue
                es_cred = i >= 1
                # Primeros 2 clientes de cada vendedor tienen crédito habilitado
                cli = self.clientes_ruta_por_vendedor[vend_u.id][i % 2 if es_cred else 2]
                prod = self.productos[(day_num + i + 1) % 6]
                cl = _pick_cl(cl_maps[v_idx], prod.id, Decimal("2.000"))
                if not cl:
                    continue
                qty = Decimal("2.000")
                pu = prod.precio_para(cli)
                base = (qty * pu).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                imp = (base * prod.tasa_impuesto / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                tot = base + imp
                pagos = [] if es_cred else [{"forma": "efectivo", "monto": f"{tot:.2f}"}]
                rr = self._req(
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
                    label=f"D{day_num} Factura Ruta Web #{i+1}",
                    expected_statuses=(201,),
                    module="Facturación Ruta",
                )
                if rr and rr.status_code == 201:
                    total_facturas += 1
                    ruta_web_ids.append(rr.json()["factura_id"])

            # Guardar historial del día para anulaciones pasadas
            pdv_cont_by_day[day_num] = list(pdv_cont_ids)
            pdv_cred_by_day[day_num] = list(pdv_cred_ids)
            ruta_web_by_day[day_num] = list(ruta_web_ids)
            movil_by_day[day_num] = list(movil_ids)

            # Edge cases de facturación:
            if day_num == 5:
                # Stock negativo / insuficiente
                ex_bad = Existencia.objects.filter(ubicacion=self.ub_pos, producto=self.prod_pollo, cantidad__gt=0).first()
                if ex_bad:
                    self._req(
                        self.cli_facturacion,
                        "post",
                        "/api/facturacion/facturas/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "cliente_id": self.clientes_pdv[0].id,
                            "fecha": dia_str,
                            "lleva_cai": False,
                            "lineas": [{"existencia_id": ex_bad.id, "cantidad": "-2.000"}],
                            "pagos": [],
                        },
                        label="D5 Edge Case: Stock negativo (400)",
                        expected_statuses=(400,),
                        module="Facturación PDV",
                    )
                # Crédito no autorizado PDV y Móvil
                self._req(
                    self.cli_facturacion,
                    "post",
                    "/api/facturacion/facturas/",
                    {
                        "punto_id": self.punto_pdv.id,
                        "cliente_id": self.clientes_pdv[4].id,  # sin crédito
                        "fecha": dia_str,
                        "lleva_cai": False,
                        "lineas": [{"existencia_id": ex_bad.id, "cantidad": "1.000"}],
                        "pagos": [],
                    },
                    label="D5 Edge Case: Crédito no autorizado PDV (400)",
                    expected_statuses=(400,),
                    module="Facturación PDV",
                )
                self._req(
                    self.cli_v1,
                    "post",
                    "/api/mobile/v1/invoices/",
                    {
                        "uuid": str(uuid.uuid4()),
                        "transfer_id": carga_ids[0],
                        "cliente_id": self.clientes_ruta_por_vendedor[self.vendedor1.id][2].id,
                        "fecha": dia_str,
                        "forma_pago": "credito",
                        "lineas": [{"producto_id": self.prod_pollo.id, "cantidad": "1.000", "precio_unitario": "45.00"}],
                    },
                    label="D5 Edge Case: Crédito móvil rechazado (400)",
                    expected_statuses=(400,),
                    module="Móvil",
                )

            # Anulación del mismo día (móvil + PDV antes de retorno) cada 6 días
            if day_num % 6 == 0:
                if pdv_cont_ids:
                    fid_an = pdv_cont_ids.pop()
                    r_an = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/facturas/{fid_an}/anular/",
                        {"motivo": f"Anulación mismo día PDV D{day_num}", "accion": "anular"},
                        label=f"D{day_num} Anulación mismo día PDV",
                        expected_statuses=(200,),
                        module="Facturación PDV",
                    )
                    if r_an and r_an.status_code == 200:
                        total_anuladas += 1
                if movil_ids:
                    fid_m = movil_ids.pop()
                    r_am = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/ruta/{fid_m}/anular/",
                        {"motivo": f"Anulación mismo día Móvil D{day_num}", "accion": "anular"},
                        label=f"D{day_num} Anulación mismo día Móvil",
                        expected_statuses=(200,),
                        module="Facturación Ruta",
                    )
                    if r_am and r_am.status_code == 200:
                        total_anuladas += 1
                    movil_by_day[day_num] = list(movil_ids)
                pdv_cont_by_day[day_num] = list(pdv_cont_ids)

            # -----------------------------------------------------------------
            # ANULACIONES / COMPENSACIONES DE FACTURAS PASADAS (3d, 15d, mes anterior)
            # -----------------------------------------------------------------
            # 1) 3 días atrás (ej. D11, D25, D55, D80)
            if day_num in (11, 25, 55, 80):
                d_prev = day_num - 3
                if pdv_cred_by_day.get(d_prev):
                    fid_3d = pdv_cred_by_day[d_prev].pop()
                    r3 = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/facturas/{fid_3d}/anular/",
                        {"motivo": f"Anulación factura PDV crédito de hace 3 días (D{d_prev})", "accion": "anular"},
                        label=f"D{day_num} Anular PDV 3 días atrás (D{d_prev})",
                        expected_statuses=(200,),
                        module="Anulaciones Pasadas",
                    )
                    if r3 and r3.status_code == 200:
                        total_anuladas += 1
                if movil_by_day.get(d_prev):
                    fid_m3 = movil_by_day[d_prev].pop()
                    # Después de Retorno, Ruta/Móvil usa accion="compensar"
                    rm3 = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/ruta/{fid_m3}/anular/",
                        {"motivo": f"Compensación factura móvil de hace 3 días (D{d_prev})", "accion": "compensar"},
                        label=f"D{day_num} Compensar Móvil 3 días atrás (D{d_prev})",
                        expected_statuses=(200,),
                        module="Anulaciones Pasadas",
                    )
                    if rm3 and rm3.status_code == 200:
                        total_compensadas += 1

            # 2) 15 días atrás (ej. D22, D52, D82 — mismo mes calendario que day_num - 15)
            if day_num in (22, 52, 82):
                d_15 = day_num - 15
                if pdv_cont_by_day.get(d_15):
                    fid_15 = pdv_cont_by_day[d_15].pop()
                    r15 = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/facturas/{fid_15}/anular/",
                        {"motivo": f"Anulación PDV contado de hace 15 días (D{d_15})", "accion": "anular"},
                        label=f"D{day_num} Anular PDV 15 días atrás (D{d_15})",
                        expected_statuses=(200,),
                        module="Anulaciones Pasadas",
                    )
                    if r15 and r15.status_code == 200:
                        total_anuladas += 1
                if ruta_web_by_day.get(d_15):
                    fid_r15 = ruta_web_by_day[d_15].pop()
                    rr15 = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/ruta/{fid_r15}/anular/",
                        {"motivo": f"Compensación Ruta crédito de hace 15 días (D{d_15})", "accion": "compensar"},
                        label=f"D{day_num} Compensar Ruta 15 días atrás (D{d_15})",
                        expected_statuses=(200,),
                        module="Anulaciones Pasadas",
                    )
                    if rr15 and rr15.status_code == 200:
                        total_compensadas += 1

            # 3) Del mes anterior (ej. D36 anula/compensa factura de Octubre D10; D67 anula/compensa factura de Noviembre D40)
            if day_num in (36, 67):
                d_mes_ant = 10 if day_num == 36 else 40
                if pdv_cred_by_day.get(d_mes_ant):
                    fid_ant = pdv_cred_by_day[d_mes_ant].pop()
                    # Sin reapertura, anular() directo de mes anterior debe bloquear con 400 (PeriodoCerradoError)
                    self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/facturas/{fid_ant}/anular/",
                        {"motivo": f"Intento anular mes anterior sin reapertura (D{d_mes_ant})", "accion": "anular"},
                        label=f"D{day_num} Bloqueo anular mes anterior (400)",
                        expected_statuses=(400,),
                        module="Anulaciones Pasadas",
                    )
                    # Con accion="compensar" (fecha_aplicacion="actual") aplica Nota de Crédito en el mes vigente
                    r_comp_ant = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/facturas/{fid_ant}/anular/",
                        {"motivo": f"Compensación autorizada de factura mes anterior (D{d_mes_ant})", "accion": "compensar", "fecha_aplicacion": "actual"},
                        label=f"D{day_num} Compensar PDV mes anterior (D{d_mes_ant})",
                        expected_statuses=(200,),
                        module="Anulaciones Pasadas",
                    )
                    if r_comp_ant and r_comp_ant.status_code == 200:
                        total_compensadas += 1
                if movil_by_day.get(d_mes_ant):
                    fid_mant = movil_by_day[d_mes_ant].pop()
                    r_mant = self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/facturacion/ruta/{fid_mant}/anular/",
                        {"motivo": f"Compensación factura móvil mes anterior (D{d_mes_ant})", "accion": "compensar", "fecha_aplicacion": "actual"},
                        label=f"D{day_num} Compensar Móvil mes anterior (D{d_mes_ant})",
                        expected_statuses=(200,),
                        module="Anulaciones Pasadas",
                    )
                    if r_mant and r_mant.status_code == 200:
                        total_compensadas += 1

            # -----------------------------------------------------------------
            # d) Abonos CxC + Egresos Caja + Liquidación de las 3 Rutas
            # -----------------------------------------------------------------
            self._set_day(day_num, hour=15, minute=30)
            if pdv_cred_ids:
                f_cxc = Factura.objects.get(pk=pdv_cred_ids[0])
                if f_cxc.estado == EstadoFactura.VIGENTE and f_cxc.saldo() >= Decimal("30.00"):
                    self._req(
                        self.cli_facturacion,
                        "post",
                        f"/api/facturacion/facturas/{f_cxc.id}/abonos/",
                        {"forma": "efectivo", "monto": "30.00", "referencia": f"QAB-PDV-D{day_num:02d}"},
                        label=f"D{day_num} Abono CxC PDV",
                        expected_statuses=(201,),
                        module="CxC",
                        headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                    )
            if ruta_web_ids:
                for rid in ruta_web_ids:
                    f_rc = Factura.objects.get(pk=rid)
                    if f_rc.estado == EstadoFactura.VIGENTE and f_rc.saldo() >= Decimal("25.00"):
                        self._req(
                            self.cli_gerencia,
                            "post",
                            f"/api/facturacion/ruta/{f_rc.id}/abonos/",
                            {"forma": "transferencia", "monto": "25.00", "referencia": f"QAB-RUT-D{day_num:02d}"},
                            label=f"D{day_num} Abono CxC Ruta",
                            expected_statuses=(201,),
                            module="CxC",
                            headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                        )
                        break

            if turno_pdv_id is not None:
                self._req(
                    self.cli_facturacion,
                    "post",
                    f"/api/caja/turnos/{turno_pdv_id}/egresos/",
                    {"monto": "20.00", "nota": f"Hielo e insumos D{day_num}", "referencia": f"QEGR-D{day_num:02d}"},
                    label=f"D{day_num} Egreso caja PDV",
                    expected_statuses=(201,),
                    module="Caja",
                    headers={"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())},
                )

            # Finalizar y liquidar las 3 rutas (sobrantes buenos + mermas en días múltiplos de 3)
            self._set_day(day_num, hour=17, minute=0)
            for v_idx, (cli_v, _vu, _veh, _rn) in enumerate(vendedores_clients):
                c_id = carga_ids[v_idx]
                if not c_id:
                    continue
                self._req(
                    cli_v,
                    "post",
                    f"/api/mobile/v1/transfers/{c_id}/finish/",
                    {"finish_uuid": str(uuid.uuid4()), "observaciones": f"Fin ruta D{day_num} V{v_idx+1}"},
                    label=f"D{day_num} Finalizar ruta V{v_idx+1}",
                    expected_statuses=(200,),
                    module="Distribución",
                )
                liq_info = self._req(
                    self.cli_inventario,
                    "get",
                    f"/api/distribucion/cargas/{c_id}/liquidar/",
                    label=f"D{day_num} Consultar liquidación V{v_idx+1}",
                    expected_statuses=(200,),
                    module="Distribución",
                )
                ef_esp = liq_info.json()["efectivo_esperado"] if liq_info and liq_info.status_code == 200 else "0.00"
                tr_esp = liq_info.json()["transferencias_esperadas"] if liq_info and liq_info.status_code == 200 else "0.00"

                lineas_liq = []
                merma_aplicada = False
                for cl in CargaLinea.objects.filter(carga_id=c_id).order_by("id"):
                    _d, _v, pend = en_camion(cl)
                    reg = pend
                    if (day_num % 3 == 0) and (v_idx == 0) and not merma_aplicada and pend >= Decimal("1.000"):
                        reg = pend - Decimal("1.000")
                        mermas_totales_por_prod[cl.producto_id] += Decimal("1.000")
                        merma_aplicada = True
                    lineas_liq.append({"linea_id": cl.id, "regresado": f"{reg:.3f}"})

                liq_post = self._req(
                    self.cli_inventario,
                    "post",
                    f"/api/distribucion/cargas/{c_id}/liquidar/",
                    {
                        "efectivo_entregado": ef_esp,
                        "transferencias_reportadas": tr_esp,
                        "observaciones": f"Liquidación D{day_num} V{v_idx+1}",
                        "lineas": lineas_liq,
                    },
                    label=f"D{day_num} Liquidar carga V{v_idx+1}",
                    expected_statuses=(201,),
                    module="Distribución",
                )
                if liq_post and liq_post.status_code == 201:
                    self._req(
                        self.cli_gerencia,
                        "post",
                        f"/api/distribucion/liquidaciones/{liq_post.json()['liquidacion_id']}/decidir/",
                        {"decision": "aprobar", "motivo": f"Aprobado D{day_num}"},
                        label=f"D{day_num} Aprobar liquidación V{v_idx+1}",
                        expected_statuses=(200,),
                        module="Distribución",
                    )

            # -----------------------------------------------------------------
            # e) Cierres de Caja, Jornada Bodega y Cierre del Día
            # -----------------------------------------------------------------
            self._set_day(day_num, hour=18, minute=30)

            # Edge cases de cierre del día:
            # - Día 19: cerramos solo Ruta y probamos cierre sin forzar (400) y cierre forzado por Gerencia (200),
            #   dejando la caja PDV abierta para disparar el bloqueo de "caja de día anterior abierta" al inicio del Día 20.
            # - Día 50: probamos cierre sin forzar (400) y luego cerramos cajas normalmente y cerramos día (200).
            if day_num == 50:
                self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/contabilidad/cierre-dia/",
                    {"fecha": dia_str},
                    label="D50 Edge Case: Cerrar día con caja abierta sin forzar (400)",
                    expected_statuses=(400,),
                    module="Cierre Día",
                )

            caja_list = self._req(
                self.cli_facturacion,
                "get",
                "/api/caja/turnos/",
                label=f"D{day_num} Consultar cajas",
                expected_statuses=(200,),
                module="Caja",
            )
            turnos_data = caja_list.json().get("turnos", []) if caja_list and caja_list.status_code == 200 else []
            for tid, label_c in [(turno_pdv_id, "PDV"), (turno_ruta_id, "Ruta")]:
                if tid is None:
                    continue
                if day_num == 19 and label_c == "PDV":
                    # Dejar caja PDV de D19 abierta para probar bloqueo al iniciar D20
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
                    module="Caja",
                )

            self._req(
                self.cli_inventario,
                "post",
                "/api/bodega/jornada/cerrar/",
                {},
                label=f"D{day_num} Cerrar jornada Bodega",
                expected_statuses=(200,),
                module="Bodega/Compras",
            )

            self._req(
                self.cli_gerencia,
                "get",
                f"/api/contabilidad/cierre-dia/?fecha={dia_str}",
                label=f"D{day_num} Panel Cierre Día",
                expected_statuses=(200,),
                module="Cierre Día",
            )
            if day_num == 19:
                self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/contabilidad/cierre-dia/",
                    {"fecha": dia_str},
                    label="D19 Edge Case: Cierre día sin forzar con caja abierta (400)",
                    expected_statuses=(400,),
                    module="Cierre Día",
                )
                self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/contabilidad/cierre-dia/",
                    {"fecha": dia_str, "forzar_cierre_gerencia": True, "motivo": "Cierre forzado prueba QA D19"},
                    label="D19 Edge Case: Cierre día forzado por Gerencia (200)",
                    expected_statuses=(200,),
                    module="Cierre Día",
                )
            else:
                self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/contabilidad/cierre-dia/",
                    {"fecha": dia_str},
                    label=f"D{day_num} Ejecutar Cierre Día",
                    expected_statuses=(200,),
                    module="Cierre Día",
                )

            # Reportes periódicos en cierre de cada mes (Días 30, 60, 90)
            if day_num in (30, 60, 90):
                d_ini_s = self.base_date.isoformat()
                for ep_path, ep_lbl, ep_cli in [
                    ("/api/bodega/existencias/", "Existencias Bodega", self.cli_inventario),
                    (f"/api/contabilidad/balanza/?desde={d_ini_s}&hasta={dia_str}", "Balanza", self.cli_contador),
                    (f"/api/contabilidad/balance-general/?fecha_corte={dia_str}", "Balance General", self.cli_contador),
                    (f"/api/contabilidad/estado-resultados/?desde={d_ini_s}&hasta={dia_str}", "Estado Resultados", self.cli_contador),
                    (f"/api/contabilidad/kardex/?desde={d_ini_s}&hasta={dia_str}", "Kardex Valorizado", self.cli_contador),
                    ("/api/auditoria/en-vivo/", "Auditoría En Vivo", self.cli_gerencia),
                    ("/api/gerencia/operacion-vivo/", "Operación En Vivo", self.cli_gerencia),
                ]:
                    self._req(ep_cli, "get", ep_path, label=f"D{day_num} {ep_lbl}", expected_statuses=(200,), module="Contabilidad/Reportes")

        # =====================================================================
        # 3. AUDITORÍA CONTABLE, FISCAL, INVENTARIO, CXC/CXP Y SAR (DÍA 90)
        # =====================================================================
        d_ini_str = self.base_date.isoformat()
        d_fin_str = (self.base_date + timedelta(days=89)).isoformat()

        # 3.1 Cero HTTP 500
        audit_500_ok = self.http_500_count == 0
        if not audit_500_ok:
            self._record_bug("Auditoría HTTP 500", "GLOBAL", "ALL", 500, f"Se registraron {self.http_500_count} HTTP 500.")

        # 3.2 Partida Doble en cada PartidaContable
        partidas_ok = True
        partidas_qs = PartidaContable.objects.filter(estado=EstadoPartida.CONTABILIZADA).prefetch_related("lineas")
        partidas_count = partidas_qs.count()
        for p in partidas_qs:
            sd = sum((l.debe for l in p.lineas.all()), Decimal("0.00"))
            sh = sum((l.haber for l in p.lineas.all()), Decimal("0.00"))
            if sd != sh or p.total_debe != p.total_haber or sd != p.total_debe:
                partidas_ok = False
                self._record_bug("Auditoría Partida Doble", f"Partida {p.numero}", "DB", 0, f"Descuadre {p.numero}: debe={sd}, haber={sh}")

        # Todas las facturas vigentes deben tener PartidaContable (incluyendo ANDROID!)
        facs_vigentes = Factura.objects.filter(estado=EstadoFactura.VIGENTE).count()
        partidas_ventas = PartidaContable.objects.filter(origen_modulo="facturacion", origen_evento="venta_emitida").count()
        facs_totales = Factura.objects.count()
        if partidas_ventas != facs_totales:
            self._record_bug(
                "Auditoría Cobertura Contable Ventas",
                "PartidaContable",
                "DB",
                0,
                f"Facturas emitidas={facs_totales} vs Partidas venta_emitida={partidas_ventas}",
            )

        # 3.3 Balanza de Comprobación & Ecuación Contable (Balance General)
        bal_r = self._req(self.cli_contador, "get", f"/api/contabilidad/balanza/?desde={d_ini_str}&hasta={d_fin_str}", label="Balanza Trimestre", expected_statuses=(200,), module="Contabilidad/Reportes")
        bg_r = self._req(self.cli_contador, "get", f"/api/contabilidad/balance-general/?fecha_corte={d_fin_str}", label="Balance General Trimestre", expected_statuses=(200,), module="Contabilidad/Reportes")
        bal_ok = False
        bg_ok = False
        bal_tot = {}
        bg_json = {}
        if bal_r and bal_r.status_code == 200:
            bal_tot = bal_r.json().get("totales", {})
            bal_ok = bool(bal_tot.get("cuadra_movimientos") and bal_tot.get("cuadra_saldos"))
            if not bal_ok:
                self._record_bug("Auditoría Balanza", "/api/contabilidad/balanza/", "get", 200, f"Balanza descuadrada: {bal_tot}")
        if bg_r and bg_r.status_code == 200:
            bg_json = bg_r.json()
            bg_ok = bool(bg_json.get("cuadra"))
            if not bg_ok:
                self._record_bug("Auditoría Balance General", "/api/contabilidad/balance-general/", "get", 200, f"Ecuación contable descuadrada: {bg_json}")

        # 3.4 Cruce Fiscal SAR vs Contabilidad (consulta mes por mes para evitar límite [:1000] en LibroVentasSarView)
        sar_exenta = Decimal("0.00")
        sar_g15 = Decimal("0.00")
        sar_isv15 = Decimal("0.00")
        sar_g18 = Decimal("0.00")
        sar_isv18 = Decimal("0.00")
        sar_total_vig = Decimal("0.00")
        for m_ini, m_fin in [
            ("2026-10-01", "2026-10-31"),
            ("2026-11-01", "2026-11-30"),
            ("2026-12-01", "2026-12-31"),
        ]:
            lv = self._req(
                self.cli_contador,
                "get",
                f"/api/contabilidad/libro-ventas-sar/?desde={m_ini}&hasta={m_fin}&tipo_doc=fiscal&estado=vigente",
                label=f"Libro Ventas SAR {m_ini[:7]}",
                expected_statuses=(200,),
                module="Contabilidad/Reportes",
            )
            if lv and lv.status_code == 200:
                tots = lv.json().get("totales", {})
                sar_exenta += Decimal(tots.get("exenta", "0.00"))
                sar_g15 += Decimal(tots.get("gravada_15", "0.00"))
                sar_isv15 += Decimal(tots.get("isv_15", "0.00"))
                sar_g18 += Decimal(tots.get("gravada_18", "0.00"))
                sar_isv18 += Decimal(tots.get("isv_18", "0.00"))
                sar_total_vig += Decimal(tots.get("total", "0.00"))

        # Notas de crédito vigentes restan del neto fiscal SAR en Contabilidad (4102.01 y 2102.01)
        nc_base_total = Decimal("0.00")
        nc_isv_total = Decimal("0.00")
        for nc in NotaCredito.objects.filter(estado=EstadoNota.VIGENTE).prefetch_related("lineas__factura_linea"):
            nc_b = Decimal("0.00")
            nc_i = Decimal("0.00")
            for ncl in nc.lineas.all():
                tasa = Decimal(ncl.factura_linea.tasa_impuesto or 0)
                imp = Decimal(ncl.importe)
                if tasa > 0:
                    b = (imp / (Decimal("1") + tasa / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    i = imp - b
                else:
                    b = imp
                    i = Decimal("0.00")
                nc_b += b
                nc_i += i
            diff_nc = nc.total - (nc_b + nc_i)
            nc_b += diff_nc
            nc_base_total += nc_b
            nc_isv_total += nc_i

        sar_neto_ingresos = (sar_exenta + sar_g15 + sar_g18) - nc_base_total
        sar_neto_isv = (sar_isv15 + sar_isv18) - nc_isv_total

        def _saldo_cta(codigo):
            agg = PartidaLinea.objects.filter(
                partida__estado=EstadoPartida.CONTABILIZADA, cuenta__codigo=codigo
            ).aggregate(d=Sum("debe"), h=Sum("haber"))
            return (agg["d"] or Decimal("0.00")), (agg["h"] or Decimal("0.00"))

        d_4101_1, h_4101_1 = _saldo_cta("4101.01")
        d_4101_2, h_4101_2 = _saldo_cta("4101.02")
        d_4101_3, h_4101_3 = _saldo_cta("4101.03")
        d_4102_1, h_4102_1 = _saldo_cta("4102.01")
        d_2102_1, h_2102_1 = _saldo_cta("2102.01")

        conta_neto_ingresos = (h_4101_1 - d_4101_1) + (h_4101_2 - d_4101_2) + (h_4101_3 - d_4101_3) - (d_4102_1 - h_4102_1)
        conta_neto_isv = h_2102_1 - d_2102_1

        cruce_sar_ok = (sar_neto_ingresos == conta_neto_ingresos) and (sar_neto_isv == conta_neto_isv)
        if not cruce_sar_ok:
            self._record_bug(
                "Auditoría Cruce Fiscal SAR",
                "SAR vs Contabilidad",
                "DB",
                0,
                f"Descuadre Fiscal SAR vs Contabilidad: Ingresos SAR={sar_neto_ingresos} vs Conta={conta_neto_ingresos} | "
                f"ISV SAR={sar_neto_isv} vs Conta={conta_neto_isv}",
            )

        # 3.5 Cruce Inventario: Inicial + Compras - Ventas Netas - Mermas == Stock Final (Bodega + POS)
        inv_ok = True
        inv_rows = []
        for prod in self.productos:
            ini = inicial_por_prod[prod.id]
            comp = total_comprado_por_prod[prod.id]
            vendido_bruto = (
                FacturaLinea.objects.filter(factura__estado=EstadoFactura.VIGENTE)
                .filter(
                    Q(existencia_pos__producto=prod)
                    | Q(carga_linea__producto=prod)
                    | Q(despacho_linea__linea__producto=prod)
                )
                .aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            acreditado_nc = (
                FacturaLinea.objects.filter(
                    factura__estado=EstadoFactura.VIGENTE,
                    acreditaciones__nota__estado=EstadoNota.VIGENTE,
                )
                .filter(
                    Q(existencia_pos__producto=prod)
                    | Q(carga_linea__producto=prod)
                    | Q(despacho_linea__linea__producto=prod)
                )
                .aggregate(t=Sum("acreditaciones__cantidad"))["t"]
                or Decimal("0.000")
            )
            vta_neta = vendido_bruto - acreditado_nc
            merma = mermas_totales_por_prod[prod.id]
            esp = ini + comp - vta_neta - merma
            real = Existencia.objects.filter(producto=prod).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
            ok_p = real == esp
            if not ok_p:
                inv_ok = False
                self._record_bug(
                    "Auditoría Inventario",
                    "Existencia",
                    "DB",
                    0,
                    f"Descuadre {prod.codigo}: Ini={ini}+Comp={comp}-VtaNeta={vta_neta}-Merma={merma}=Esp={esp} vs Real={real}",
                )
            inv_rows.append((prod.codigo, ini, comp, vta_neta, merma, esp, real, ok_p))

        # 3.6 Cruce CxC y CxP vs Contabilidad (1103.01 y 2101.01)
        cxc_subledger = sum(
            (f.saldo() for f in Factura.objects.filter(estado=EstadoFactura.VIGENTE).prefetch_related("lineas", "pagos", "notas")),
            Decimal("0.00"),
        )
        d_cxc, h_cxc = _saldo_cta("1103.01")
        conta_cxc = d_cxc - h_cxc
        cxc_ok = cxc_subledger == conta_cxc
        if not cxc_ok:
            self._record_bug(
                "Auditoría CxC",
                "1103.01 vs Facturas",
                "DB",
                0,
                f"Descuadre CxC: Subledger Facturas={cxc_subledger} vs Cuenta 1103.01={conta_cxc}",
            )

        cxp_subledger = sum(
            (c.saldo_pendiente() for c in Compra.objects.filter(estado=EstadoCompra.CONFIRMADA).prefetch_related("pagos")),
            Decimal("0.00"),
        )
        d_cxp, h_cxp = _saldo_cta("2101.01")
        conta_cxp = h_cxp - d_cxp
        cxp_ok = cxp_subledger == conta_cxp
        if not cxp_ok:
            self._record_bug(
                "Auditoría CxP",
                "2101.01 vs Compras",
                "DB",
                0,
                f"Descuadre CxP: Subledger Compras={cxp_subledger} vs Cuenta 2101.01={conta_cxp}",
            )

        # 3.7 Correlativos SAR/CAI 100% secuenciales sin saltos ni duplicados
        sar_ok = True
        sar_rows = []
        for rango in RangoFiscal.objects.all().order_by("serie"):
            corrs = [
                int(n)
                for n in Factura.objects.filter(cai=rango.cai, serie=rango.serie, numero__isnull=False)
                .order_by("numero", "id")
                .values_list("numero", flat=True)
            ]
            dups = len(corrs) != len(set(corrs))
            esp_c = list(range(rango.desde, rango.desde + len(corrs))) if corrs else []
            gaps = corrs != esp_c
            if dups or gaps:
                sar_ok = False
                self._record_bug("Auditoría SAR/CAI", rango.serie, "DB", 0, f"SAR inconsistente {rango.serie}: n={len(corrs)}, dups={dups}, gaps={gaps}")
            sar_rows.append((rango.serie, len(corrs), corrs[0] if corrs else None, corrs[-1] if corrs else None, not dups and not gaps))

        # 3.8 AuditLog
        audit_count = AuditLog.objects.count()
        audit_mods = {row["modulo"]: row["c"] for row in AuditLog.objects.values("modulo").annotate(c=Count("id")).order_by("-c")}

        total_elapsed = time.perf_counter() - t_start

        # Rendimiento por módulo
        by_mod = {}
        for el, _m, _p, _sc, _lbl, mod in self.timings:
            by_mod.setdefault(mod, []).append(el)
        mod_stats = sorted(
            [(statistics.mean(v), max(v), len(v), sum(1 for x in v if x > 1.5), k) for k, v in by_mod.items()],
            reverse=True,
        )

        print("\n" + "=" * 92)
        print("REPORTE QA & AUDITORÍA CONTABLE — TRIMESTRE COMPLETO (90 DÍAS OPERATIVOS)")
        print("=" * 92)
        print(f"Total requests HTTP ejecutados : {self.total_requests}")
        print(f"Tiempo total de simulación     : {total_elapsed:.2f}s")
        print(f"Facturas emitidas / anuladas / compensadas (NC): {total_facturas} / {total_anuladas} / {total_compensadas}")
        print(f"Respuestas HTTP 500            : {self.http_500_count}")
        print(f"Requests > 1.5s                : {len(self.slow_requests)}")
        print(f"Bugs/descuadres detectados     : {len(self.bugs)}")

        print("\n--- RENDIMIENTO POR MÓDULO ---")
        for avg_t, max_t, cnt, slow_n, mod_name in mod_stats:
            print(f"  {mod_name:24s} | n={cnt:4d} | avg={avg_t*1000:6.2f} ms | max={max_t*1000:6.2f} ms | >1.5s={slow_n}")

        if self.slow_requests:
            print("\n--- REQUESTS > 1.5s ---")
            for el, m, p, sc, lbl, mod in self.slow_requests:
                print(f"  [{el:.3f}s] {m} {p} -> HTTP {sc} ({mod} / {lbl})")

        print("\n--- AUDITORÍAS CONTABLES, FISCALES Y OPERATIVAS (DÍA 90) ---")
        print(f"  [1] Partida Doble          : {'OK' if partidas_ok else 'FAIL'} ({partidas_count} partidas; ventas={partidas_ventas}/{facs_totales} facturas)")
        print(f"  [2] Balanza Comprobación   : {'OK' if bal_ok else 'FAIL'} (Mov Debe={bal_tot.get('mov_debe')} / Haber={bal_tot.get('mov_haber')} | Saldo D={bal_tot.get('saldo_final_deudor')} / A={bal_tot.get('saldo_final_acreedor')})")
        print(f"  [3] Ecuación Balance Gral. : {'OK' if bg_ok else 'FAIL'} (Activos={bg_json.get('total_activos')} == P+P={bg_json.get('total_pasivo_patrimonio')})")
        print(f"  [4] Cruce Fiscal SAR/Conta : {'OK' if cruce_sar_ok else 'FAIL'} (Ingresos SAR={sar_neto_ingresos} vs Conta={conta_neto_ingresos} | ISV SAR={sar_neto_isv} vs Conta={conta_neto_isv})")
        print(f"  [5] Cruce Inventario (6)   : {'OK' if inv_ok else 'FAIL'}")
        for cod, ini, comp, vta, mer, esp, real, ok_p in inv_rows:
            print(f"      - {cod:8s}: Ini={ini} + Comp={comp} - VtaNeta={vta} - Merma={mer} => Esp={esp} | Real={real} [{'OK' if ok_p else 'DIFF'}]")
        print(f"  [6] Cruce CxC (1103.01)    : {'OK' if cxc_ok else 'FAIL'} (Subledger={cxc_subledger} vs 1103.01={conta_cxc})")
        print(f"  [7] Cruce CxP (2101.01)    : {'OK' if cxp_ok else 'FAIL'} (Subledger={cxp_subledger} vs 2101.01={conta_cxp})")
        print(f"  [8] Correlativos SAR/CAI   : {'OK' if sar_ok else 'FAIL'}")
        for ser, cnt, cmin, cmax, ok_s in sar_rows:
            print(f"      - {ser}: {cnt} docs ({cmin}..{cmax}) [{'OK' if ok_s else 'FAIL'}]")
        print(f"  [9] AuditLog               : OK (total={audit_count}, módulos={audit_mods})")

        if self.bugs:
            print("\n--- FALLOS / DESCUADRES DETECTADOS ---")
            for idx, b in enumerate(self.bugs, start=1):
                print(f"\n  [{idx}] {b['area']} | {b['endpoint']} | HTTP {b['status_code']}")
                print(f"      {b['detail']}")
                if b["traceback"]:
                    print(b["traceback"])
        print("=" * 92 + "\n")

        self.assertEqual(self.http_500_count, 0, f"Se detectaron {self.http_500_count} HTTP 500.")
        self.assertEqual(len(self.bugs), 0, f"Se detectaron {len(self.bugs)} fallos/descuadres.")


class ExtremeConcurrency40UsersTest(SimpleTestCase):
    """
    Ataque de concurrencia extrema con 40 usuarios simultáneos sobre SQLite WAL real:
    - 16 facturaciones PDV simultáneas
    - 8 facturaciones móviles (ANDROID) simultáneas
    - 4 traslados de Bodega simultáneos
    - 6 consultas concurrentes a /api/gerencia/operacion-vivo/
    - 6 consultas concurrentes a /api/auditoria/en-vivo/
    """

    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._wal_db_path = os.path.join(cls._tmpdir.name, "test_quarter_wal_40.sqlite3")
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
        self.facturacion = User.objects.get(username="facturacion")
        self.inventario = User.objects.get(username="inventario")
        self.vendedor1 = User.objects.get(username="vendedor")
        rol_v = Role.objects.get(code=RoleCode.VENDEDOR)
        self.vendedor2, _ = User.objects.get_or_create(
            username="vendedor2_wal",
            defaults={"first_name": "V2", "last_name": "WAL", "role": rol_v, "is_active": True},
        )
        self.vendedor2.set_password(DEMO_PASSWORD)
        self.vendedor2.save(update_fields=["password"])

        self.veh1 = Vehiculo.objects.get(codigo="camion-1")
        self.veh1.vendedor = self.vendedor1
        self.veh1.save(update_fields=["vendedor"])
        self.veh2 = Vehiculo.objects.get(codigo="camion-2")
        self.veh2.vendedor = self.vendedor2
        self.veh2.save(update_fields=["vendedor"])
        self.vendedor1.vehiculo_asignado = self.veh1
        self.vendedor1.save(update_fields=["vehiculo_asignado"])
        self.vendedor2.vehiculo_asignado = self.veh2
        self.vendedor2.save(update_fields=["vehiculo_asignado"])

        self.punto_pdv = PuntoVenta.objects.get(code="sala_de_ventas")
        self.punto_foranea = PuntoVenta.objects.get(code="ruta_foranea")
        self.bp, _ = Ubicacion.objects.get_or_create(
            codigo="bodega-principal",
            defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL, "activa": True},
        )
        self.ub_pos, _ = Ubicacion.objects.get_or_create(
            codigo=f"pos-{self.punto_pdv.code}",
            defaults={"nombre": f"POS · {self.punto_pdv.name}", "tipo": TipoUbicacion.PUNTO_VENTA, "punto_venta": self.punto_pdv, "activa": True},
        )

        self.prod = Producto.objects.create(
            codigo="WAL40-PE",
            nombre="Pollo Concurrencia 40",
            unidad=UnidadMedida.LIBRA,
            tipo_impuesto=TipoImpuesto.ISV_15,
            precio_base=Decimal("100.00"),
            controla_lote=True,
            activo=True,
        )
        self.ex_pos = Existencia.objects.create(
            ubicacion=self.ub_pos,
            producto=self.prod,
            lote="WAL-POS-1",
            fecha_vencimiento=self.hoy + timedelta(days=30),
            cantidad=Decimal("500.000"),
            costo_unitario=Decimal("60.0000"),
        )
        self.ex_bod_list = [
            Existencia.objects.create(
                ubicacion=self.bp,
                producto=self.prod,
                lote=f"WAL-BOD-{i}",
                fecha_vencimiento=self.hoy + timedelta(days=30),
                cantidad=Decimal("100.000"),
                costo_unitario=Decimal("60.0000"),
            )
            for i in range(4)
        ]

        self.cliente_pdv = Cliente.objects.create(
            codigo="WAL40-CLI",
            nombre="Cliente Concurrencia 40",
            rtn="08011999004040",
            punto=self.punto_pdv,
            credito_habilitado=True,
            limite_credito=Decimal("1000000.00"),
            dias_credito=15,
            activo=True,
        )
        self.cliente_mov = Cliente.objects.create(
            codigo="WAL40-MOV",
            nombre="Cliente Móvil 40",
            rtn="08011999004041",
            punto=self.punto_foranea,
            vendedor=self.vendedor1,
            activo=True,
        )
        self.cliente_mov2 = Cliente.objects.create(
            codigo="WAL40-MOV2",
            nombre="Cliente Móvil 40 V2",
            rtn="08011999004042",
            punto=self.punto_foranea,
            vendedor=self.vendedor2,
            activo=True,
        )

        # Logins
        self.token_ger = self._tok("/api/auth/login/", "gerencia")
        self.token_fac = self._tok("/api/auth/login/", "facturacion")
        self.token_inv = self._tok("/api/auth/login/", "inventario")
        self.token_v1 = self._tok("/api/mobile/v1/auth/login/", "vendedor")
        self.token_v2 = self._tok("/api/mobile/v1/auth/login/", "vendedor2_wal")

        # Rangos fiscales PDV y Foránea + Caja abierta PDV
        c_ger = APIClient()
        c_ger.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_ger}")
        c_ger.post(
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto_pdv.id,
                "tipo": TipoFiscal.FACTURA,
                "serie": "000-010-01",
                "cai": "E1B2C3-D4E5F6-010203-040506-070809-10",
                "fecha_limite": (self.hoy + timedelta(days=90)).isoformat(),
                "desde": 1,
                "hasta": 1000,
            },
            format="json",
        )
        c_ger.post(
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto_foranea.id,
                "tipo": TipoFiscal.FACTURA,
                "serie": "000-011-01",
                "cai": "F1B2C3-D4E5F6-010203-040506-070809-11",
                "fecha_limite": (self.hoy + timedelta(days=90)).isoformat(),
                "desde": 1,
                "hasta": 1000,
            },
            format="json",
        )
        c_ger.post("/api/bodega/jornada/abrir/", {}, format="json")
        c_fac = APIClient()
        c_fac.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_fac}")
        c_fac.post("/api/caja/turnos/", {"punto_id": self.punto_pdv.id, "monto_inicial": "500.00"}, format="json")

        # Cargas móviles listas para V1 y V2 (4 facturas cada uno)
        self.carga1 = Carga.objects.create(vehiculo=self.veh1, fecha=self.hoy, estado=EstadoCarga.EN_RUTA, creado_por=self.gerencia)
        self.cl1 = CargaLinea.objects.create(
            carga=self.carga1, producto=self.prod, lote="WAL-TRK-1", fecha_vencimiento=self.hoy + timedelta(days=30), cantidad=Decimal("100.000")
        )
        self.carga2 = Carga.objects.create(vehiculo=self.veh2, fecha=self.hoy, estado=EstadoCarga.EN_RUTA, creado_por=self.gerencia)
        self.cl2 = CargaLinea.objects.create(
            carga=self.carga2, producto=self.prod, lote="WAL-TRK-2", fecha_vencimiento=self.hoy + timedelta(days=30), cantidad=Decimal("100.000")
        )

    def _tok(self, url, username):
        c = APIClient()
        r = c.post(url, {"username": username, "password": DEMO_PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["access"]

    def test_40_concurrent_users_sqlite_wal(self):
        with connections["default"].cursor() as cur:
            cur.execute("PRAGMA journal_mode;")
            journal_mode = cur.fetchone()[0]

        def worker(idx):
            try:
                client = APIClient()
                t0 = time.perf_counter()
                if idx < 16:
                    # 16 facturaciones PDV simultáneas
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_fac}")
                    resp = client.post(
                        "/api/facturacion/facturas/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "cliente_id": self.cliente_pdv.id,
                            "fecha": self.hoy_str,
                            "lleva_cai": True,
                            "nota": f"WAL40 PDV #{idx}",
                            "lineas": [{"existencia_id": self.ex_pos.id, "cantidad": "1.000"}],
                            "pagos": [{"forma": "efectivo", "monto": "115.00"}],
                        },
                        format="json",
                    )
                    op = "PDV_FACTURA"
                elif idx < 24:
                    # 8 facturaciones móviles ANDROID simultáneas (4 en V1, 4 en V2)
                    m_idx = idx - 16
                    use_v1 = m_idx < 4
                    tok = self.token_v1 if use_v1 else self.token_v2
                    carga_use = self.carga1 if use_v1 else self.carga2
                    cl_use = self.cl1 if use_v1 else self.cl2
                    cli_use = self.cliente_mov if use_v1 else self.cliente_mov2
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")
                    uid = str(uuid.uuid4())
                    resp = client.post(
                        "/api/mobile/v1/invoices/",
                        {
                            "uuid": uid,
                            "client_uuid": uid,
                            "secuencia_local": (m_idx % 4) + 1,
                            "dispositivo_id": f"WAL40-AND-{'1' if use_v1 else '2'}",
                            "transfer_id": carga_use.id,
                            "cliente_id": cli_use.id,
                            "fecha": self.hoy_str,
                            "tipo_documento": "FACTURA",
                            "lleva_cai": True,
                            "forma_pago": "efectivo",
                            "lineas": [
                                {
                                    "carga_linea_id": cl_use.id,
                                    "producto_id": self.prod.id,
                                    "cantidad": "1.000",
                                    "precio_unitario": "100.00",
                                }
                            ],
                        },
                        format="json",
                    )
                    op = "MOVIL_FACTURA"
                elif idx < 28:
                    # 4 traslados de Bodega simultáneos
                    b_idx = idx - 24
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_inv}")
                    resp = client.post(
                        "/api/bodega/traslado-punto/",
                        {
                            "punto_id": self.punto_pdv.id,
                            "existencia_id": self.ex_bod_list[b_idx].id,
                            "cantidad": "5.000",
                            "nota": f"WAL40 Traslado #{b_idx}",
                        },
                        format="json",
                    )
                    op = "BODEGA_TRASLADO"
                elif idx < 34:
                    # 6 consultas operacion-vivo
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_ger}")
                    resp = client.get("/api/gerencia/operacion-vivo/")
                    op = "GERENCIA_VIVO"
                else:
                    # 6 consultas auditoria/en-vivo
                    client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_ger}")
                    resp = client.get("/api/auditoria/en-vivo/")
                    op = "AUDITORIA_VIVO"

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

        captured_locks = []

        class _LockHandler(logging.Handler):
            def emit(self, record):
                msg = self.format(record)
                if "database is locked" in msg or "OperationalError" in msg:
                    captured_locks.append(msg)

        exc_logger = logging.getLogger("config.exceptions")
        lh = _LockHandler()
        exc_logger.addHandler(lh)

        t0 = time.perf_counter()
        results = []
        try:
            with ThreadPoolExecutor(max_workers=40) as executor:
                futs = [executor.submit(worker, i) for i in range(40)]
                for fut in as_completed(futs):
                    results.append(fut.result())
        finally:
            exc_logger.removeHandler(lh)
        total_t = time.perf_counter() - t0

        locked_total = max(
            len([r for r in results if r["error"] and "locked" in r["error"].lower()]),
            len(captured_locks),
        )
        http_500s = [r for r in results if r["status"] >= 500 or r["error"]]
        unexpected = [r for r in results if r["status"] not in (200, 201)]

        pdv_corrs = [
            int(n)
            for n in Factura.objects.filter(serie="000-010-01", numero__isnull=False)
            .order_by("numero")
            .values_list("numero", flat=True)
        ]
        mov_corrs = [
            int(n)
            for n in Factura.objects.filter(serie="000-011-01", numero__isnull=False)
            .order_by("numero")
            .values_list("numero", flat=True)
        ]
        partidas_ventas = PartidaContable.objects.filter(
            origen_modulo="facturacion", origen_evento="venta_emitida", estado=EstadoPartida.CONTABILIZADA
        ).count()
        total_facs = Factura.objects.count()

        by_op = {}
        for r in results:
            by_op.setdefault(r["op"], []).append(r)

        print("\n" + "=" * 92)
        print("REPORTE CONCURRENCIA EXTREMA — 40 USUARIOS SIMULTÁNEOS (SQLITE WAL)")
        print("=" * 92)
        print(f"PRAGMA journal_mode         : {journal_mode}")
        print(f"Tiempo total ráfaga (40 req): {total_t:.3f}s")
        print(f"Errores database is locked  : {locked_total}")
        print(f"Respuestas HTTP 500         : {len(http_500s)}")
        print(f"Correlativos PDV (16 esp.)  : {len(pdv_corrs)} -> {pdv_corrs}")
        print(f"Correlativos Móvil (8 esp.) : {len(mov_corrs)} -> {mov_corrs}")
        print(f"Facturas contabilizadas     : {partidas_ventas}/{total_facs}")
        for op_name, rows in sorted(by_op.items()):
            ok_c = sum(1 for x in rows if x["status"] in (200, 201))
            avg_ms = statistics.mean(x["elapsed"] for x in rows) * 1000
            max_ms = max(x["elapsed"] for x in rows) * 1000
            print(f"  {op_name:18s} | {ok_c:2d}/{len(rows):2d} OK | avg={avg_ms:6.1f} ms | max={max_ms:6.1f} ms")
        if unexpected:
            print("\n  DETALLE DE RESPUESTAS NO-200/201:")
            for r in unexpected:
                print(f"    [W{r['idx']}] {r['op']} -> HTTP {r['status']} {r['error'] or ''} {r['body']}")
        print("=" * 92 + "\n")

        self.assertEqual(journal_mode.lower(), "wal")
        self.assertEqual(locked_total, 0, f"Se detectaron {locked_total} bloqueos database is locked.")
        self.assertEqual(len(http_500s), 0, f"Se detectaron HTTP 500: {http_500s}")
        self.assertEqual(len(unexpected), 0, f"Respuestas inesperadas: {unexpected}")
        self.assertEqual(pdv_corrs, list(range(1, 17)))
        self.assertEqual(mov_corrs, list(range(1, 9)))
        self.assertEqual(partidas_ventas, total_facs)
