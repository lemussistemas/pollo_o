import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import DEMO_PASSWORD, seed
from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega, Movimiento, TipoMovimiento
from bodega.services import StockError, aplicar_movimiento, asegurar_tres_bodegas, ubicacion_default
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, EstadoCarga, LiquidacionRuta, Vehiculo
from distribucion.services import agregar_linea, despachar, regresar
from facturacion.models import EstadoTurnoCaja, TurnoCaja
from facturacion.services import facturar_ruta
from libros.models import PartidaContable
from libros.motor_contable import seed_catalogo_y_reglas
from productos.models import Categoria, Producto

User = get_user_model()


class BlindajeDistribucionRutasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        asegurar_tres_bodegas()
        seed_catalogo_y_reglas()

        cls.gerencia = User.objects.get(username="gerencia")
        cls.inventario = User.objects.get(username="inventario")
        cls.vendedor = User.objects.get(username="vendedor")

        cls.punto_pdv = PuntoVenta.objects.filter(activo=True).exclude(code="ruta_foranea").first() or PuntoVenta.objects.first()
        cls.punto_ruta = PuntoVenta.objects.filter(code="ruta_foranea").first() or cls.punto_pdv

        cls.vehiculo = Vehiculo.objects.get(codigo="camion-1")
        cls.vehiculo.vendedor = cls.vendedor
        cls.vehiculo.save(update_fields=["vendedor"])

        cls.cliente_ruta = Cliente.objects.create(
            nombre="Cliente Ruta Blindaje",
            telefono="99887766",
            punto=cls.punto_ruta,
            vendedor=cls.vendedor,
            zona="24_de_mayo",
            ruta="olanchito",
            activo=True,
        )

        cls.cat = Categoria.objects.create(nombre="DIST_BLD", activa=True)
        cls.producto = Producto.objects.create(
            codigo="DST-001",
            nombre="Muslo Ruta Blindaje",
            categoria=cls.cat,
            categoria_confirmada=True,
            unidad="libra",
            tipo_impuesto="exento",
            costo_ultimo=Decimal("30.0000"),
            costo_promedio=Decimal("30.0000"),
            precio_base=Decimal("50.00"),
            precio_minimo=Decimal("42.00"),
            activo=True,
        )

        mov = Movimiento.objects.create(
            ubicacion=ubicacion_default(),
            tipo=TipoMovimiento.INGRESO,
            producto=cls.producto,
            cantidad=Decimal("500.000"),
            costo_unitario=Decimal("30.0000"),
            lote="L-DST-1",
            fecha_vencimiento=timezone.localdate() + timedelta(days=30),
            nota="Stock inicial rutas blindaje",
            creado_por=cls.gerencia,
        )
        aplicar_movimiento(mov)
        cls.existencia_bp = Existencia.objects.get(producto=cls.producto, lote="L-DST-1")

    def setUp(self):
        cache.clear()
        JornadaBodega.objects.get_or_create(estado=EstadoJornadaBodega.ABIERTA)

    def tearDown(self):
        cache.clear()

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

    def _mobile_login(self, username="vendedor"):
        client = APIClient()
        res = client.post(
            "/api/mobile/v1/auth/login/",
            {"username": username, "password": DEMO_PASSWORD},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return client

    def _crear_carga_con_linea(self, cantidad=Decimal("20.000")):
        carga = Carga.objects.create(
            vehiculo=self.vehiculo,
            fecha=timezone.localdate(),
            estado=EstadoCarga.EN_RUTA,
            creado_por=self.inventario,
        )
        linea = agregar_linea(carga, self.existencia_bp.id, cantidad, self.inventario)
        return carga, linea

    # ------------------------------------------------------------------
    # BLOQUE 5.1: Despacho real en camión (despachado + vendido_en_ruta)
    # ------------------------------------------------------------------

    def test_b5_despachar_valida_contra_en_camion_descontando_vendido_en_ruta(self):
        carga, linea = self._crear_carga_con_linea(Decimal("10.000"))
        TurnoCaja.objects.create(
            punto=self.punto_ruta,
            usuario_apertura=self.gerencia,
            monto_inicial=Decimal("100.00"),
            estado=EstadoTurnoCaja.ABIERTA,
        )

        # Vender 6 lb en ruta -> quedan 4 lb físicas en el camión
        facturar_ruta(
            self.cliente_ruta,
            timezone.localdate(),
            [{"carga_linea_id": linea.id, "cantidad": Decimal("6.000")}],
            [{"forma": "efectivo", "monto": Decimal("300.00")}],
            self.vendedor,
        )

        # Intentar despachar 5 lb al PDV -> debe fallar (solo quedan 4 lb en camión)
        with self.assertRaises(StockError):
            despachar(carga, self.punto_pdv, linea.id, Decimal("5.000"), self.inventario)

        # Despachar 4 lb -> éxito
        desp = despachar(carga, self.punto_pdv, linea.id, Decimal("4.000"), self.inventario)
        self.assertEqual(desp.lineas.first().cantidad, Decimal("4.000"))

    # ------------------------------------------------------------------
    # BLOQUE 5.2: Bloquear liquidaciones duplicadas (permitiendo solo tras rechazo)
    # ------------------------------------------------------------------

    def test_b5_bloquea_liquidacion_duplicada_y_permite_reliquidar_tras_rechazo(self):
        carga, linea = self._crear_carga_con_linea(Decimal("10.000"))
        carga.estado = EstadoCarga.REGRESO_PENDIENTE_CHEQUEO
        carga.save(update_fields=["estado"])

        inv = self._login("inventario")
        ger = self._login("gerencia")

        # 1. Primera liquidación -> 201 (pendiente_aprobacion)
        r1 = inv.post(
            f"/api/distribucion/cargas/{carga.id}/liquidar/",
            {
                "efectivo_entregado": "0.00",
                "transferencias_reportadas": "0.00",
                "lineas": [{"linea_id": linea.id, "regresado": "10.000"}],
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        liq_id = r1.data["liquidacion_id"]

        # 2. Segunda liquidación mientras está pendiente_aprobacion -> 409 Conflict
        r_dup = inv.post(
            f"/api/distribucion/cargas/{carga.id}/liquidar/",
            {
                "efectivo_entregado": "0.00",
                "transferencias_reportadas": "0.00",
            },
            format="json",
        )
        self.assertEqual(r_dup.status_code, 409, r_dup.content)
        self.assertEqual(r_dup.data["code"], "LIQUIDACION_DUPLICADA")

        # 3. Gerencia rechaza -> permite re-liquidar (201)
        r_rej = ger.post(
            f"/api/distribucion/liquidaciones/{liq_id}/decidir/",
            {"decision": "rechazar", "motivo": "Revisar conteo de efectivo"},
            format="json",
        )
        self.assertEqual(r_rej.status_code, 200, r_rej.content)

        r_re = inv.post(
            f"/api/distribucion/cargas/{carga.id}/liquidar/",
            {
                "efectivo_entregado": "0.00",
                "transferencias_reportadas": "0.00",
                "observaciones": "Liquidación corregida",
            },
            format="json",
        )
        self.assertEqual(r_re.status_code, 201, r_re.content)

        # 4. Gerencia aprueba -> volver a liquidar bloqueado
        r_apr = ger.post(
            f"/api/distribucion/liquidaciones/{liq_id}/decidir/",
            {"decision": "aprobar", "motivo": "OK"},
            format="json",
        )
        self.assertEqual(r_apr.status_code, 200, r_apr.content)
        self.assertEqual(LiquidacionRuta.objects.get(pk=liq_id).estado, "aprobada")

        r_after_apr = inv.post(
            f"/api/distribucion/cargas/{carga.id}/liquidar/",
            {"efectivo_entregado": "0.00", "transferencias_reportadas": "0.00"},
            format="json",
        )
        self.assertIn(r_after_apr.status_code, (400, 409), r_after_apr.content)

    # ------------------------------------------------------------------
    # BLOQUE 5.3: Contabilizar merma de retorno en regresar()
    # ------------------------------------------------------------------

    def test_b5_regresar_contabiliza_merma_cuando_danado_gt_0(self):
        carga, linea = self._crear_carga_con_linea(Decimal("10.000"))
        partidas_antes = PartidaContable.objects.filter(origen_evento="merma_inventario").count()

        # Regresan 8 lb buenas y 2 lb dañadas (costo 2 * 30 = 60.00)
        regresar(carga, {linea.id: Decimal("8.000")}, self.inventario)

        partidas = PartidaContable.objects.filter(origen_evento="merma_inventario").order_by("-id")
        self.assertEqual(partidas.count(), partidas_antes + 1)
        partida = partidas.first()
        self.assertEqual(partida.total_debe, Decimal("60.00"))
        self.assertEqual(partida.total_haber, Decimal("60.00"))

    # ------------------------------------------------------------------
    # BLOQUE 5.4: Validar declaración de cierre de ruta (Web y Móvil)
    # ------------------------------------------------------------------

    def test_b5_declaracion_cierre_ruta_web_y_movil_rechaza_negativos_y_excesos(self):
        # 1. Endpoint web CargaFinalizarRutaView
        carga_web, _linea_web = self._crear_carga_con_linea(Decimal("15.000"))
        ven_web = self._login("vendedor")

        # Negativo en inventario_restante -> 400
        r_neg_inv = ven_web.post(
            f"/api/distribucion/cargas/{carga_web.id}/finalizar-ruta/",
            {"inventario_restante": [{"producto_id": self.producto.id, "cantidad": "-1.000"}]},
            format="json",
        )
        self.assertEqual(r_neg_inv.status_code, 400, r_neg_inv.content)

        # Negativo en danados -> 400
        r_neg_dan = ven_web.post(
            f"/api/distribucion/cargas/{carga_web.id}/finalizar-ruta/",
            {"danados": [{"producto_id": self.producto.id, "cantidad": "-0.500"}]},
            format="json",
        )
        self.assertEqual(r_neg_dan.status_code, 400, r_neg_dan.content)

        # Suma (inventario_restante + danados + perdidas = 10 + 4 + 2 = 16 > 15 cargado) -> 400
        r_exc_web = ven_web.post(
            f"/api/distribucion/cargas/{carga_web.id}/finalizar-ruta/",
            {
                "inventario_restante": [{"producto_id": self.producto.id, "cantidad": "10.000"}],
                "danados": [{"producto_id": self.producto.id, "cantidad": "4.000"}],
                "perdidas": [{"producto_id": self.producto.id, "cantidad": "2.000"}],
            },
            format="json",
        )
        self.assertEqual(r_exc_web.status_code, 400, r_exc_web.content)

        # Declaración válida (10 + 3 + 2 = 15 <= 15) -> 200
        r_ok_web = ven_web.post(
            f"/api/distribucion/cargas/{carga_web.id}/finalizar-ruta/",
            {
                "inventario_restante": [{"producto_id": self.producto.id, "cantidad": "10.000"}],
                "danados": [{"producto_id": self.producto.id, "cantidad": "3.000"}],
                "perdidas": [{"producto_id": self.producto.id, "cantidad": "2.000"}],
            },
            format="json",
        )
        self.assertEqual(r_ok_web.status_code, 200, r_ok_web.content)

        # 2. Endpoint móvil MobileTransferFinishView
        carga_mob, _linea_mob = self._crear_carga_con_linea(Decimal("12.000"))
        mob = self._mobile_login("vendedor")

        # Negativo en perdidas -> 400
        r_neg_mob = mob.post(
            f"/api/mobile/v1/transfers/{carga_mob.id}/finish/",
            {
                "finish_uuid": str(uuid.uuid4()),
                "perdidas": [{"producto_id": self.producto.id, "cantidad": "-2.000"}],
            },
            format="json",
        )
        self.assertEqual(r_neg_mob.status_code, 400, r_neg_mob.content)

        # Exceso sobre lo cargado (13 > 12) -> 400
        r_exc_mob = mob.post(
            f"/api/mobile/v1/transfers/{carga_mob.id}/finish/",
            {
                "finish_uuid": str(uuid.uuid4()),
                "inventario_restante": [{"producto_id": self.producto.id, "cantidad": "13.000"}],
            },
            format="json",
        )
        self.assertEqual(r_exc_mob.status_code, 400, r_exc_mob.content)

        # Válido (8 + 2 + 1 = 11 <= 12) -> 200
        r_ok_mob = mob.post(
            f"/api/mobile/v1/transfers/{carga_mob.id}/finish/",
            {
                "finish_uuid": str(uuid.uuid4()),
                "inventario_restante": [{"producto_id": self.producto.id, "cantidad": "8.000"}],
                "danados": [{"producto_id": self.producto.id, "cantidad": "2.000"}],
                "perdidas": [{"producto_id": self.producto.id, "cantidad": "1.000"}],
            },
            format="json",
        )
        self.assertEqual(r_ok_mob.status_code, 200, r_ok_mob.content)
