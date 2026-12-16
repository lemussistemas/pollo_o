from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AlertaSistema, AuditLog, PasswordResetToken, PermisoUbicacionUsuario
from accounts.password_reset import hash_reset_token
from bodega.models import (
    AlertaStockMinimo,
    Compra,
    CondicionCompra,
    EstadoCompra,
    EstadoJornadaBodega,
    Existencia,
    JornadaBodega,
    RegistroTemperatura,
    TipoUbicacion,
    Ubicacion,
)
from bodega.services import asegurar_tres_bodegas
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, EstadoCarga, PlanMantenimientoPreventivo, Vehiculo
from facturacion.models import CondicionDocumento, EstadoFactura, Factura, FacturaLinea
from libros.models import Proveedor
from productos.models import Producto
from rrhh.models import Empleado, EstadoVacacion, Vacacion

User = get_user_model()


class AlertasYSeguridadAvanzadaTests(TestCase):
    def setUp(self):
        call_command("seed_roles")
        self.admin = User.objects.get(username="admin")
        self.gerencia = User.objects.get(username="gerencia")
        self.inventario = User.objects.get(username="inventario")
        self.facturacion = User.objects.get(username="facturacion")
        self.chequeo = User.objects.get(username="chequeo")

        asegurar_tres_bodegas()
        self.bodega_principal = Ubicacion.objects.filter(tipo=TipoUbicacion.BODEGA_PRINCIPAL).first()
        self.cuarto_frio = Ubicacion.objects.filter(tipo=TipoUbicacion.CUARTO_FRIO).first()
        self.bodega_seca = Ubicacion.objects.filter(tipo=TipoUbicacion.BODEGA_SECA).first()

        self.puntos = list(PuntoVenta.objects.filter(activo=True).order_by("id")[:2])
        self.punto_1 = self.puntos[0]
        self.punto_2 = self.puntos[1] if len(self.puntos) > 1 else PuntoVenta.objects.create(
            code="pdv_sec", name="PDV Secundario"
        )
        self.vehiculo = Vehiculo.objects.first()

        self.producto = Producto.objects.create(
            codigo="POLLO-ALR",
            nombre="Pollo Entero Fresco",
            unidad="libra",
            precio_base=Decimal("45.00"),
            costo_ultimo=Decimal("30.00"),
            activo=True,
        )

    def _client(self, user):
        cli = APIClient()
        cli.force_authenticate(user=user)
        return cli

    def test_evaluar_alertas_lotes_temperaturas_cxc_cxp_rutas_mantenimiento_vacaciones(self):
        hoy = timezone.localdate()
        now = timezone.now()

        # 1. Lotes próximos a vencer (<= 7d crítica, <= 15d advertencia)
        Existencia.objects.create(
            ubicacion=self.cuarto_frio,
            producto=self.producto,
            lote="LOTE-CRIT",
            fecha_vencimiento=hoy + timedelta(days=3),
            cantidad=Decimal("25.000"),
            costo_unitario=Decimal("30.00"),
        )
        ex_adv = Existencia.objects.create(
            ubicacion=self.bodega_principal,
            producto=self.producto,
            lote="LOTE-ADV",
            fecha_vencimiento=hoy + timedelta(days=12),
            cantidad=Decimal("10.000"),
            costo_unitario=Decimal("30.00"),
        )

        # 2. Temperatura fuera de rango
        RegistroTemperatura.objects.create(
            ubicacion=self.cuarto_frio,
            temperatura_c=Decimal("9.50"),
            rango_min=Decimal("-2.00"),
            rango_max=Decimal("4.00"),
            observacion="Falla compresor",
            registrado_por=self.inventario,
        )

        # 3. Stock mínimo
        alerta_stock = AlertaStockMinimo.objects.create(
            producto=self.producto,
            ubicacion=self.bodega_principal,
            existencia_actual=Decimal("0.000"),
            stock_minimo=Decimal("15.000"),
            mensaje="Sin stock en bodega principal",
        )

        # 4. CxC vencida
        cliente = Cliente.objects.create(
            codigo="CLI-ALR",
            nombre="Comedor Olanchito",
            punto=self.punto_1,
            credito_habilitado=True,
            limite_credito=Decimal("5000.00"),
        )
        fac = Factura.objects.create(
            punto=self.punto_1,
            cliente=cliente,
            fecha=hoy - timedelta(days=10),
            fecha_vencimiento=hoy - timedelta(days=2),
            condicion=CondicionDocumento.CREDITO,
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("900.00"),
        )
        FacturaLinea.objects.create(
            factura=fac,
            existencia_pos=ex_adv,
            codigo_articulo=self.producto.codigo,
            descripcion=self.producto.nombre,
            cantidad=Decimal("20.000"),
            precio=Decimal("45.00"),
            importe=Decimal("900.00"),
        )

        # 5. CxP vencida
        prov = Proveedor.objects.create(nombre="Avícola Norte S.A.")
        Compra.objects.create(
            proveedor=prov,
            numero_factura="001-001-0000123",
            fecha=hoy - timedelta(days=15),
            fecha_vencimiento=hoy - timedelta(days=3),
            condicion_pago=CondicionCompra.CREDITO,
            ubicacion_destino=self.bodega_principal,
            estado=EstadoCompra.CONFIRMADA,
            total=Decimal("1200.00"),
        )

        # 6. Ruta abierta fuera de plazo
        Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=hoy - timedelta(days=2),
            estado=EstadoCarga.EN_RUTA,
        )

        # 7. Vehículo en mantenimiento > 24h + plan preventivo vencido
        self.vehiculo.en_mantenimiento = True
        self.vehiculo.mantenimiento_desde = now - timedelta(hours=30)
        self.vehiculo.motivo_mantenimiento = "Cambio de radiador"
        self.vehiculo.kilometraje_actual = 15200
        self.vehiculo.save()

        PlanMantenimientoPreventivo.objects.create(
            vehiculo=self.vehiculo,
            nombre_servicio="Cambio de aceite",
            cada_km=5000,
            ultimo_km=10000,
            proximo_km=15000,
            activo=True,
        )

        # 8. Vacaciones próximas
        emp = Empleado.objects.create(
            nombre_completo="Juan Pérez",
            identidad="1804-1990-00123",
            puesto="Bodeguero",
            sueldo_base=Decimal("12000.00"),
            fecha_ingreso=hoy - timedelta(days=400),
            activo=True,
        )
        Vacacion.objects.create(
            empleado=emp,
            periodo_anio=hoy.year,
            fecha_inicio=hoy + timedelta(days=2),
            fecha_fin=hoy + timedelta(days=5),
            dias_tomados=4,
            estado=EstadoVacacion.PROGRAMADA,
        )

        call_command("evaluar_alertas_sistema")

        categorias_generadas = set(
            AlertaSistema.objects.filter(resuelta=False).values_list("categoria", flat=True)
        )
        self.assertTrue(
            {"vencimiento", "temperatura", "inventario", "cxc", "cxp", "rutas", "rrhh"}.issubset(
                categorias_generadas
            )
        )
        self.assertEqual(AlertaSistema.objects.filter(categoria="vencimiento", severidad="critica").count(), 1)
        self.assertEqual(AlertaSistema.objects.filter(categoria="vencimiento", severidad="advertencia").count(), 1)

        cli = self._client(self.gerencia)
        res_count = cli.get("/api/alertas/centro/?solo_conteo=1")
        self.assertEqual(res_count.status_code, 200)
        self.assertGreaterEqual(res_count.data["criticas"], 5)

        res_filter = cli.get("/api/alertas/centro/?categoria=cxc&severidad=critica")
        self.assertEqual(res_filter.status_code, 200)
        self.assertEqual(len(res_filter.data["alertas"]), 1)

        # Chequeo solo lectura no puede resolver alertas
        cli_chequeo = self._client(self.chequeo)
        alerta_obj = AlertaSistema.objects.get(referencia_tipo="AlertaStockMinimo", referencia_id=alerta_stock.id)
        self.assertEqual(cli_chequeo.post(f"/api/alertas/centro/{alerta_obj.id}/resolver/", {}).status_code, 403)

        # Gerencia sí resuelve y sincroniza AlertaStockMinimo
        res_leer = cli.post(f"/api/alertas/centro/{alerta_obj.id}/leer/")
        self.assertEqual(res_leer.status_code, 200)
        self.assertTrue(res_leer.data["alerta"]["leida"])

        res_resolver = cli.post(
            f"/api/alertas/centro/{alerta_obj.id}/resolver/",
            {"nota": "Reposición confirmada"},
            format="json",
        )
        self.assertEqual(res_resolver.status_code, 200)
        self.assertTrue(res_resolver.data["alerta"]["resuelta"])
        alerta_stock.refresh_from_db()
        self.assertTrue(alerta_stock.resuelta)

    def test_permisos_ubicacion_restriccion_estricta_servidor(self):
        JornadaBodega.objects.create(fecha=timezone.localdate(), estado=EstadoJornadaBodega.ABIERTA)
        Existencia.objects.create(
            ubicacion=self.bodega_principal,
            producto=self.producto,
            lote="L-BP",
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("30.00"),
        )
        ex_frio = Existencia.objects.create(
            ubicacion=self.cuarto_frio,
            producto=self.producto,
            lote="L-CF",
            cantidad=Decimal("20.000"),
            costo_unitario=Decimal("30.00"),
        )

        # Admin configura matriz para inventario: solo BODEGA_PRINCIPAL (ver y operar)
        cli_admin = self._client(self.admin)
        res_matriz = cli_admin.get("/api/usuarios/permisos-ubicacion/matriz/")
        self.assertEqual(res_matriz.status_code, 200)
        self.assertGreaterEqual(len(res_matriz.data["ubicaciones"]), 3)

        res_put_inv = cli_admin.put(
            f"/api/usuarios/{self.inventario.id}/permisos-ubicacion/",
            {
                "permisos": [
                    {
                        "ubicacion_id": self.bodega_principal.id,
                        "puede_ver": True,
                        "puede_operar": True,
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(res_put_inv.status_code, 200)
        self.assertTrue(
            PermisoUbicacionUsuario.objects.filter(
                user=self.inventario, ubicacion=self.bodega_principal, puede_operar=True
            ).exists()
        )

        cli_inv = self._client(self.inventario)
        # Consultar existencias solo devuelve bodega_principal; consultar cuarto_frio directo da 403
        res_list = cli_inv.get("/api/bodega/existencias/")
        self.assertEqual(res_list.status_code, 200)
        ubic_ids = {item["ubicacion_id"] for item in res_list.data}
        self.assertEqual(ubic_ids, {self.bodega_principal.id})

        self.assertEqual(cli_inv.get(f"/api/bodega/existencias/?ubicacion_id={self.cuarto_frio.id}").status_code, 403)
        self.assertEqual(
            cli_inv.patch(f"/api/bodega/existencias/{ex_frio.id}/", {"cantidad": "10.000"}, format="json").status_code,
            403,
        )

        # Restringir usuario facturación únicamente a punto_1
        res_put_fac = cli_admin.put(
            f"/api/usuarios/{self.facturacion.id}/permisos-ubicacion/",
            {
                "permisos": [
                    {
                        "punto_venta_id": self.punto_1.id,
                        "puede_ver": True,
                        "puede_operar": True,
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(res_put_fac.status_code, 200)

        cli_fac = self._client(self.facturacion)
        self.assertEqual(cli_fac.get(f"/api/facturacion/facturas/?punto={self.punto_1.id}").status_code, 200)
        self.assertEqual(cli_fac.get(f"/api/facturacion/facturas/?punto={self.punto_2.id}").status_code, 403)
        self.assertEqual(
            cli_fac.post("/api/caja/turnos/", {"punto_id": self.punto_2.id, "monto_inicial": "0.00"}, format="json").status_code,
            403,
        )
        self.assertTrue(AuditLog.objects.filter(accion="PERMISOS_UBICACION_ACTUALIZADOS").exists())

    def test_recuperacion_contrasena_flujo_seguro_y_cierre_sesiones(self):
        # 1. Usuario inicia sesión y obtiene JWT válido
        anon = APIClient()
        login_res = anon.post(
            "/api/auth/login/",
            {"username": self.facturacion.username, "password": "Password123!"},
            format="json",
        )
        # Si DEMO_PASSWORD difiere, garantizamos contraseña conocida antes del login
        if login_res.status_code != 200:
            self.facturacion.set_password("ClaveActual123")
            self.facturacion.save(update_fields=["password"])
            login_res = anon.post(
                "/api/auth/login/",
                {"username": self.facturacion.username, "password": "ClaveActual123"},
                format="json",
            )
        self.assertEqual(login_res.status_code, 200)
        old_access = login_res.data["access"]

        # Verificar que el token antiguo funciona antes del reset
        authed = APIClient()
        authed.credentials(HTTP_AUTHORIZATION=f"Bearer {old_access}")
        self.assertEqual(authed.get("/api/auth/me/").status_code, 200)

        # 2. Admin genera enlace de recuperación
        cli_admin = self._client(self.admin)
        gen_res = cli_admin.post(
            f"/api/usuarios/{self.facturacion.id}/generar-enlace-recuperacion/",
            {},
            format="json",
        )
        self.assertEqual(gen_res.status_code, 201)
        raw_token = gen_res.data["token"]

        # Verificar token
        ver_res = anon.get(f"/api/auth/password-reset/verify/?token={raw_token}")
        self.assertEqual(ver_res.status_code, 200)
        self.assertTrue(ver_res.data["valid"])

        # Rechazar contraseña débil
        weak_res = anon.post(
            "/api/auth/password-reset/confirm/",
            {"token": raw_token, "new_password": "123", "confirm_password": "123"},
            format="json",
        )
        self.assertEqual(weak_res.status_code, 400)

        # Confirmar con contraseña fuerte
        ok_res = anon.post(
            "/api/auth/password-reset/confirm/",
            {
                "token": raw_token,
                "new_password": "NuevaClaveSegura2026!",
                "confirm_password": "NuevaClaveSegura2026!",
            },
            format="json",
        )
        self.assertEqual(ok_res.status_code, 200)

        # Token anterior JWT debe estar revocado (401)
        self.assertEqual(authed.get("/api/auth/me/").status_code, 401)

        # No se puede reutilizar el mismo token de reset
        reuse_res = anon.post(
            "/api/auth/password-reset/confirm/",
            {
                "token": raw_token,
                "new_password": "OtraClave2026!",
                "confirm_password": "OtraClave2026!",
            },
            format="json",
        )
        self.assertEqual(reuse_res.status_code, 400)

        # Token expirado debe ser rechazado
        tok_exp = PasswordResetToken.objects.get(token_hash=hash_reset_token(raw_token))
        tok_exp.usado_en = None
        tok_exp.expira_en = timezone.now() - timedelta(minutes=5)
        tok_exp.save(update_fields=["usado_en", "expira_en"])
        exp_res = anon.get(f"/api/auth/password-reset/verify/?token={raw_token}")
        self.assertEqual(exp_res.status_code, 400)

        # Login con la nueva contraseña funciona
        new_login = anon.post(
            "/api/auth/login/",
            {"username": self.facturacion.username, "password": "NuevaClaveSegura2026!"},
            format="json",
        )
        self.assertEqual(new_login.status_code, 200)
