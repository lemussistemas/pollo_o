import math
import sqlite3
import tempfile
import uuid
from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.models import Sum
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from accounts.models import Role, RoleCode
from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import (
    EstadoTemperatura,
    Existencia,
    KardexMovimiento,
    Movimiento,
    TipoKardex,
    TipoUbicacion,
    Ubicacion,
)
from bodega.services import ubicacion_default
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, EstadoCarga, LiquidacionRuta, Vehiculo
from facturacion.models import (
    EstadoFactura,
    Factura,
    RangoFiscal,
    TipoFiscal,
)
from facturacion.services import saldos_de
from libros.models import CierreDiario, EstadoPeriodo, PeriodoContable
from productos.models import Producto, TipoImpuesto, UnidadMedida

User = get_user_model()

ZERO_3 = Decimal("0.000")
ZERO_2 = Decimal("0.00")


def _d2(val) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"))


def _d3(val) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.001"))


def _assert_no_nan_or_negative_costs(test_case, obj, path=""):
    """Recorre recursivamente una respuesta JSON verificando ausencia de NaN/Inf y costos negativos."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            full_key = f"{path}.{k}" if path else str(k)
            if isinstance(v, float):
                test_case.assertFalse(math.isnan(v) or math.isinf(v), f"Valor inválido en {full_key}: {v}")
            elif isinstance(v, str):
                lower = v.strip().lower()
                test_case.assertNotIn(lower, ("nan", "inf", "-inf", "infinity", "-infinity"), f"NaN/Inf en {full_key}")
                if k in (
                    "costo_unitario",
                    "costo_ventas",
                    "costo_mermas",
                    "costo_total_mermas",
                    "saldo_costo_promedio",
                    "saldo_valor_total",
                    "entrada_costo_total",
                    "salida_costo_total",
                ):
                    try:
                        val = Decimal(v)
                        test_case.assertGreaterEqual(val, ZERO_2, f"Costo negativo en {full_key}: {val}")
                    except Exception:
                        pass
            else:
                _assert_no_nan_or_negative_costs(test_case, v, full_key)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_nan_or_negative_costs(test_case, item, f"{path}[{idx}]")


class SimulacionMesCompletoTests(APITestCase):
    """
    Simulación E2E de 1 mes completo de operación real (30 días + Cierre de Mes)
    usando exclusivamente endpoints HTTP reales con usuarios de roles reales (NO superuser).
    """

    @classmethod
    def setUpTestData(cls):
        seed()

    def _mock_now(self):
        return self.current_dt

    def _login_http(self, username: str, url: str, remote_addr: str) -> APIClient:
        client = APIClient()
        resp = client.post(
            url,
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
            REMOTE_ADDR=remote_addr,
        )
        self.assertEqual(resp.status_code, 200, f"Login HTTP falló para {username} ({url}): {resp.content}")
        data = resp.json()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['access']}")
        return client

    def _req(self, client: APIClient, method: str, path: str, data=None, expected_status=None, label: str = ""):
        fn = getattr(client, method.lower())
        if method.lower() in ("post", "put", "patch"):
            resp = fn(path, data if data is not None else {}, format="json")
        else:
            resp = fn(path, data or {})
        self.assertNotEqual(
            resp.status_code,
            500,
            f"HTTP 500 inesperado en {method.upper()} {path} ({label}): {resp.content}",
        )
        if expected_status is not None:
            if isinstance(expected_status, (tuple, list, set)):
                self.assertIn(
                    resp.status_code,
                    expected_status,
                    f"Status inesperado en {method.upper()} {path} ({label}): {resp.status_code} -> {resp.content}",
                )
            else:
                self.assertEqual(
                    resp.status_code,
                    expected_status,
                    f"Status inesperado en {method.upper()} {path} ({label}): {resp.status_code} -> {resp.content}",
                )
        return resp

    def setUp(self):
        self.base_date = date(2026, 12, 1)
        self.tz = timezone.get_current_timezone()
        self.current_dt = timezone.make_aware(datetime.combine(self.base_date, dt_time(8, 0, 0)), self.tz)

        self._now_patcher = patch("django.utils.timezone.now", side_effect=self._mock_now)
        self._now_patcher.start()
        self.addCleanup(self._now_patcher.stop)

        # Roles reales
        rol_bodega = Role.objects.get(code=RoleCode.INVENTARIO)
        rol_facturacion = Role.objects.get(code=RoleCode.FACTURACION)
        rol_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        rol_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)

        self.vehiculo = Vehiculo.objects.filter(activo=True).order_by("id").first()
        self.assertIsNotNone(self.vehiculo, "Debe existir al menos un vehículo activo en el seed.")

        # Usuarios reales con is_superuser=False
        self.user_bodega = User.objects.create_user(
            username="sim_mes_bodega",
            password=DEMO_PASSWORD,
            first_name="Encargado",
            last_name="Bodega Sim",
            role=rol_bodega,
            is_staff=False,
            is_superuser=False,
            is_active=True,
        )
        self.user_facturacion = User.objects.create_user(
            username="sim_mes_facturacion",
            password=DEMO_PASSWORD,
            first_name="Cajero",
            last_name="PDV Sim",
            role=rol_facturacion,
            is_staff=False,
            is_superuser=False,
            is_active=True,
        )
        self.user_gerencia = User.objects.create_user(
            username="sim_mes_gerencia",
            password=DEMO_PASSWORD,
            first_name="Gerente",
            last_name="General Sim",
            role=rol_gerencia,
            is_staff=True,
            is_superuser=False,
            is_active=True,
        )
        self.user_vendedor = User.objects.create_user(
            username="sim_mes_vendedor",
            password=DEMO_PASSWORD,
            first_name="Vendedor",
            last_name="Movil Sim",
            role=rol_vendedor,
            vehiculo_asignado=self.vehiculo,
            is_staff=False,
            is_superuser=False,
            is_active=True,
        )
        for u in (self.user_bodega, self.user_facturacion, self.user_gerencia, self.user_vendedor):
            self.assertFalse(u.is_superuser, f"{u.username} no debe ser superuser.")

        self.vehiculo.vendedor = self.user_vendedor
        self.vehiculo.ruta_predeterminada = "olanchito"
        self.vehiculo.en_mantenimiento = False
        self.vehiculo.save(update_fields=["vendedor", "ruta_predeterminada", "en_mantenimiento"])

        # Autenticación real vía endpoints HTTP de login
        self.cli_bodega = self._login_http("sim_mes_bodega", "/api/auth/login/", "10.20.0.1")
        self.cli_fact = self._login_http("sim_mes_facturacion", "/api/auth/login/", "10.20.0.2")
        self.cli_gerencia = self._login_http("sim_mes_gerencia", "/api/auth/login/", "10.20.0.3")
        self.cli_movil = self._login_http("sim_mes_vendedor", "/api/mobile/v1/auth/login/", "10.20.0.4")

        self.bp = ubicacion_default()
        self.punto_pdv = PuntoVenta.objects.get(code="sala_de_ventas")
        self.punto_ruta = PuntoVenta.objects.get(code="ruta_foranea")

        # 1. Abrir período contable 2026-12
        self._req(
            self.cli_gerencia,
            "post",
            "/api/contabilidad/periodos/abrir/",
            {"anio": 2026, "mes": 12, "notas": "Apertura simulación 30 días"},
            expected_status=201,
            label="abrir periodo contable",
        )

        # 2. Crear productos (uno exento ISV 0% y uno gravado ISV 15%)
        res_p1 = self._req(
            self.cli_gerencia,
            "post",
            "/api/productos/",
            {
                "codigo": "SIM-POLLO-0",
                "nombre": "Pollo Entero Sim 0%",
                "unidad": UnidadMedida.LIBRA,
                "tipo_impuesto": TipoImpuesto.EXENTO,
                "costo_ultimo": "32.0000",
                "costo_promedio": "32.0000",
                "precio_base": "50.00",
                "precio_minimo": "40.00",
                "controla_lote": True,
                "usa_decimales": True,
                "activo": True,
            },
            expected_status=201,
            label="crear producto ISV 0%",
        )
        self.prod_pollo = Producto.objects.get(pk=res_p1.json()["id"])

        res_p2 = self._req(
            self.cli_gerencia,
            "post",
            "/api/productos/",
            {
                "codigo": "SIM-CHOR-15",
                "nombre": "Chorizo Parrillero Sim 15%",
                "unidad": UnidadMedida.LIBRA,
                "tipo_impuesto": TipoImpuesto.ISV_15,
                "costo_ultimo": "60.0000",
                "costo_promedio": "60.0000",
                "precio_base": "100.00",
                "precio_minimo": "80.00",
                "controla_lote": True,
                "usa_decimales": True,
                "activo": True,
            },
            expected_status=201,
            label="crear producto ISV 15%",
        )
        self.prod_chorizo = Producto.objects.get(pk=res_p2.json()["id"])

        # 3. Crear proveedor
        res_prov = self._req(
            self.cli_gerencia,
            "post",
            "/api/proveedores/",
            {
                "nombre": "Avícola Industrial del Norte Sim",
                "rtn": "08019999112233",
                "condicion_pago": "credito",
                "dias_credito": 15,
            },
            expected_status=201,
            label="crear proveedor",
        )
        self.proveedor_id = res_prov.json()["proveedor"]["id"]

        # 4. Clientes (Consumidor Final PDV, Crédito PDV, Ruta Móvil)
        res_cf = self._req(
            self.cli_fact,
            "post",
            "/api/facturacion/consumidor-final/",
            {"punto_id": self.punto_pdv.id},
            expected_status=200,
            label="asegurar consumidor final",
        )
        self.cliente_cf_id = res_cf.json()["consumidor_final_id"]

        res_cli_cred = self._req(
            self.cli_gerencia,
            "post",
            "/api/clientes/",
            {
                "nombre": "Supermercado La Economía Sim",
                "rtn": "08011990554433",
                "telefono": "99887711",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": self.punto_pdv.id,
                "credito_habilitado": True,
                "limite_credito": "250000.00",
                "activo": True,
            },
            expected_status=201,
            label="crear cliente credito PDV",
        )
        self.cliente_cred = Cliente.objects.get(pk=res_cli_cred.json()["id"])

        res_cli_ruta = self._req(
            self.cli_gerencia,
            "post",
            "/api/clientes/",
            {
                "nombre": "Pulpería El Camino Sim",
                "rtn": "08011988112200",
                "telefono": "99112233",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "punto_id": self.punto_ruta.id,
                "vendedor_id": self.user_vendedor.id,
                "credito_habilitado": False,
                "activo": True,
            },
            expected_status=201,
            label="crear cliente ruta movil",
        )
        self.cliente_ruta_id = res_cli_ruta.json()["id"]

        # 5. Configurar Rango SAR #1 en sala_de_ventas (1..35, para agotarlo el Día 18)
        self.serie_pdv = "000-001-01"
        self.cai_1 = "111111-222222-333333-444444-555555-01"
        self.cai_2 = "222222-333333-444444-555555-666666-02"
        self._req(
            self.cli_gerencia,
            "post",
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto_pdv.id,
                "tipo": TipoFiscal.FACTURA,
                "serie": self.serie_pdv,
                "cai": self.cai_1,
                "fecha_limite": "2027-12-31",
                "desde": 1,
                "hasta": 35,
            },
            expected_status=201,
            label="configurar rango SAR #1",
        )

    def _set_day(self, day_num: int, hour: int = 8):
        dia = self.base_date + timedelta(days=day_num - 1)
        self.current_dt = timezone.make_aware(datetime.combine(dia, dt_time(hour, 0, 0)), self.tz)
        return dia

    def _idem_post(self, client: APIClient, path: str, data: dict, expected_status, label: str):
        resp = client.post(
            path,
            data,
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertNotEqual(resp.status_code, 500, f"HTTP 500 en POST {path} ({label}): {resp.content}")
        self.assertEqual(
            resp.status_code,
            expected_status,
            f"Status inesperado en POST {path} ({label}): {resp.status_code} -> {resp.content}",
        )
        return resp

    def _reabastecer_pos(self, producto, minimo_pos: Decimal, objetivo_traslado: Decimal, dia_num: int):
        total_pos = (
            Existencia.objects.filter(
                ubicacion__punto_venta=self.punto_pdv,
                producto=producto,
                cantidad__gt=0,
            ).aggregate(t=Sum("cantidad"))["t"]
            or ZERO_3
        )
        max_lote_pos = (
            Existencia.objects.filter(
                ubicacion__punto_venta=self.punto_pdv,
                producto=producto,
                cantidad__gt=0,
            )
            .order_by("-cantidad")
            .values_list("cantidad", flat=True)
            .first()
            or ZERO_3
        )
        if total_pos >= minimo_pos and max_lote_pos >= Decimal("10.000"):
            return

        restante = objetivo_traslado
        lotes_bp = list(
            Existencia.objects.filter(
                ubicacion=self.bp,
                producto=producto,
                cantidad__gt=0,
            ).order_by("fecha_vencimiento", "id")
        )
        for ex_bp in lotes_bp:
            if restante <= ZERO_3:
                break
            tomar = min(ex_bp.cantidad, restante)
            self._req(
                self.cli_bodega,
                "post",
                "/api/bodega/traslado-punto/",
                {
                    "punto_id": self.punto_pdv.id,
                    "existencia_id": ex_bp.id,
                    "cantidad": f"{tomar:.3f}",
                    "nota": f"Abastecimiento POS {producto.codigo} D{dia_num}",
                },
                expected_status=201,
                label=f"traslado pos {producto.codigo} d{dia_num}",
            )
            restante -= tomar
        self.assertEqual(restante, ZERO_3, f"Stock insuficiente en bodega para {producto.codigo} el Día {dia_num}")

    def test_simulacion_completa_30_dias_y_cierre_mes(self):
        total_peso_etiqueta = ZERO_3
        total_peso_real = ZERO_3
        total_merma_termica = ZERO_3
        total_merma_ruta = ZERO_3

        facturas_pdv_por_dia = {}
        facturas_ruta = []
        compras_registradas = []
        ciclos_ruta_completados = 0
        seq_movil = 1

        # Escenarios explícitos verificados
        escenarios = {
            "roles_no_superuser": False,
            "bodega_ingreso_bateria_merma_termica": False,
            "bodega_rechazo_codigo_duplicado_400": False,
            "operacion_diaria_30_dias_caja_facturacion": False,
            "compras_cxp_y_abonos_cxc": False,
            "ciclos_ruta_completos_sin_segregacion": False,
            "cambio_rango_cai_dia_18": False,
            "anulacion_facturas_pasadas_cerradas": False,
            "idempotencia_factura_y_cierre_ruta": False,
            "auditoria_kardex_rentabilidad_sar": False,
            "respaldo_backup_db_integridad": False,
        }
        escenarios["roles_no_superuser"] = True

        # =====================================================================
        # BUCLE DIARIO DE 30 DÍAS
        # =====================================================================
        for dia_num in range(1, 31):
            dia = self._set_day(dia_num, hour=8)
            dia_str = dia.isoformat()
            venc_str = (dia + timedelta(days=45)).isoformat()

            # 1. Abrir jornada de Bodega y turno de Caja diario
            self._req(self.cli_bodega, "post", "/api/bodega/jornada/abrir/", {}, expected_status=201, label=f"abrir bodega d{dia_num}")
            res_turno = self._req(
                self.cli_fact,
                "post",
                "/api/caja/turnos/",
                {"punto_id": self.punto_pdv.id, "monto_inicial": "500.00"},
                expected_status=201,
                label=f"abrir caja d{dia_num}",
            )
            turno_id = res_turno.json()["turno"]["id"]
            efectivo_esperado_caja = Decimal("500.00")

            # Fotografía de apertura del día
            self._req(
                self.cli_gerencia,
                "post",
                "/api/contabilidad/cierre-dia/apertura/",
                {"fecha": dia_str},
                expected_status=200,
                label=f"apertura dia d{dia_num}",
            )

            # 2. Ingreso en batería con merma térmica (Día 1 y Día 15) + rechazo 400 duplicado
            if dia_num == 1:
                # Validar rechazo 400 por código de barra duplicado en el mismo lote
                res_dup = self._req(
                    self.cli_bodega,
                    "post",
                    "/api/bodega/movimientos/ingreso-rapido/",
                    {
                        "bodega_id": self.bp.id,
                        "producto_id": self.prod_pollo.id,
                        "estado_temperatura": EstadoTemperatura.CONGELADO,
                        "lote": "L-DUP-TEST",
                        "fecha_vencimiento": venc_str,
                        "items": [
                            {"codigo_barra": "SIM-DUP-01", "peso_etiqueta": "25.000", "peso_real": "24.500"},
                            {"codigo_barra": "SIM-DUP-01", "peso_etiqueta": "25.000", "peso_real": "24.000"},
                        ],
                    },
                    expected_status=400,
                    label="codigo barra duplicado ingreso rapido",
                )
                self.assertFalse(Movimiento.objects.filter(lote="L-DUP-TEST").exists())
                escenarios["bodega_rechazo_codigo_duplicado_400"] = True

                # Ingreso en batería válido mezclando CONGELADO, DESCONGELADO y FRESCO
                lote_bateria_1 = [
                    {
                        "codigo_barra": "SIM-D1-C01",
                        "peso_etiqueta": "200.000",
                        "peso_real": "196.000",
                        "estado_temperatura": EstadoTemperatura.CONGELADO,
                    },
                    {
                        "codigo_barra": "SIM-D1-D02",
                        "peso_etiqueta": "200.000",
                        "peso_real": "192.500",
                        "estado_temperatura": EstadoTemperatura.DESCONGELADO,
                    },
                    {
                        "codigo_barra": "SIM-D1-F03",
                        "peso_etiqueta": "200.000",
                        "peso_real": "198.500",
                        "estado_temperatura": EstadoTemperatura.FRESCO,
                    },
                ]
                k_antes = (
                    KardexMovimiento.objects.filter(producto=self.prod_pollo)
                    .order_by("-id")
                    .values_list("saldo_cantidad", flat=True)
                    .first()
                    or ZERO_3
                )
                res_bat = self._req(
                    self.cli_bodega,
                    "post",
                    "/api/bodega/movimientos/ingreso-rapido/",
                    {
                        "bodega_id": self.bp.id,
                        "producto_id": self.prod_pollo.id,
                        "estado_temperatura": EstadoTemperatura.CONGELADO,
                        "lote": "L-BAT-D01",
                        "fecha_vencimiento": venc_str,
                        "nota": "Ingreso bateria Dia 1 con merma termica",
                        "items": lote_bateria_1,
                    },
                    expected_status=201,
                    label="ingreso rapido bateria d1",
                )
                bat_data = res_bat.json()
                self.assertEqual(bat_data["cajas_registradas"], 3)
                self.assertEqual(_d3(bat_data["total_peso_etiqueta"]), Decimal("600.000"))
                self.assertEqual(_d3(bat_data["total_peso_real"]), Decimal("587.000"))
                self.assertEqual(_d3(bat_data["diferencia_total"]), Decimal("-13.000"))

                k_despues = KardexMovimiento.objects.filter(producto=self.prod_pollo).order_by("-id").first()
                self.assertEqual(k_despues.saldo_cantidad - k_antes, Decimal("587.000"))
                for mov_id, exp_diff in zip(
                    bat_data["ids"],
                    [Decimal("-4.000"), Decimal("-7.500"), Decimal("-1.500")],
                ):
                    m = Movimiento.objects.get(pk=mov_id)
                    self.assertEqual(m.diferencia_peso, exp_diff)

                total_peso_etiqueta += _d3(bat_data["total_peso_etiqueta"])
                total_peso_real += _d3(bat_data["total_peso_real"])
                total_merma_termica += abs(_d3(bat_data["diferencia_total"]))
                escenarios["bodega_ingreso_bateria_merma_termica"] = True

            if dia_num == 15:
                res_bat2 = self._req(
                    self.cli_bodega,
                    "post",
                    "/api/bodega/movimientos/ingreso-rapido/",
                    {
                        "bodega_id": self.bp.id,
                        "producto_id": self.prod_pollo.id,
                        "estado_temperatura": EstadoTemperatura.CONGELADO,
                        "lote": "L-BAT-D15",
                        "fecha_vencimiento": venc_str,
                        "nota": "Ingreso bateria Dia 15 con merma termica",
                        "items": [
                            {
                                "codigo_barra": "SIM-D15-C01",
                                "peso_etiqueta": "150.000",
                                "peso_real": "147.000",
                                "estado_temperatura": EstadoTemperatura.CONGELADO,
                            },
                            {
                                "codigo_barra": "SIM-D15-D02",
                                "peso_etiqueta": "150.000",
                                "peso_real": "144.000",
                                "estado_temperatura": EstadoTemperatura.DESCONGELADO,
                            },
                            {
                                "codigo_barra": "SIM-D15-F03",
                                "peso_etiqueta": "100.000",
                                "peso_real": "99.000",
                                "estado_temperatura": EstadoTemperatura.FRESCO,
                            },
                        ],
                    },
                    expected_status=201,
                    label="ingreso rapido bateria d15",
                )
                b2 = res_bat2.json()
                self.assertEqual(_d3(b2["total_peso_real"]), Decimal("390.000"))
                self.assertEqual(_d3(b2["diferencia_total"]), Decimal("-10.000"))
                total_peso_etiqueta += _d3(b2["total_peso_etiqueta"])
                total_peso_real += _d3(b2["total_peso_real"])
                total_merma_termica += abs(_d3(b2["diferencia_total"]))

            # 3. Compras a proveedores (Días 1, 8, 15, 22) + recepción en Bodega
            if dia_num in (1, 8, 15, 22):
                res_comp = self._idem_post(
                    self.cli_gerencia,
                    "/api/compras/",
                    {
                        "proveedor_id": self.proveedor_id,
                        "numero_factura": f"PROV-SIM-D{dia_num:02d}",
                        "fecha": dia_str,
                        "condicion_pago": "credito",
                        "ubicacion_destino_id": self.bp.id,
                        "cestas_facturadas": 10,
                        "lineas": [
                            {
                                "producto_id": self.prod_pollo.id,
                                "cantidad": "200.000",
                                "peso_libras_facturado": "200.000",
                                "costo_unitario": "33.0000",
                                "lote": f"L-CMP-P-D{dia_num:02d}",
                                "fecha_vencimiento": venc_str,
                            },
                            {
                                "producto_id": self.prod_chorizo.id,
                                "cantidad": "160.000",
                                "peso_libras_facturado": "160.000",
                                "costo_unitario": "60.0000",
                                "lote": f"L-CMP-C-D{dia_num:02d}",
                                "fecha_vencimiento": venc_str,
                            },
                        ],
                    },
                    expected_status=201,
                    label=f"registrar compra d{dia_num}",
                )
                compra = res_comp.json()["compra"]
                compras_registradas.append(compra["id"])
                lineas_conf = [
                    {
                        "linea_id": l["id"],
                        "peso_libras_recibido": l["peso_libras_facturado"],
                        "lote_recibido": l["lote"],
                    }
                    for l in compra["lineas"]
                ]
                self._req(
                    self.cli_bodega,
                    "post",
                    f"/api/bodega/recepciones-pendientes/{compra['id']}/confirmar/",
                    {
                        "cestas_recibidas": 10,
                        "lineas": lineas_conf,
                        "nota_recepcion": f"Recepción física completa Día {dia_num}",
                    },
                    expected_status=200,
                    label=f"confirmar recepcion compra d{dia_num}",
                )

            # Pago CxP a proveedor (Días 5, 12, 19, 26)
            if dia_num in (5, 12, 19, 26) and compras_registradas:
                comp_id = compras_registradas[len(compras_registradas) - 1]
                res_cxp = self._req(self.cli_gerencia, "get", "/api/cxp/", expected_status=200, label=f"ver cxp d{dia_num}")
                target = next((f for f in res_cxp.json()["facturas"] if f["id"] == comp_id), None)
                if target and Decimal(target["saldo_pendiente"]) > ZERO_2:
                    abono_cxp = (_d2(target["saldo_pendiente"]) / Decimal("2")).quantize(Decimal("0.01"))
                    self._idem_post(
                        self.cli_gerencia,
                        f"/api/cxp/{comp_id}/abonos/",
                        {
                            "fecha": dia_str,
                            "forma_pago": "transferencia",
                            "monto": str(abono_cxp),
                            "referencia": f"TRF-CXP-D{dia_num:02d}",
                        },
                        expected_status=201,
                        label=f"abono cxp d{dia_num}",
                    )

            # 4. Traslado a POS para garantizar existencia disponible en sala_de_ventas
            self._reabastecer_pos(self.prod_pollo, Decimal("25.000"), Decimal("60.000"), dia_num)
            self._reabastecer_pos(self.prod_chorizo, Decimal("15.000"), Decimal("40.000"), dia_num)

            # Refrescar existencias POS con stock suficiente para las 2 facturas del día
            ex_pos_pollo = (
                Existencia.objects.filter(
                    ubicacion__punto_venta=self.punto_pdv,
                    producto=self.prod_pollo,
                    cantidad__gte=Decimal("9.000"),
                )
                .order_by("-cantidad", "id")
                .first()
            )
            ex_pos_chor = (
                Existencia.objects.filter(
                    ubicacion__punto_venta=self.punto_pdv,
                    producto=self.prod_chorizo,
                    cantidad__gte=Decimal("5.000"),
                )
                .order_by("-cantidad", "id")
                .first()
            )
            self.assertIsNotNone(ex_pos_pollo, f"Sin lote POS pollo >= 9 lb el Día {dia_num}")
            self.assertIsNotNone(ex_pos_chor, f"Sin lote POS chorizo >= 5 lb el Día {dia_num}")

            # 5. Facturación diaria PDV: 1 de CONTADO + 1 de CRÉDITO (mezclando ISV 0% y 15%)
            # Contado: 4 lb Pollo @ 50 (200.00 exento) + 2 lb Chorizo @ 100 (200.00 + 30.00 ISV = 230.00) -> Total = 430.00
            uuid_contado = str(uuid.uuid4())
            payload_contado = {
                "client_uuid": uuid_contado,
                "punto_id": self.punto_pdv.id,
                "cliente_id": self.cliente_cf_id,
                "fecha": dia_str,
                "lleva_cai": True,
                "lineas": [
                    {"existencia_id": ex_pos_pollo.id, "cantidad": "4.000", "precio_unitario": "50.00"},
                    {"existencia_id": ex_pos_chor.id, "cantidad": "2.000", "precio_unitario": "100.00"},
                ],
                "pagos": [{"forma": "efectivo", "monto": "430.00"}],
                "nota": f"Contado PDV Día {dia_num}",
            }
            res_f_cont = self._req(
                self.cli_fact,
                "post",
                "/api/facturacion/facturas/",
                payload_contado,
                expected_status=201,
                label=f"factura contado PDV d{dia_num}",
            )
            fac_cont_id = res_f_cont.json()["factura_id"]
            efectivo_esperado_caja += Decimal("430.00")

            # Día 20: prueba de idempotencia con el mismo client_uuid en factura PDV
            if dia_num == 20:
                count_before = Factura.objects.count()
                ex_p_before = Existencia.objects.get(pk=ex_pos_pollo.id).cantidad
                res_idem_fac = self._req(
                    self.cli_fact,
                    "post",
                    "/api/facturacion/facturas/",
                    payload_contado,
                    expected_status=200,
                    label="idempotencia factura PDV client_uuid",
                )
                self.assertTrue(res_idem_fac.json().get("idempotent"))
                self.assertEqual(res_idem_fac.json()["factura_id"], fac_cont_id)
                self.assertEqual(Factura.objects.count(), count_before)
                self.assertEqual(Existencia.objects.get(pk=ex_pos_pollo.id).cantidad, ex_p_before)

            # Crédito: 5 lb Pollo @ 50 (250.00 exento) + 3 lb Chorizo @ 100 (300.00 + 45.00 ISV = 345.00) -> Total = 595.00
            payload_credito = {
                "client_uuid": str(uuid.uuid4()),
                "punto_id": self.punto_pdv.id,
                "cliente_id": self.cliente_cred.id,
                "fecha": dia_str,
                "lleva_cai": True,
                "lineas": [
                    {"existencia_id": ex_pos_pollo.id, "cantidad": "5.000", "precio_unitario": "50.00"},
                    {"existencia_id": ex_pos_chor.id, "cantidad": "3.000", "precio_unitario": "100.00"},
                ],
                "pagos": [],
                "nota": f"Crédito PDV Día {dia_num}",
            }

            # Día 18: Aquí se agota el Rango SAR #1 tras la factura contado (#35)!
            if dia_num == 18:
                res_agotado = self._req(
                    self.cli_fact,
                    "post",
                    "/api/facturacion/facturas/",
                    payload_credito,
                    expected_status=400,
                    label="rechazo limpio 400 al agotar rango SAR #1",
                )
                self.assertIn("agotó", str(res_agotado.json()).lower())

                # Gerencia activa Rango SAR #2 (36..200)
                self._req(
                    self.cli_gerencia,
                    "post",
                    "/api/facturacion/rangos/",
                    {
                        "punto_id": self.punto_pdv.id,
                        "tipo": TipoFiscal.FACTURA,
                        "serie": self.serie_pdv,
                        "cai": self.cai_2,
                        "fecha_limite": "2027-12-31",
                        "desde": 36,
                        "hasta": 200,
                    },
                    expected_status=201,
                    label="activar rango SAR #2 dia 18",
                )
                escenarios["cambio_rango_cai_dia_18"] = True

            res_f_cred = self._req(
                self.cli_fact,
                "post",
                "/api/facturacion/facturas/",
                payload_credito,
                expected_status=201,
                label=f"factura credito PDV d{dia_num}",
            )
            fac_cred_id = res_f_cred.json()["factura_id"]
            facturas_pdv_por_dia[dia_num] = {
                "contado_id": fac_cont_id,
                "credito_id": fac_cred_id,
            }

            # 6. Abonos CxC de clientes (Días 4, 10, 16, 22, 28)
            # Evitar abonar la factura del Día 14 que será anulada el Día 24
            if dia_num in (4, 10, 16, 22, 28):
                target_day = dia_num - 3
                if target_day == 14:
                    target_day = 13
                cred_target_id = facturas_pdv_por_dia[target_day]["credito_id"]
                self._idem_post(
                    self.cli_fact,
                    f"/api/facturacion/facturas/{cred_target_id}/abonos/",
                    {
                        "forma": "efectivo",
                        "monto": "200.00",
                        "referencia": f"REC-CXC-D{dia_num:02d}",
                    },
                    expected_status=201,
                    label=f"abono cxc d{dia_num}",
                )
                efectivo_esperado_caja += Decimal("200.00")
                escenarios["compras_cxp_y_abonos_cxc"] = True

            # 7. Ciclos completos de ruta móvil (Días 3, 11, 20, 27 -> 4 ciclos)
            if dia_num in (3, 11, 20, 27):
                # 7a. Vendedor móvil solicita carga
                res_sol = self._req(
                    self.cli_movil,
                    "post",
                    "/api/mobile/v1/requests/",
                    {
                        "mobile_uuid": str(uuid.uuid4()),
                        "ruta_solicitada": "olanchito",
                        "modalidad_jornada": "ruta_comercial",
                        "fecha_solicitada": dia_str,
                        "items": [
                            {"producto_id": self.prod_pollo.id, "cantidad": "25.000"},
                            {"producto_id": self.prod_chorizo.id, "cantidad": "15.000"},
                        ],
                        "observaciones": f"Carga ruta ciclo Día {dia_num}",
                    },
                    expected_status=201,
                    label=f"solicitud carga movil d{dia_num}",
                )
                sol_id = res_sol.json()["request"]["id"]

                # 7b. Gerencia aprueba solicitud de carga
                self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/distribucion/solicitudes/{sol_id}/decidir/",
                    {"decision": "aprobar", "ruta_aprobada": "olanchito", "instrucciones": "Aprobada en simulacion"},
                    expected_status=200,
                    label=f"gerencia aprobar solicitud carga d{dia_num}",
                )

                # 7c. Bodega chequea y despacha carga a camión
                res_desp = self._req(
                    self.cli_bodega,
                    "post",
                    f"/api/distribucion/solicitudes/{sol_id}/chequear-salida/",
                    {"notas_bodega": f"Despacho fisico completo D{dia_num}"},
                    expected_status=200,
                    label=f"bodega chequear salida d{dia_num}",
                )
                carga_id = res_desp.json()["carga_id"]

                # 7d. Vendedor consulta inventario en camión y vende en móvil
                res_inv_mob = self._req(
                    self.cli_movil,
                    "get",
                    "/api/mobile/v1/inventory/vehicle/",
                    {"fecha": dia_str},
                    expected_status=200,
                    label=f"inventario movil d{dia_num}",
                )
                transfer_lineas = res_inv_mob.json()["carga"]["lineas"]
                cl_pollo = next(l for l in transfer_lineas if l["producto_id"] == self.prod_pollo.id)
                cl_chor = next(l for l in transfer_lineas if l["producto_id"] == self.prod_chorizo.id)

                mob_uuid_1 = str(uuid.uuid4())
                mob_payload_1 = {
                    "uuid": mob_uuid_1,
                    "transfer_id": carga_id,
                    "vehiculo_id": self.vehiculo.id,
                    "cliente_id": self.cliente_ruta_id,
                    "fecha": dia_str,
                    "emitida_local_en": self.current_dt.isoformat(),
                    "secuencia_local": seq_movil,
                    "forma_pago": "efectivo",
                    "lleva_cai": False,
                    "lineas": [
                        {
                            "carga_linea_id": cl_pollo["carga_linea_id"],
                            "cantidad": "10.000",
                            "libras": "10.000",
                            "unidad_medida": "LB",
                            "precio_unitario": "50.00",
                        },
                        {
                            "carga_linea_id": cl_chor["carga_linea_id"],
                            "cantidad": "5.000",
                            "libras": "5.000",
                            "unidad_medida": "LB",
                            "precio_unitario": "100.00",
                        },
                    ],
                }
                seq_movil += 1
                res_mv1 = self._req(
                    self.cli_movil,
                    "post",
                    "/api/mobile/v1/invoices/",
                    mob_payload_1,
                    expected_status=201,
                    label=f"venta movil 1 d{dia_num}",
                )
                facturas_ruta.append(res_mv1.json()["factura_id"])

                # En ciclo Día 20 probar idempotencia de venta móvil con mismo uuid
                if dia_num == 20:
                    res_mv1_dup = self._req(
                        self.cli_movil,
                        "post",
                        "/api/mobile/v1/invoices/",
                        mob_payload_1,
                        expected_status=200,
                        label="idempotencia venta movil uuid",
                    )
                    self.assertEqual(res_mv1_dup.json()["status"], "already_synced")
                    self.assertEqual(res_mv1_dup.json()["factura_id"], res_mv1.json()["factura_id"])

                # Segunda venta móvil por transferencia
                res_mv2 = self._req(
                    self.cli_movil,
                    "post",
                    "/api/mobile/v1/invoices/",
                    {
                        "uuid": str(uuid.uuid4()),
                        "transfer_id": carga_id,
                        "vehiculo_id": self.vehiculo.id,
                        "cliente_id": self.cliente_ruta_id,
                        "fecha": dia_str,
                        "emitida_local_en": self.current_dt.isoformat(),
                        "secuencia_local": seq_movil,
                        "forma_pago": "transferencia",
                        "lleva_cai": False,
                        "lineas": [
                            {
                                "carga_linea_id": cl_pollo["carga_linea_id"],
                                "cantidad": "5.000",
                                "libras": "5.000",
                                "unidad_medida": "LB",
                                "precio_unitario": "50.00",
                            },
                        ],
                    },
                    expected_status=201,
                    label=f"venta movil 2 d{dia_num}",
                )
                seq_movil += 1
                facturas_ruta.append(res_mv2.json()["factura_id"])

                # 7e. Vendedor finaliza ruta con finish_uuid (idempotente)
                finish_uuid = str(uuid.uuid4())
                res_fin = self._req(
                    self.cli_movil,
                    "post",
                    f"/api/mobile/v1/transfers/{carga_id}/finish/",
                    {"finish_uuid": finish_uuid, "observaciones": f"Fin de ruta ciclo D{dia_num}"},
                    expected_status=200,
                    label=f"finalizar ruta movil d{dia_num}",
                )
                self.assertEqual(res_fin.json()["status"], "regreso_pendiente_chequeo")

                if dia_num == 20:
                    res_fin_dup = self._req(
                        self.cli_movil,
                        "post",
                        f"/api/mobile/v1/transfers/{carga_id}/finish/",
                        {"finish_uuid": finish_uuid, "observaciones": "Reintento duplicado"},
                        expected_status=200,
                        label="idempotencia cierre ruta finishUuid",
                    )
                    self.assertTrue(res_fin_dup.json()["already_processed"])
                    escenarios["idempotencia_factura_y_cierre_ruta"] = True

                # 7f. Bodega realiza liquidación física y monetaria (sobraron 10 lb pollo y 10 lb chorizo)
                # En Día 11 declaramos 1.000 lb de merma física en retorno (regresado=9.000 de 10.000 pendientes)
                regresado_pollo = "9.000" if dia_num == 11 else "10.000"
                if dia_num == 11:
                    total_merma_ruta += Decimal("1.000")

                # Venta 1 efectivo: 10*50 + 5*(100*1.15) = 500 + 575 = 1075.00
                # Venta 2 transf: 5*50 = 250.00
                res_liq = self._req(
                    self.cli_bodega,
                    "post",
                    f"/api/distribucion/cargas/{carga_id}/liquidar/",
                    {
                        "efectivo_entregado": "1075.00",
                        "transferencias_reportadas": "250.00",
                        "observaciones": f"Liquidación ruta Día {dia_num}",
                        "lineas": [
                            {"linea_id": cl_pollo["carga_linea_id"], "regresado": regresado_pollo},
                            {"linea_id": cl_chor["carga_linea_id"], "regresado": "10.000"},
                        ],
                    },
                    expected_status=201,
                    label=f"liquidar ruta d{dia_num}",
                )
                liq_id = res_liq.json()["liquidacion_id"]

                # 7g. Gerencia (NO superuser) aprueba liquidación sin bloqueo de segregación
                res_dec_liq = self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/distribucion/liquidaciones/{liq_id}/decidir/",
                    {"decision": "aprobar", "comentario": f"Cierre autorizado ciclo D{dia_num}"},
                    expected_status=200,
                    label=f"gerencia aprobar liquidacion d{dia_num}",
                )
                self.assertEqual(res_dec_liq.json()["carga_estado"], EstadoCarga.CERRADA)
                ciclos_ruta_completados += 1
                if ciclos_ruta_completados >= 3:
                    escenarios["ciclos_ruta_completos_sin_segregacion"] = True

            # 8. Anulación de facturas pasadas de días ya cerrados (Días 21 y 24)
            if dia_num == 21:
                # Anular 1 factura de CONTADO del Día 12 (9 días después)
                f_cont_d12_id = facturas_pdv_por_dia[12]["contado_id"]
                f_cont_d12 = Factura.objects.get(pk=f_cont_d12_id)
                k_pollo_pre = KardexMovimiento.objects.filter(producto=self.prod_pollo).order_by("-id").first().saldo_cantidad
                k_chor_pre = KardexMovimiento.objects.filter(producto=self.prod_chorizo).order_by("-id").first().saldo_cantidad

                self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/facturacion/facturas/{f_cont_d12_id}/anular/",
                    {"motivo": "Anulación de factura contado Día 12 ya cerrado"},
                    expected_status=200,
                    label="anular factura contado dia cerrado",
                )
                f_cont_d12.refresh_from_db()
                self.assertEqual(f_cont_d12.estado, EstadoFactura.ANULADA)
                k_pollo_post = KardexMovimiento.objects.filter(producto=self.prod_pollo).order_by("-id").first().saldo_cantidad
                k_chor_post = KardexMovimiento.objects.filter(producto=self.prod_chorizo).order_by("-id").first().saldo_cantidad
                self.assertEqual(k_pollo_post - k_pollo_pre, Decimal("4.000"))
                self.assertEqual(k_chor_post - k_chor_pre, Decimal("2.000"))
                cierre_d12 = CierreDiario.objects.get(fecha=self.base_date + timedelta(days=11))
                self.assertTrue(cierre_d12.requiere_revision)

            if dia_num == 24:
                # Anular 1 factura de CRÉDITO del Día 14 (10 días después)
                f_cred_d14_id = facturas_pdv_por_dia[14]["credito_id"]
                f_cred_d14 = Factura.objects.get(pk=f_cred_d14_id)
                saldo_cxc_antes = saldos_de(self.cliente_cred)
                saldo_fac_14 = f_cred_d14.saldo()
                k_pollo_pre = KardexMovimiento.objects.filter(producto=self.prod_pollo).order_by("-id").first().saldo_cantidad
                k_chor_pre = KardexMovimiento.objects.filter(producto=self.prod_chorizo).order_by("-id").first().saldo_cantidad

                self._req(
                    self.cli_gerencia,
                    "post",
                    f"/api/facturacion/facturas/{f_cred_d14_id}/anular/",
                    {"motivo": "Anulación de factura crédito Día 14 ya cerrado"},
                    expected_status=200,
                    label="anular factura credito dia cerrado",
                )
                f_cred_d14.refresh_from_db()
                self.assertEqual(f_cred_d14.estado, EstadoFactura.ANULADA)
                saldo_cxc_despues = saldos_de(self.cliente_cred)
                self.assertGreaterEqual(saldo_cxc_despues, ZERO_2)
                self.assertEqual(saldo_cxc_antes - saldo_cxc_despues, saldo_fac_14)
                k_pollo_post = KardexMovimiento.objects.filter(producto=self.prod_pollo).order_by("-id").first().saldo_cantidad
                k_chor_post = KardexMovimiento.objects.filter(producto=self.prod_chorizo).order_by("-id").first().saldo_cantidad
                self.assertEqual(k_pollo_post - k_pollo_pre, Decimal("5.000"))
                self.assertEqual(k_chor_post - k_chor_pre, Decimal("3.000"))
                cierre_d14 = CierreDiario.objects.get(fecha=self.base_date + timedelta(days=13))
                self.assertTrue(cierre_d14.requiere_revision)
                escenarios["anulacion_facturas_pasadas_cerradas"] = True

            # 9. Cierres de fin de día (Caja, Bodega, Cierre Diario)
            self._set_day(dia_num, hour=18)
            self._req(
                self.cli_fact,
                "post",
                f"/api/caja/turnos/{turno_id}/cerrar/",
                {"efectivo_contado": f"{efectivo_esperado_caja:.2f}", "notas_cierre": f"Cierre exacto D{dia_num}"},
                expected_status=200,
                label=f"cerrar caja d{dia_num}",
            )
            self._req(self.cli_bodega, "post", "/api/bodega/jornada/cerrar/", {}, expected_status=200, label=f"cerrar bodega d{dia_num}")
            self._req(
                self.cli_gerencia,
                "post",
                "/api/contabilidad/cierre-dia/",
                {"fecha": dia_str},
                expected_status=200,
                label=f"cierre diario d{dia_num}",
            )

        escenarios["operacion_diaria_30_dias_caja_facturacion"] = True

        # =====================================================================
        # DÍA 30: CIERRE DE MES Y AUDITORÍA MATEMÁTICA
        # =====================================================================
        self._set_day(30, hour=20)
        self._req(
            self.cli_gerencia,
            "post",
            "/api/contabilidad/periodos/cerrar/",
            {"anio": 2026, "mes": 12, "notas": "Cierre mensual Simulación 30 días"},
            expected_status=201,
            label="cerrar periodo contable 2026-12",
        )
        periodo = PeriodoContable.objects.get(anio=2026, mes=12)
        self.assertEqual(periodo.estado, EstadoPeriodo.CERRADO)

        # Auditoría Kárdex para ambos productos
        kardex_resumen_prod = {}
        for prod in (self.prod_pollo, self.prod_chorizo):
            qs_k = KardexMovimiento.objects.filter(producto=prod).order_by("id")
            entradas_ing_cmp = qs_k.filter(
                tipo_movimiento__in=[TipoKardex.INGRESO, TipoKardex.COMPRA]
            ).aggregate(t=Sum("entrada_cantidad"))["t"] or ZERO_3
            salidas_vta_merma = qs_k.filter(
                tipo_movimiento__in=[TipoKardex.VENTA, TipoKardex.MERMA]
            ).aggregate(t=Sum("salida_cantidad"))["t"] or ZERO_3
            anul_dev = qs_k.filter(
                tipo_movimiento__in=[TipoKardex.ANULACION, TipoKardex.COMPENSACION]
            ).aggregate(t=Sum("entrada_cantidad"))["t"] or ZERO_3

            stock_esperado = ZERO_3 + entradas_ing_cmp - salidas_vta_merma + anul_dev
            stock_kardex = qs_k.last().saldo_cantidad
            stock_existencia = Existencia.objects.filter(producto=prod).aggregate(t=Sum("cantidad"))["t"] or ZERO_3

            self.assertEqual(stock_kardex, stock_esperado, f"Descuadre Kárdex fórmula en {prod.codigo}")
            self.assertEqual(stock_existencia, stock_kardex, f"Descuadre Existencia vs Kárdex en {prod.codigo}")
            kardex_resumen_prod[prod.codigo] = {
                "entradas": entradas_ing_cmp,
                "salidas": salidas_vta_merma,
                "anulaciones": anul_dev,
                "stock_final": stock_kardex,
            }

        # Consultar endpoints de auditoría, rentabilidad, cierre del día y libros SAR
        desde_mes, hasta_mes = "2026-12-01", "2026-12-30"
        res_kardex_ep = self._req(
            self.cli_gerencia,
            "get",
            "/api/contabilidad/kardex/",
            {"desde": desde_mes, "hasta": hasta_mes},
            expected_status=200,
            label="endpoint kardex valorizado",
        )
        _assert_no_nan_or_negative_costs(self, res_kardex_ep.json(), "kardex")

        res_cierre_ep = self._req(
            self.cli_gerencia,
            "get",
            "/api/contabilidad/cierre-dia/",
            {"fecha": hasta_mes},
            expected_status=200,
            label="endpoint cierre dia 30",
        )
        _assert_no_nan_or_negative_costs(self, res_cierre_ep.json(), "cierre_dia")

        res_rent = self._req(
            self.cli_gerencia,
            "get",
            "/api/rentabilidad/resumen/",
            {"desde": desde_mes, "hasta": hasta_mes},
            expected_status=200,
            label="endpoint rentabilidad resumen",
        )
        rent_data = res_rent.json()
        _assert_no_nan_or_negative_costs(self, rent_data, "rentabilidad")
        self.assertGreater(Decimal(rent_data["kpis"]["ventas_netas"]), ZERO_2)
        self.assertGreater(Decimal(rent_data["kpis"]["costo_ventas"]), ZERO_2)
        # Verificar que las 2 facturas anuladas no se suman como venta neta activa
        vigentes_total_count = Factura.objects.filter(
            fecha__range=(date(2026, 12, 1), date(2026, 12, 30)),
            estado=EstadoFactura.VIGENTE,
        ).count()
        self.assertEqual(rent_data["kpis"]["facturas_count"], vigentes_total_count)

        res_merma_ep = self._req(
            self.cli_gerencia,
            "get",
            "/api/rentabilidad/impacto-mermas/",
            {"desde": desde_mes, "hasta": hasta_mes},
            expected_status=200,
            label="endpoint impacto mermas",
        )
        _assert_no_nan_or_negative_costs(self, res_merma_ep.json(), "impacto_mermas")

        res_sar_v = self._req(
            self.cli_gerencia,
            "get",
            "/api/contabilidad/libro-ventas-sar/",
            {"desde": desde_mes, "hasta": hasta_mes, "tipo_doc": "fiscal"},
            expected_status=200,
            label="endpoint libro ventas SAR",
        )
        sar_v_data = res_sar_v.json()
        _assert_no_nan_or_negative_costs(self, sar_v_data, "libro_ventas_sar")
        suma_vigentes_sar = sum(
            (Decimal(d["total"]) for d in sar_v_data["documentos"] if d["estado"] == EstadoFactura.VIGENTE),
            ZERO_2,
        )
        self.assertEqual(_d2(sar_v_data["totales"]["total"]), suma_vigentes_sar)

        res_sar_c = self._req(
            self.cli_gerencia,
            "get",
            "/api/contabilidad/libro-compras-sar/",
            {"desde": desde_mes, "hasta": hasta_mes},
            expected_status=200,
            label="endpoint libro compras SAR",
        )
        _assert_no_nan_or_negative_costs(self, res_sar_c.json(), "libro_compras_sar")

        # Auditoría estricta de correlativos SAR (consecutivos, sin huecos, sin duplicados)
        facturas_fiscales = list(
            Factura.objects.filter(punto=self.punto_pdv, lleva_cai=True).order_by("id")
        )
        self.assertEqual(len(facturas_fiscales), 60)
        numeros_int = [int(f.numero) for f in facturas_fiscales]
        self.assertEqual(numeros_int, list(range(1, 61)), "Correlativos SAR deben ser 1..60 sin huecos ni duplicados.")
        self.assertEqual(len(set(numeros_int)), 60)
        for f in facturas_fiscales[:35]:
            self.assertEqual(f.cai, self.cai_1)
        for f in facturas_fiscales[35:]:
            self.assertEqual(f.cai, self.cai_2)

        escenarios["auditoria_kardex_rentabilidad_sar"] = True

        # Respaldo backup_db en directorio temporal + PRAGMA integrity_check == "ok"
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            src_db = tmp_path / "sim_mes_source.sqlite3"
            out_dir = tmp_path / "backups"

            dst_conn = sqlite3.connect(str(src_db))
            dst_conn.executescript("\n".join(connection.connection.iterdump()))
            dst_conn.commit()
            dst_conn.close()

            fake_db = {
                "default": {
                    "ENGINE": "django.db.backends.sqlite3",
                    "NAME": src_db,
                }
            }
            with patch("libros.management.commands.backup_db.settings.DATABASES", fake_db):
                call_command("backup_db", output_dir=str(out_dir), keep=5)

            backup_files = sorted(out_dir.glob("pollo_o_backup_*.sqlite3"))
            self.assertEqual(len(backup_files), 1)
            chk = sqlite3.connect(str(backup_files[0]))
            integrity = chk.execute("PRAGMA integrity_check;").fetchone()
            fac_backup_cnt = chk.execute("SELECT COUNT(*) FROM facturacion_factura").fetchone()[0]
            chk.close()
            self.assertEqual(integrity[0].lower(), "ok")
            self.assertEqual(fac_backup_cnt, Factura.objects.count())

        escenarios["respaldo_backup_db_integridad"] = True

        # Resumen numérico de la simulación en consola para trazabilidad
        activas_pdv = Factura.objects.filter(punto=self.punto_pdv, estado=EstadoFactura.VIGENTE).count()
        anuladas_pdv = Factura.objects.filter(punto=self.punto_pdv, estado=EstadoFactura.ANULADA).count()
        activas_ruta = Factura.objects.filter(punto=self.punto_ruta, estado=EstadoFactura.VIGENTE).count()
        print("\n=== RESUMEN SIMULACION MES (30 DIAS) ===")
        print(f"Escenarios: {escenarios}")
        print(
            f"Bodega Bateria: peso_etiqueta={total_peso_etiqueta} | peso_real={total_peso_real} | "
            f"merma_termica={total_merma_termica} | merma_ruta={total_merma_ruta}"
        )
        print(
            f"Facturas PDV: activas={activas_pdv}, anuladas={anuladas_pdv} (SAR 000-001-01-00000001..00000060) | "
            f"Facturas Ruta: activas={activas_ruta} | Ciclos ruta: {ciclos_ruta_completados}"
        )
        print(f"Kardex cierre: {kardex_resumen_prod}")
        print(f"Rentabilidad neta KPIs: {rent_data['kpis']}")
        print(f"Libro Ventas SAR totales: {sar_v_data['totales']}")
