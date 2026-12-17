from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from clientes.models import Cliente, PuntoVenta
from facturacion.models import ConfiguracionFiscalEmisor, Factura, RangoFiscal


class ConfiguracionFiscalSARTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.punto_principal = PuntoVenta.objects.get(code="sala_de_ventas")
        cls.punto_bodegas = PuntoVenta.objects.get(code="bodegas")
        cls.punto_pulperias = PuntoVenta.objects.get(code="pulperias")

    def _login(self, username):
        client = APIClient()
        res = client.post(
            "/api/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def test_emisor_defaults_y_permisos_gerencia(self):
        gerencia = self._login("gerencia")
        vendedor = self._login("facturacion")

        res_get = gerencia.get("/api/facturacion/configuracion-fiscal/")
        self.assertEqual(res_get.status_code, 200, res_get.content)
        emisor = res_get.data["emisor"]
        self.assertEqual(emisor["nombre_emisor"], "DEPOSITO OLANCHITO")
        self.assertEqual(emisor["nombre_comercial"], "POLLO REY")
        self.assertEqual(emisor["propietario"], "PROP. ELICEO CASTRO Y FAMILIA")
        self.assertEqual(emisor["rtn"], "07051954000776")
        self.assertEqual(emisor["telefono"], "2446-2493")
        self.assertEqual(emisor["correo"], "tamar_1963@yahoo.es")

        res_forbidden = vendedor.patch(
            "/api/facturacion/configuracion-fiscal/",
            {"telefono": "2446-0000"},
            format="json",
        )
        self.assertEqual(res_forbidden.status_code, 403, res_forbidden.content)

        res_edit = gerencia.patch(
            "/api/facturacion/configuracion-fiscal/",
            {"telefono": "2446-9999", "correo": "fiscal@pollorey.hn"},
            format="json",
        )
        self.assertEqual(res_edit.status_code, 200, res_edit.content)
        self.assertEqual(res_edit.data["emisor"]["telefono"], "2446-9999")
        self.assertEqual(res_edit.data["emisor"]["correo"], "fiscal@pollorey.hn")
        self.assertEqual(ConfiguracionFiscalEmisor.obtener_activa().telefono, "2446-9999")

    def test_rangos_independientes_validos_200_y_solapados_400(self):
        gerencia = self._login("gerencia")
        fecha_ok = (timezone.localdate() + timedelta(days=180)).isoformat()

        # 1. Rango válido en Sala de ventas
        r1 = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_principal.id}/",
            {
                "cai": "47A6DD-53A082-4563E0-63BE03-090935-5B",
                "rango_desde": "000-001-01-00337851",
                "rango_hasta": "000-001-01-00387850",
                "correlativo_actual": "000-001-01-00337851",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 200, r1.content)
        self.assertEqual(r1.data["rango"]["rango_desde"], "000-001-01-00337851")
        self.assertEqual(r1.data["rango"]["rango_hasta"], "000-001-01-00387850")
        self.assertFalse(r1.data["rango"]["alerta_vencido"])
        self.assertFalse(r1.data["rango"]["alerta_pocas_facturas"])

        # 2. Rango independiente válido (mismo prefijo, numeración no traslapada) en Bodegas -> 200
        r2 = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_bodegas.id}/",
            {
                "cai": "111111-222222-333333-444444-555555-66",
                "rango_desde": "000-001-01-00387851",
                "rango_hasta": "000-001-01-00390000",
                "correlativo_actual": "000-001-01-00387851",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 200, r2.content)

        # 3. Misma numeración con distinto prefijo SAR en Pulperías -> 200
        r3 = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_pulperias.id}/",
            {
                "cai": "AAAAAA-BBBBBB-CCCCCC-DDDDDD-EEEEEE-FF",
                "rango_desde": "000-002-01-00337851",
                "rango_hasta": "000-002-01-00387850",
                "correlativo_actual": "000-002-01-00337851",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r3.status_code, 200, r3.content)

        # 4. Rango solapado en Bodegas chocando con Sala de ventas -> 400 con nombre del PDV en conflicto
        r_overlap = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_bodegas.id}/",
            {
                "cai": "999999-888888-777777-666666-555555-44",
                "rango_desde": "000-001-01-00380000",
                "rango_hasta": "000-001-01-00395000",
                "correlativo_actual": "000-001-01-00380000",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r_overlap.status_code, 400, r_overlap.content)
        self.assertIn(self.punto_principal.name, str(r_overlap.data))

        # 5. Actualizar el mismo Punto de Venta dentro de su propio rango previo -> 200
        r_same = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_principal.id}/",
            {
                "cai": "47A6DD-53A082-4563E0-63BE03-090935-5B",
                "rango_desde": "000-001-01-00337851",
                "rango_hasta": "000-001-01-00387850",
                "correlativo_actual": "000-001-01-00337900",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r_same.status_code, 200, r_same.content)
        self.assertEqual(r_same.data["rango"]["correlativo_actual"], 337900)

    def test_validaciones_formato_y_correlativo_y_alertas(self):
        gerencia = self._login("gerencia")
        fecha_ok = (timezone.localdate() + timedelta(days=30)).isoformat()

        # Formato SAR inválido -> 400
        r_fmt = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_bodegas.id}/",
            {
                "cai": "CAI-TEST-1",
                "rango_desde": "000-001-00000001",
                "rango_hasta": "000-001-01-00000100",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r_fmt.status_code, 400, r_fmt.content)

        # rango_desde > rango_hasta -> 400
        r_inv = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_bodegas.id}/",
            {
                "cai": "CAI-TEST-2",
                "rango_desde": "000-005-01-00000200",
                "rango_hasta": "000-005-01-00000100",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r_inv.status_code, 400, r_inv.content)

        # correlativo_actual fuera de rango -> 400
        r_corr = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_bodegas.id}/",
            {
                "cai": "CAI-TEST-3",
                "rango_desde": "000-005-01-00000100",
                "rango_hasta": "000-005-01-00000200",
                "correlativo_actual": "000-005-01-00000250",
                "fecha_limite_emision": fecha_ok,
            },
            format="json",
        )
        self.assertEqual(r_corr.status_code, 400, r_corr.content)

        # Alertas: fecha vencida y < 50 facturas restantes
        fecha_vencida = (timezone.localdate() - timedelta(days=1)).isoformat()
        r_alert = gerencia.put(
            f"/api/facturacion/configuracion-fiscal/puntos/{self.punto_bodegas.id}/",
            {
                "cai": "CAI-ALERTA-1",
                "rango_desde": "000-005-01-00000100",
                "rango_hasta": "000-005-01-00000140",
                "correlativo_actual": "000-005-01-00000120",
                "fecha_limite_emision": fecha_vencida,
            },
            format="json",
        )
        self.assertEqual(r_alert.status_code, 200, r_alert.content)
        self.assertTrue(r_alert.data["rango"]["alerta_vencido"])
        self.assertTrue(r_alert.data["rango"]["alerta_pocas_facturas"])
        self.assertEqual(r_alert.data["rango"]["facturas_restantes"], 21)

        # /api/config-fiscal-cai/ sigue devolviendo una lista con los campos de alerta
        r_cai = gerencia.get("/api/config-fiscal-cai/")
        self.assertEqual(r_cai.status_code, 200, r_cai.content)
        self.assertIsInstance(r_cai.data, list)
        item = next(x for x in r_cai.data if x["punto_emision_id"] == self.punto_bodegas.id)
        self.assertTrue(item["alerta_vencido"])
        self.assertTrue(item["alerta_pocas_facturas"])

    def test_campos_opcionales_exoneracion_y_vencimiento_en_factura(self):
        cliente = Cliente.objects.create(
            nombre="Cliente Exonerado SAR",
            punto=self.punto_principal,
            rtn="08011990123456",
        )
        venc = timezone.localdate() + timedelta(days=30)
        fac = Factura.objects.create(
            punto=self.punto_principal,
            cliente=cliente,
            fecha=timezone.localdate(),
            fecha_vencimiento=venc,
            no_constancia_exonerada="CONST-EX-2026-001",
            nro_orden_exenta="ORD-EX-9988",
            registro_sag="SAG-HN-4455",
        )
        fac.refresh_from_db()
        self.assertEqual(fac.no_constancia_exonerada, "CONST-EX-2026-001")
        self.assertEqual(fac.nro_orden_exenta, "ORD-EX-9988")
        self.assertEqual(fac.registro_sag, "SAG-HN-4455")
        self.assertEqual(fac.fecha_vencimiento, venc)
