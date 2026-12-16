import io
from datetime import date
from decimal import Decimal

import openpyxl
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from bodega.models import Compra, CondicionCompra, EstadoCompra, PagoProveedor
from bodega.services import asegurar_tres_bodegas, ubicacion_cuarto_frio
from clientes.models import Cliente, PuntoVenta
from facturacion.models import (
    BancoHonduras,
    CategoriaGastoCajaChica,
    CondicionDocumento,
    EgresoCajaChica,
    EstadoFactura,
    ExtractoBancario,
    Factura,
    FondoCajaChica,
    FormaPago,
    LineaExtractoBancario,
    Pago,
    ReposicionCajaChica,
)
from libros.models import CondicionProveedor, CuentaContable, PartidaContable, Proveedor
from libros.motor_contable import seed_catalogo_y_reglas

User = get_user_model()


class Modulo11TesoreriaTests(TestCase):
    def setUp(self):
        call_command("seed_roles")
        seed_catalogo_y_reglas()

        self.role_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        self.role_caja = Role.objects.get(code=RoleCode.FACTURACION)

        self.gerente_1 = User.objects.create_user(
            username="ger_tes_1",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.gerente_2 = User.objects.create_user(
            username="ger_tes_2",
            password="pass1234",
            role=self.role_gerencia,
        )
        self.cajero = User.objects.create_user(
            username="cajero_tes_1",
            password="pass1234",
            role=self.role_caja,
        )

    def _client_as(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_caja_chica_egresos_validacion_y_reposicion_con_asiento_balanceado(self):
        c_ger1 = self._client_as(self.gerente_1)
        c_ger2 = self._client_as(self.gerente_2)
        c_caj = self._client_as(self.cajero)

        # 1. Crear FondoCajaChica con L 2,000.00
        res_fondo = c_ger1.post(
            "/api/caja/caja-chica/fondos/",
            {
                "nombre": "Caja Chica Administración",
                "responsable_id": self.cajero.id,
                "monto_fijo": "2000.00",
            },
            format="json",
        )
        self.assertEqual(res_fondo.status_code, 201, res_fondo.data)
        fondo_id = res_fondo.data["id"]
        self.assertEqual(res_fondo.data["saldo_actual"], "2000.00")

        # 2. Registrar dos egresos de categorías distintas
        r1 = c_caj.post(
            "/api/caja/caja-chica/egresos/",
            {
                "fondo_id": fondo_id,
                "fecha": "2026-12-10",
                "concepto": "Gasolina moto mensajería",
                "monto": "450.00",
                "comprobante_ref": "FAC-GAS-01",
                "categoria_gasto": CategoriaGastoCajaChica.COMBUSTIBLE,
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 201, r1.data)
        self.assertEqual(r1.data["fondo"]["saldo_actual"], "1550.00")

        r2 = c_caj.post(
            "/api/caja/caja-chica/egresos/",
            {
                "fondo_id": fondo_id,
                "fecha": "2026-12-11",
                "concepto": "Resma de papel y lapiceros",
                "monto": "300.00",
                "comprobante_ref": "FAC-PAP-02",
                "categoria_gasto": CategoriaGastoCajaChica.PAPELERIA,
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 201, r2.data)
        self.assertEqual(r2.data["fondo"]["saldo_actual"], "1250.00")

        # 3. Validar que no se puede registrar egreso mayor al saldo_actual (1250.00)
        r_exceso = c_caj.post(
            "/api/caja/caja-chica/egresos/",
            {
                "fondo_id": fondo_id,
                "fecha": "2026-12-12",
                "concepto": "Gasto excesivo",
                "monto": "1300.00",
                "categoria_gasto": CategoriaGastoCajaChica.OTROS,
            },
            format="json",
        )
        self.assertEqual(r_exceso.status_code, 400)

        # 4. Solicitar reposición por el cajero desde Banco Atlántida
        res_sol = c_caj.post(
            "/api/caja/caja-chica/reposiciones/",
            {
                "fondo_id": fondo_id,
                "fecha": "2026-12-12",
                "banco_origen": BancoHonduras.ATLANTIDA,
                "observacion": "Reposición semanal",
            },
            format="json",
        )
        self.assertEqual(res_sol.status_code, 201, res_sol.data)
        rep_id = res_sol.data["id"]
        self.assertEqual(res_sol.data["monto_repuesto"], "750.00")

        # 5. Anti auto-aprobación: cajero no puede aprobar (permiso) y si gerente_1 solicita otra no puede aprobarla él mismo
        res_auto_caj = c_caj.post(f"/api/caja/caja-chica/reposiciones/{rep_id}/aprobar/", {}, format="json")
        self.assertEqual(res_auto_caj.status_code, 403)

        # Gerente 2 aprueba y ejecuta la reposición
        res_aprob = c_ger2.post(f"/api/caja/caja-chica/reposiciones/{rep_id}/aprobar/", {}, format="json")
        self.assertEqual(res_aprob.status_code, 200, res_aprob.data)
        self.assertEqual(res_aprob.data["fondo"]["saldo_actual"], "2000.00")
        self.assertEqual(res_aprob.data["total_debe"], "750.00")
        self.assertEqual(res_aprob.data["total_haber"], "750.00")

        fondo = FondoCajaChica.objects.get(pk=fondo_id)
        self.assertEqual(fondo.saldo_actual, Decimal("2000.00"))
        self.assertFalse(EgresoCajaChica.objects.filter(fondo=fondo, repuesto=False).exists())

        rep = ReposicionCajaChica.objects.get(pk=rep_id)
        self.assertIsNotNone(rep.partida_contable)
        partida = PartidaContable.objects.prefetch_related("lineas__cuenta").get(pk=rep.partida_contable_id)
        self.assertEqual(partida.total_debe, Decimal("750.00"))
        self.assertEqual(partida.total_haber, Decimal("750.00"))
        codigos_debe = {l.cuenta.codigo: l.debe for l in partida.lineas.all() if l.debe > 0}
        codigos_haber = {l.cuenta.codigo: l.haber for l in partida.lineas.all() if l.haber > 0}
        self.assertEqual(codigos_debe.get("6102.02"), Decimal("450.00"))
        self.assertEqual(codigos_debe.get("6102.03"), Decimal("300.00"))
        self.assertEqual(codigos_haber.get("1102.01"), Decimal("750.00"))

        # 6. Anti auto-aprobación directa entre gerentes
        c_ger1.post(
            "/api/caja/caja-chica/egresos/",
            {
                "fondo_id": fondo_id,
                "fecha": "2026-12-13",
                "concepto": "Compra limpieza",
                "monto": "100.00",
                "categoria_gasto": CategoriaGastoCajaChica.LIMPIEZA,
            },
            format="json",
        )
        res_sol2 = c_ger1.post(
            "/api/caja/caja-chica/reposiciones/",
            {"fondo_id": fondo_id, "banco_origen": ""},
            format="json",
        )
        self.assertEqual(res_sol2.status_code, 201)
        rep2_id = res_sol2.data["id"]
        res_auto_ger1 = c_ger1.post(f"/api/caja/caja-chica/reposiciones/{rep2_id}/aprobar/", {}, format="json")
        self.assertEqual(res_auto_ger1.status_code, 403)

    def test_conciliacion_bancaria_excel_auto_cruce_transito_y_cierre(self):
        c_ger = self._client_as(self.gerente_1)

        punto = PuntoVenta.objects.create(code="pdv_conc_1", name="PDV Conciliación", activo=True)
        cliente = Cliente.objects.create(codigo="CLI-CONC-1", nombre="Supermercado Olanchito", punto=punto, activo=True)
        factura = Factura.objects.create(
            punto=punto,
            cliente=cliente,
            fecha=date(2026, 12, 5),
            estado=EstadoFactura.VIGENTE,
            condicion=CondicionDocumento.CONTADO,
        )
        pago_cli = Pago.objects.create(
            factura=factura,
            forma=FormaPago.TRANSFERENCIA,
            banco=BancoHonduras.BAC,
            monto=Decimal("1500.00"),
            referencia="TRF-9988",
            creado_por=self.cajero,
        )
        Pago.objects.filter(pk=pago_cli.pk).update(creado_en="2026-12-05T10:00:00Z")

        # Pago en libros que NO está en el extracto (quedará en tránsito en libros)
        pago_transito = Pago.objects.create(
            factura=factura,
            forma=FormaPago.DEPOSITO,
            banco=BancoHonduras.BAC,
            monto=Decimal("400.00"),
            referencia="DEP-TRANSITO",
            creado_por=self.cajero,
        )
        Pago.objects.filter(pk=pago_transito.pk).update(creado_en="2026-12-15T10:00:00Z")

        prov = Proveedor.objects.create(
            nombre="Avícola Central",
            condicion_pago=CondicionProveedor.CREDITO,
            activo=True,
        )
        asegurar_tres_bodegas()
        compra = Compra.objects.create(
            proveedor=prov,
            fecha=date(2026, 12, 6),
            numero_factura="001-001-01-00012345",
            condicion_pago=CondicionCompra.CREDITO,
            ubicacion_destino=ubicacion_cuarto_frio(),
            estado=EstadoCompra.CONFIRMADA,
            total=Decimal("800.00"),
        )
        pago_prov = PagoProveedor.objects.create(
            compra=compra,
            fecha=date(2026, 12, 7),
            forma_pago="transferencia",
            banco=BancoHonduras.BAC,
            monto=Decimal("800.00"),
            referencia="PP-5544",
            creado_por=self.gerente_1,
        )

        # Generar archivo Excel (.xlsx) en memoria con 3 movimientos:
        # 1) Crédito +1500.00 (cruza con pago_cli)
        # 2) Débito -800.00 (cruza con pago_prov)
        # 3) Débito -50.00 (comisión bancaria: conciliación manual)
        # Saldo inicial = 1000.00 -> Saldo final = 1000 + 1500 - 800 - 50 = 1650.00
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Fecha", "Descripción", "Referencia", "Débito", "Crédito"])
        ws.append(["2026-12-05", "Transferencia recibida cliente", "TRF-9988", "", "1500.00"])
        ws.append(["2026-12-07", "Pago proveedor Avícola", "PP-5544", "800.00", ""])
        ws.append(["2026-12-10", "Comisión mantenimiento cuenta", "COM-12", "50.00", ""])
        buf = io.BytesIO()
        wb.save(buf)
        xlsx_bytes = buf.getvalue()

        # Previsualizar archivo
        res_prev = c_ger.post(
            "/api/caja/conciliacion/previsualizar/",
            {
                "file": SimpleUploadedFile(
                    "estado_bac.xlsx",
                    xlsx_bytes,
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            format="multipart",
        )
        self.assertEqual(res_prev.status_code, 200, res_prev.data)
        self.assertEqual(res_prev.data["total_rows"], 3)
        self.assertEqual(res_prev.data["sugerencia_mapeo"]["col_fecha"], 0)

        # Importar extracto
        res_imp = c_ger.post(
            "/api/caja/conciliacion/extractos/",
            {
                "banco": BancoHonduras.BAC,
                "periodo_mes": "12",
                "periodo_anio": "2026",
                "saldo_inicial_banco": "1000.00",
                "saldo_final_banco": "1650.00",
                "col_fecha": "0",
                "col_descripcion": "1",
                "col_referencia": "2",
                "col_debito": "3",
                "col_credito": "4",
                "file": SimpleUploadedFile(
                    "estado_bac.xlsx",
                    xlsx_bytes,
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
            format="multipart",
        )
        self.assertEqual(res_imp.status_code, 201, res_imp.data)
        ext_id = res_imp.data["id"]
        self.assertEqual(res_imp.data["resumen"]["total_lineas"], 3)
        self.assertEqual(res_imp.data["resumen"]["en_transito_libros_count"], 3)

        # Auto-conciliar sugerencias (debe cruzar 2: pago_cli y pago_prov)
        res_auto = c_ger.post(f"/api/caja/conciliacion/extractos/{ext_id}/auto-conciliar/", {}, format="json")
        self.assertEqual(res_auto.status_code, 200, res_auto.data)
        self.assertEqual(res_auto.data["conciliadas_auto"], 2)

        pago_cli.refresh_from_db()
        pago_prov.refresh_from_db()
        self.assertEqual(pago_cli.estado_conciliacion, "conciliado")
        self.assertEqual(pago_prov.estado_conciliacion, "conciliado")

        # Verificar partida en tránsito en libros (pago_transito por 400.00) y 1 línea pendiente en banco (50.00)
        det = res_auto.data["extracto"]
        self.assertEqual(det["resumen"]["en_transito_libros_count"], 1)
        self.assertEqual(det["resumen"]["en_transito_banco_count"], 1)
        self.assertEqual(det["en_transito_libros"][0]["pago_id"], pago_transito.id)

        # Intentar cerrar con 1 línea pendiente debe fallar (400)
        res_cerrar_fail = c_ger.post(f"/api/caja/conciliacion/extractos/{ext_id}/cerrar/", {}, format="json")
        self.assertEqual(res_cerrar_fail.status_code, 400)

        # Conciliar manualmente la comisión bancaria de L 50.00
        linea_com_id = det["en_transito_banco"][0]["id"]
        res_man = c_ger.post(
            f"/api/caja/conciliacion/lineas/{linea_com_id}/conciliar/",
            {"accion": "conciliar", "nota_conciliacion": "Comisión bancaria verificada"},
            format="json",
        )
        self.assertEqual(res_man.status_code, 200, res_man.data)
        self.assertEqual(res_man.data["resumen"]["diferencia_conciliacion"], "0.00")
        self.assertTrue(res_man.data["resumen"]["puede_cerrar"])

        # Cerrar conciliación
        res_cerrar_ok = c_ger.post(f"/api/caja/conciliacion/extractos/{ext_id}/cerrar/", {}, format="json")
        self.assertEqual(res_cerrar_ok.status_code, 200, res_cerrar_ok.data)
        self.assertEqual(res_cerrar_ok.data["estado"], "conciliado")
        self.assertEqual(res_cerrar_ok.data["resumen"]["diferencia_conciliacion"], "0.00")

    def test_blindaje_transaccional_no_delete(self):
        fondo = FondoCajaChica.objects.create(
            nombre="Fondo Blindaje",
            responsable=self.cajero,
            monto_fijo=Decimal("500.00"),
            saldo_actual=Decimal("500.00"),
        )
        eg = EgresoCajaChica.objects.create(
            fondo=fondo,
            fecha=date(2026, 12, 1),
            concepto="Prueba",
            monto=Decimal("50.00"),
            registrado_por=self.cajero,
        )
        with self.assertRaises(DjangoValidationError):
            eg.delete()

        ex = ExtractoBancario.objects.create(
            banco=BancoHonduras.ATLANTIDA,
            periodo_mes=12,
            periodo_anio=2026,
            saldo_inicial_banco=Decimal("0.00"),
            saldo_final_banco=Decimal("0.00"),
        )
        with self.assertRaises(DjangoValidationError):
            ex.delete()
