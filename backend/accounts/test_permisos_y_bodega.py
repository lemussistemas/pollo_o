from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccessLevel, Role, RoleCode
from accounts.seed import DEMO_PASSWORD
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega
from bodega.services import ubicacion_default
from clientes.models import PuntoVenta
from distribucion.models import Carga, EstadoCarga, Vehiculo
from productos.models import Producto

User = get_user_model()


class PermisosRolesYBodegaCerradaTests(TestCase):
    def setUp(self):
        call_command("seed_roles")
        self.admin = User.objects.get(username="admin")
        self.gerencia = User.objects.get(username="gerencia")
        self.contador = User.objects.get(username="contador")
        self.facturacion = User.objects.get(username="facturacion")
        self.inventario = User.objects.get(username="inventario")
        self.vendedor = User.objects.get(username="vendedor")
        self.chequeo = User.objects.get(username="chequeo")

        self.punto = PuntoVenta.objects.first()
        self.vehiculo = Vehiculo.objects.first()
        self.bodega = ubicacion_default()
        self.producto = Producto.objects.create(
            codigo="POLLO-PERM",
            nombre="Pechuga Control",
            unidad="libra",
            precio_base=Decimal("55.00"),
            costo_ultimo=Decimal("38.00"),
            activo=True,
        )
        self.existencia = Existencia.objects.create(
            ubicacion=self.bodega,
            producto=self.producto,
            lote="L-PERM",
            cantidad=Decimal("50.000"),
            costo_unitario=Decimal("38.00"),
        )

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def test_plantilla_15_usuarios_y_roles_exactos(self):
        self.assertEqual(User.objects.filter(role__code=RoleCode.ADMIN).count(), 1)
        self.assertEqual(User.objects.filter(role__code=RoleCode.GERENCIA).count(), 1)
        self.assertEqual(User.objects.filter(role__code=RoleCode.CONTADOR).count(), 2)
        self.assertEqual(User.objects.filter(role__code=RoleCode.FACTURACION).count(), 5)
        self.assertEqual(User.objects.filter(role__code=RoleCode.INVENTARIO).count(), 3)
        self.assertEqual(User.objects.filter(role__code=RoleCode.VENDEDOR).count(), 2)
        self.assertEqual(User.objects.filter(role__code=RoleCode.CHEQUEO).count(), 1)
        self.assertEqual(User.objects.count(), 15)

        for u in User.objects.all():
            self.assertTrue(u.check_password(DEMO_PASSWORD), f"{u.username} no tiene contraseña {DEMO_PASSWORD}")

    def test_inventario_no_puede_ver_ni_abrir_caja_ni_hacer_compras(self):
        cli_inv = self._client(self.inventario)

        # Caja y CxC bloqueados (403)
        self.assertEqual(cli_inv.get("/api/caja/turnos/").status_code, 403)
        self.assertEqual(
            cli_inv.post("/api/caja/turnos/", {"punto_id": self.punto.id, "monto_inicial": "0.00"}, format="json").status_code,
            403,
        )
        self.assertEqual(cli_inv.get("/api/cxc/").status_code, 403)
        self.assertEqual(cli_inv.get("/api/caja/vouchers-clientes/").status_code, 403)

        # Compras, Proveedores y CxP bloqueados (403)
        self.assertEqual(cli_inv.get("/api/compras/").status_code, 403)
        self.assertEqual(cli_inv.get("/api/proveedores/").status_code, 403)
        self.assertEqual(
            cli_inv.post("/api/proveedores/", {"nombre": "Proveedor Prohibido"}, format="json").status_code,
            403,
        )
        self.assertEqual(cli_inv.get("/api/cxp/").status_code, 403)
        self.assertEqual(cli_inv.get("/api/caja/vouchers-proveedores/").status_code, 403)

        # Pero facturación SÍ puede abrir caja, y contabilidad SÍ puede ver/crear proveedores
        cli_fac = self._client(self.facturacion)
        self.assertEqual(cli_fac.get("/api/caja/turnos/").status_code, 200)
        res_open = cli_fac.post(
            "/api/caja/turnos/",
            {"punto_id": self.punto.id, "monto_inicial": "100.00"},
            format="json",
        )
        self.assertEqual(res_open.status_code, 201, res_open.data)

        cli_cont = self._client(self.contador)
        self.assertEqual(cli_cont.get("/api/compras/").status_code, 200)
        res_prov = cli_cont.post("/api/proveedores/", {"nombre": "Avícola Norte"}, format="json")
        self.assertEqual(res_prov.status_code, 201, res_prov.data)

    def test_bodega_cerrada_bloquea_introducir_editar_y_sacar_productos(self):
        cli_inv = self._client(self.inventario)
        JornadaBodega.objects.all().delete()

        # 1. Intentar ingresar producto con bodega cerrada -> 400
        res_in = cli_inv.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": self.producto.id, "cantidad": "10.000", "lote": "L-NEW"},
            format="json",
        )
        self.assertEqual(res_in.status_code, 400, res_in.data)
        self.assertIn("bodega está cerrada", str(res_in.data).lower())

        # 2. Intentar editar existencia con bodega cerrada -> 400
        res_edit = cli_inv.patch(
            f"/api/bodega/existencias/{self.existencia.id}/",
            {"cantidad": "60.000", "nota": "Intento cerrada"},
            format="json",
        )
        self.assertEqual(res_edit.status_code, 400, res_edit.data)

        # 3. Intentar sacar producto hacia camión con bodega cerrada -> 400
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.CONFIRMADA,
            creado_por=self.inventario,
        )
        res_out = cli_inv.post(
            f"/api/distribucion/cargas/{carga.id}/lineas/",
            {"existencia_id": self.existencia.id, "cantidad": "5.000"},
            format="json",
        )
        self.assertEqual(res_out.status_code, 400, res_out.data)

        # 4. Abrir jornada de bodega -> ahora SÍ permite ingresar y sacar productos
        res_abrir = cli_inv.post("/api/bodega/jornada/abrir/", format="json")
        self.assertEqual(res_abrir.status_code, 201, res_abrir.data)
        self.assertEqual(res_abrir.data["estado"], EstadoJornadaBodega.ABIERTA)

        res_in_ok = cli_inv.post(
            "/api/bodega/movimientos/",
            {"tipo": "ingreso", "producto_id": self.producto.id, "cantidad": "10.000", "lote": "L-NEW"},
            format="json",
        )
        self.assertEqual(res_in_ok.status_code, 201, res_in_ok.data)

        res_out_ok = cli_inv.post(
            f"/api/distribucion/cargas/{carga.id}/lineas/",
            {"existencia_id": self.existencia.id, "cantidad": "5.000"},
            format="json",
        )
        self.assertEqual(res_out_ok.status_code, 201, res_out_ok.data)

    def test_usuario_chequeo_solo_lectura_no_puede_operar_nada(self):
        cli_chk = self._client(self.chequeo)

        # Puede consultar/monitorear todo
        self.assertEqual(cli_chk.get("/api/bodega/existencias/").status_code, 200)
        self.assertEqual(cli_chk.get("/api/caja/turnos/").status_code, 200)
        self.assertEqual(cli_chk.get("/api/compras/").status_code, 200)
        self.assertEqual(cli_chk.get("/api/gerencia/operacion-vivo/").status_code, 200)
        self.assertEqual(cli_chk.get("/api/auditoria/en-vivo/").status_code, 200)
        self.assertEqual(cli_chk.get("/api/contabilidad/cierre-dia/").status_code, 200)
        self.assertEqual(cli_chk.get("/api/usuarios/").status_code, 200)

        # NO puede ejecutar ninguna operación de escritura (todos 403)
        self.assertEqual(cli_chk.post("/api/bodega/jornada/abrir/", format="json").status_code, 403)
        self.assertEqual(
            cli_chk.post(
                "/api/bodega/movimientos/",
                {"tipo": "ingreso", "producto_id": self.producto.id, "cantidad": "5"},
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(
            cli_chk.post("/api/caja/turnos/", {"punto_id": self.punto.id, "monto_inicial": "0"}, format="json").status_code,
            403,
        )
        self.assertEqual(
            cli_chk.post("/api/proveedores/", {"nombre": "No permitido"}, format="json").status_code,
            403,
        )
        self.assertEqual(cli_chk.post("/api/contabilidad/cierre-dia/", {}, format="json").status_code, 403)

    def test_admin_crea_personaliza_permisos_y_elimina_usuarios(self):
        cli_adm = self._client(self.admin)
        role_inv = Role.objects.get(code=RoleCode.INVENTARIO)

        # 1. Crear usuario nuevo
        res_create = cli_adm.post(
            "/api/usuarios/",
            {
                "username": "bodega_temporal",
                "password": DEMO_PASSWORD,
                "first_name": "Temporal",
                "last_name": "Bodega",
                "role_id": role_inv.id,
            },
            format="json",
        )
        self.assertEqual(res_create.status_code, 201, res_create.data)
        new_id = res_create.data["id"]

        # 2. Personalizar permiso individual: habilitarle compras.ver a este usuario específico
        res_perm = cli_adm.put(
            f"/api/usuarios/{new_id}/permisos/",
            {"permissions": {"compras.ver": AccessLevel.VIEW}},
            format="json",
        )
        self.assertEqual(res_perm.status_code, 200, res_perm.data)
        self.assertEqual(res_perm.data["custom_permissions"].get("compras.ver"), AccessLevel.VIEW)

        temp_user = User.objects.with_access().get(pk=new_id)
        self.assertTrue(temp_user.has_access("compras.ver", AccessLevel.VIEW))
        self.assertFalse(temp_user.has_access("compras.gestionar", AccessLevel.OPERATE))

        # 3. Restablecer permisos a su rol base
        res_reset = cli_adm.put(
            f"/api/usuarios/{new_id}/permisos/",
            {"reset_to_role": True},
            format="json",
        )
        self.assertEqual(res_reset.status_code, 200)
        self.assertEqual(res_reset.data["custom_permissions"], {})

        # 4. Eliminar usuario definitivamente
        res_del = cli_adm.delete(f"/api/usuarios/{new_id}/")
        self.assertEqual(res_del.status_code, 200, res_del.data)
        self.assertFalse(User.objects.filter(pk=new_id).exists())
