from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from accounts.models import AccessLevel, Role, RoleCode
from accounts.permissions import validar_no_auto_aprobacion
from accounts.serializers import UserSerializer
from clientes.models import PuntoVenta
from distribucion.models import Carga, EstadoCarga, LiquidacionRuta, Vehiculo

User = get_user_model()


class CajaPermisosYSegregacionTests(TestCase):
    def setUp(self):
        call_command("seed_roles")
        self.role_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        self.role_facturacion = Role.objects.get(code=RoleCode.FACTURACION)
        self.role_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)

        self.gerente = User.objects.create_user(
            username="gerente_caja",
            password="Password123!",
            first_name="Gerente",
            last_name="Caja",
            role=self.role_gerencia,
            is_staff=True,
            is_superuser=False,
        )
        self.superuser = User.objects.create_superuser(
            username="super_caja",
            password="Password123!",
            email="super@example.com",
            first_name="Super",
            last_name="Admin",
        )
        self.facturacion = User.objects.create_user(
            username="fact_caja",
            password="Password123!",
            first_name="Facturacion",
            last_name="Caja",
            role=self.role_facturacion,
        )
        self.vendedor = User.objects.create_user(
            username="vend_seg",
            password="Password123!",
            first_name="Vendedor",
            last_name="Ruta",
            role=self.role_vendedor,
        )

        self.pv1 = PuntoVenta.objects.create(code="pv_caja_1", name="Sala Test 1", activo=True)
        self.pv2 = PuntoVenta.objects.create(code="pv_caja_2", name="Sala Test 2", activo=True)
        self.pv3 = PuntoVenta.objects.create(code="pv_caja_3", name="Sala Test 3", activo=True)
        self.vehiculo = Vehiculo.objects.create(codigo="CAM-99", nombre="Camión 99")

    def _client(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_gerencia_superuser_y_facturacion_pueden_ver_y_abrir_caja(self):
        for user, punto in [
            (self.gerente, self.pv1),
            (self.superuser, self.pv2),
            (self.facturacion, self.pv3),
        ]:
            cli = self._client(user)
            resp_get = cli.get("/api/caja/turnos/")
            self.assertEqual(resp_get.status_code, 200, f"{user.username} GET /api/caja/turnos/ falló: {resp_get.data}")

            resp_post = cli.post(
                "/api/caja/turnos/",
                {"punto_id": punto.id, "monto_inicial": "250.00"},
                format="json",
            )
            self.assertEqual(resp_post.status_code, 201, f"{user.username} POST /api/caja/turnos/ falló: {resp_post.data}")

            perms = {p["code"]: p["level"] for p in UserSerializer(user).data["permissions"]}
            self.assertIn("caja.ver", perms)
            self.assertIn("caja.operar", perms)
            self.assertIn(perms["caja.operar"], (AccessLevel.OPERATE, AccessLevel.FULL))

    def test_gerencia_y_superuser_pueden_autoaprobar_cierre_de_ruta(self):
        for user, suffix in [(self.gerente, "G"), (self.superuser, "S")]:
            carga = Carga.objects.create(
                vehiculo=self.vehiculo,
                fecha=timezone.localdate(),
                estado=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
                creado_por=user,
            )
            liq = LiquidacionRuta.objects.create(
                carga=carga,
                efectivo_esperado=Decimal("300.00"),
                efectivo_entregado=Decimal("280.00"),
                diferencia_monetaria=Decimal("-20.00"),
                creado_por=user,
            )
            cli = self._client(user)
            resp = cli.post(
                f"/api/distribucion/liquidaciones/{liq.id}/decidir/",
                {"decision": "aprobar", "comentario": f"Auto-aprobación {suffix}"},
                format="json",
            )
            self.assertEqual(resp.status_code, 200, f"{user.username} auto-aprobación falló: {resp.data}")
            liq.refresh_from_db()
            self.assertEqual(liq.estado, "aprobada")

        # Otros roles siguen bloqueados ante auto-aprobación
        with self.assertRaises(PermissionDenied):
            validar_no_auto_aprobacion(self.vendedor.id, self.vendedor, entidad="liquidación de ruta")
