from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import Role, RoleCode
from accounts.seed import seed as seed_accounts
from bodega.models import Existencia, Ubicacion
from clientes.models import (
    Cliente,
    ClienteFavoritoVendedor,
    ListaZonaVendedor,
    PuntoVenta,
    Zona,
)
from facturacion.models import EstadoFactura, Factura, FacturaLinea
from productos.models import Producto, UnidadMedida

User = get_user_model()


class ClientesRankingYVendedorTests(TestCase):
    def setUp(self):
        seed_accounts()
        self.role_gerencia = Role.objects.get(code=RoleCode.GERENCIA)
        self.role_vendedor = Role.objects.get(code=RoleCode.VENDEDOR)

        self.gerente = User.objects.create_user(
            username="gerente_rank",
            password="Password123!",
            first_name="Ana",
            last_name="Gerente",
            role=self.role_gerencia,
        )
        self.vendedor1 = User.objects.create_user(
            username="vend_rank_1",
            password="Password123!",
            first_name="Carlos",
            last_name="Vendedor",
            role=self.role_vendedor,
        )
        self.vendedor2 = User.objects.create_user(
            username="vend_rank_2",
            password="Password123!",
            first_name="Luis",
            last_name="Vendedor",
            role=self.role_vendedor,
        )

        self.punto, _ = PuntoVenta.objects.get_or_create(
            code="sala_de_ventas",
            defaults={"name": "Sala de ventas", "sort_order": 1, "activo": True},
        )
        self.zona1, _ = Zona.objects.get_or_create(
            codigo="zona_centro",
            defaults={"nombre": "Zona Centro", "activa": True},
        )
        self.zona2, _ = Zona.objects.get_or_create(
            codigo="zona_sur",
            defaults={"nombre": "Zona Sur", "activa": True},
        )

        self.cliente1 = Cliente.objects.create(
            codigo="CLI-R1",
            nombre="Pulpería El Sol",
            punto=self.punto,
            zona=self.zona1.codigo,
            vendedor=self.vendedor1,
            categoria_precio=1,
            activo=True,
        )
        self.cliente2 = Cliente.objects.create(
            codigo="CLI-R2",
            nombre="Comedor La Palma",
            punto=self.punto,
            zona=self.zona2.codigo,
            vendedor=self.vendedor2,
            categoria_precio=2,
            activo=True,
        )
        self.cliente3 = Cliente.objects.create(
            codigo="CLI-R3",
            nombre="Bodega Norte",
            punto=self.punto,
            zona=self.zona1.codigo,
            vendedor=self.vendedor1,
            categoria_precio=1,
            activo=True,
        )

        self.prod_pollo = Producto.objects.create(
            codigo="PROD-R1",
            nombre="Pollo Entero",
            unidad=UnidadMedida.LIBRA,
            precio_base=Decimal("45.00"),
            activo=True,
        )
        self.prod_alitas = Producto.objects.create(
            codigo="PROD-R2",
            nombre="Alitas Frescas",
            unidad=UnidadMedida.LIBRA,
            precio_base=Decimal("60.00"),
            activo=True,
        )

        self.ubicacion, _ = Ubicacion.objects.get_or_create(
            codigo="sala_de_ventas",
            defaults={"nombre": "Sala de ventas", "tipo": "punto"},
        )
        self.exist_pollo = Existencia.objects.create(
            producto=self.prod_pollo,
            ubicacion=self.ubicacion,
            clave="L1",
            cantidad=Decimal("500.000"),
        )
        self.exist_alitas = Existencia.objects.create(
            producto=self.prod_alitas,
            ubicacion=self.ubicacion,
            clave="L2",
            cantidad=Decimal("500.000"),
        )

        # Cliente 1: 2 facturas en diciembre 2026 (Pollo x 10 + Alitas x 2)
        f1 = Factura.objects.create(
            codigo="FAC-R1",
            punto=self.punto,
            cliente=self.cliente1,
            fecha=date(2026, 12, 5),
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("450.00"),
        )
        FacturaLinea.objects.create(
            factura=f1,
            existencia_pos=self.exist_pollo,
            cantidad=Decimal("10.000"),
            precio=Decimal("45.00"),
            descuento_total=Decimal("20.00"),
            importe=Decimal("450.00"),
        )
        f2 = Factura.objects.create(
            codigo="FAC-R2",
            punto=self.punto,
            cliente=self.cliente1,
            fecha=date(2026, 12, 10),
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("120.00"),
        )
        FacturaLinea.objects.create(
            factura=f2,
            existencia_pos=self.exist_alitas,
            cantidad=Decimal("2.000"),
            precio=Decimal("60.00"),
            descuento_total=Decimal("0.00"),
            importe=Decimal("120.00"),
        )

        # Cliente 2: 1 factura en diciembre 2026 (Alitas x 20 -> monto 1200, mayor monto)
        f3 = Factura.objects.create(
            codigo="FAC-R3",
            punto=self.punto,
            cliente=self.cliente2,
            fecha=date(2026, 12, 8),
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("1200.00"),
        )
        FacturaLinea.objects.create(
            factura=f3,
            existencia_pos=self.exist_alitas,
            cantidad=Decimal("20.000"),
            precio=Decimal("60.00"),
            descuento_total=Decimal("50.00"),
            importe=Decimal("1200.00"),
        )

        # Cliente 3: 1 factura en noviembre 2026 (Pollo x 5)
        f4 = Factura.objects.create(
            codigo="FAC-R4",
            punto=self.punto,
            cliente=self.cliente3,
            fecha=date(2026, 11, 20),
            estado=EstadoFactura.VIGENTE,
            total_documento=Decimal("225.00"),
        )
        FacturaLinea.objects.create(
            factura=f4,
            existencia_pos=self.exist_pollo,
            cantidad=Decimal("5.000"),
            precio=Decimal("45.00"),
            importe=Decimal("225.00"),
        )

        # Factura anulada (no debe contar)
        f_anulada = Factura.objects.create(
            codigo="FAC-R5-ANU",
            punto=self.punto,
            cliente=self.cliente3,
            fecha=date(2026, 12, 12),
            estado=EstadoFactura.ANULADA,
            total_documento=Decimal("9999.00"),
        )
        FacturaLinea.objects.create(
            factura=f_anulada,
            existencia_pos=self.exist_pollo,
            cantidad=Decimal("100.000"),
            precio=Decimal("99.99"),
            importe=Decimal("9999.00"),
        )

    def test_ranking_permisos_y_filtros_combinados(self):
        client = APIClient()

        # Vendedor no puede acceder al ranking de Gerencia
        client.force_authenticate(user=self.vendedor1)
        res_forbidden = client.get("/api/gerencia/clientes-ranking/")
        self.assertEqual(res_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Gerencia consulta diciembre 2026 ordenado por monto
        client.force_authenticate(user=self.gerente)
        res = client.get("/api/gerencia/clientes-ranking/", {"mes": 12, "anio": 2026, "orden": "monto"})
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["resumen"]["total_clientes"], 2)
        self.assertEqual(res.data["resumen"]["total_vendido"], "1770.00")
        self.assertEqual(res.data["resumen"]["total_unidades"], "32.00")
        self.assertEqual(res.data["resumen"]["cliente_numero_1"]["nombre"], "Comedor La Palma")
        self.assertEqual(res.data["resumen"]["producto_numero_1"]["nombre"], "Alitas Frescas")

        # Ordenado por frecuencia -> Cliente 1 (2 facturas) primero
        res_freq = client.get("/api/gerencia/clientes-ranking/", {"mes": 12, "anio": 2026, "orden": "frecuencia"})
        self.assertEqual(res_freq.data["ranking"][0]["nombre"], "Pulpería El Sol")
        self.assertEqual(res_freq.data["ranking"][0]["numero_facturas"], 2)
        self.assertEqual(res_freq.data["ranking"][0]["ticket_promedio"], "285.00")
        self.assertEqual(res_freq.data["ranking"][0]["descuentos_acumulados"], "20.00")
        self.assertEqual(res_freq.data["ranking"][0]["producto_estrella"]["nombre"], "Pollo Entero")
        self.assertEqual(len(res_freq.data["ranking"][0]["productos_comprados"]), 2)

        # Filtros simultáneos: rango de fechas + zona_id + vendedor_id + producto_id + min_cantidad + q
        res_combo = client.get(
            "/api/gerencia/clientes-ranking/",
            {
                "fecha_inicio": "2026-11-01",
                "fecha_fin": "2026-12-31",
                "zona_id": self.zona1.id,
                "vendedor_id": self.vendedor1.id,
                "producto_id": self.prod_pollo.id,
                "categoria": 1,
                "min_cantidad": "8",
                "min_monto": "400",
                "q": "Sol",
            },
        )
        self.assertEqual(res_combo.status_code, status.HTTP_200_OK)
        self.assertEqual(res_combo.data["resumen"]["total_clientes"], 1)
        self.assertEqual(res_combo.data["ranking"][0]["nombre"], "Pulpería El Sol")
        self.assertEqual(res_combo.data["ranking"][0]["monto_total"], "450.00")
        self.assertEqual(res_combo.data["ranking"][0]["cantidad_total"], "10.00")

    def test_favoritos_listas_zona_crud_y_sync_movil(self):
        # Unicidad en modelo ClienteFavoritoVendedor
        ClienteFavoritoVendedor.objects.create(vendedor=self.vendedor1, cliente=self.cliente1)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ClienteFavoritoVendedor.objects.create(vendedor=self.vendedor1, cliente=self.cliente1)

        client = APIClient()
        client.force_authenticate(user=self.vendedor1)

        # Listar favoritos
        res_list = client.get("/api/vendedor/favoritos/")
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_list.data), 1)
        self.assertEqual(res_list.data[0]["cliente_id"], self.cliente1.id)

        # Agregar favorito (POST)
        res_add = client.post("/api/vendedor/favoritos/", {"cliente": self.cliente3.id}, format="json")
        self.assertEqual(res_add.status_code, status.HTTP_201_CREATED)

        # Crear ListaZonaVendedor
        res_lista = client.post(
            "/api/vendedor/listas-zona/",
            {
                "nombre": "Ruta Lunes Centro",
                "zona": self.zona1.id,
                "clientes_ids": [self.cliente1.id, self.cliente3.id],
            },
            format="json",
        )
        self.assertEqual(res_lista.status_code, status.HTTP_201_CREATED)
        lista_id = res_lista.data["id"]
        self.assertEqual(res_lista.data["zona_codigo"], self.zona1.codigo)
        self.assertEqual(set(res_lista.data["clientes_ids"]), {self.cliente1.id, self.cliente3.id})

        # Actualizar ListaZonaVendedor (PATCH)
        res_patch = client.patch(
            f"/api/vendedor/listas-zona/{lista_id}/",
            {"nombre": "Ruta Martes Centro", "clientes": [self.cliente1.id]},
            format="json",
        )
        self.assertEqual(res_patch.status_code, status.HTTP_200_OK)
        self.assertEqual(res_patch.data["nombre"], "Ruta Martes Centro")
        self.assertEqual(res_patch.data["clientes_ids"], [self.cliente1.id])

        # Verificar que sync móvil de clientes y ruta incluya favoritos_ids y listas_zona
        res_sync = client.get("/api/mobile/v1/customers/")
        self.assertEqual(res_sync.status_code, status.HTTP_200_OK)
        self.assertEqual(set(res_sync.data["favoritos_ids"]), {self.cliente1.id, self.cliente3.id})
        self.assertEqual(len(res_sync.data["listas_zona"]), 1)
        self.assertEqual(res_sync.data["listas_zona"][0]["nombre"], "Ruta Martes Centro")

        res_route_cfg = client.get("/api/mobile/v1/route/config/")
        self.assertEqual(res_route_cfg.status_code, status.HTTP_200_OK)
        self.assertIn("favoritos_ids", res_route_cfg.data)
        self.assertIn("listas_zona", res_route_cfg.data)

        # Eliminar favorito y lista
        res_del_fav = client.delete(f"/api/vendedor/favoritos/{self.cliente3.id}/")
        self.assertEqual(res_del_fav.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(ClienteFavoritoVendedor.objects.filter(vendedor=self.vendedor1).count(), 1)

        res_del_lista = client.delete(f"/api/vendedor/listas-zona/{lista_id}/")
        self.assertEqual(res_del_lista.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(ListaZonaVendedor.objects.filter(vendedor=self.vendedor1).count(), 0)
