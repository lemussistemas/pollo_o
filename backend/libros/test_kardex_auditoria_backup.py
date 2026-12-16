import sqlite3
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.seed import seed
from bodega.models import (
    Existencia,
    KardexMovimiento,
    Movimiento,
    TipoKardex,
    TipoUbicacion,
    Ubicacion,
)
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, EstadoCarga, TipoVehiculo, Vehiculo
from distribucion.services import agregar_linea, despachar
from facturacion.models import Factura, FacturaLinea, NotaCreditoLinea
from libros.models import BitacoraContable, BitacoraInmutableError, Proveedor
from productos.models import Producto, TipoImpuesto

User = get_user_model()


class KardexAuditoriaBackupTests(TestCase):
    def setUp(self):
        seed()
        self.gerencia = User.objects.get(username="gerencia")
        self.contador = User.objects.get(username="contador")
        self.bodega = User.objects.get(username="inventario")
        self.facturacion = User.objects.get(username="facturacion")
        self.vendedor = User.objects.get(username="vendedor")

        self.bp, _ = Ubicacion.objects.get_or_create(
            codigo="bodega-principal",
            defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL},
        )
        self.cf, _ = Ubicacion.objects.get_or_create(
            codigo="cuarto-frio",
            defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO},
        )
        self.punto = PuntoVenta.objects.get(code="sala_de_ventas")
        self.prov = Proveedor.objects.create(nombre="Avícola Central", rtn="08019999000111", condicion_pago="credito")
        self.prod = Producto.objects.create(
            codigo="KDX-01",
            nombre="Pollo Entero Kárdex",
            unidad="libra",
            tipo_impuesto=TipoImpuesto.EXENTO,
            precio_base=Decimal("50.00"),
            activo=True,
        )
        self.cliente = Cliente.objects.create(
            codigo="CLI-KDX",
            nombre="Comercial Kárdex",
            punto=self.punto,
            telefono="99887766",
            zona="centro",
            ruta="olanchito",
            credito_habilitado=True,
            limite_credito=Decimal("10000.00"),
            activo=True,
        )
        self.vehiculo = Vehiculo.objects.create(
            codigo="cam-kdx",
            nombre="Camión Kárdex",
            tipo=TipoVehiculo.CAMION,
            vendedor=self.vendedor,
            activo=True,
        )

    def _api(self, user):
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def test_kardex_cpp_compras_fisicas_traslados_ventas_merma_y_reversiones(self):
        bod = self._api(self.bodega)
        bod.post("/api/bodega/jornada/abrir/", {}, format="json")
        ger = self._api(self.gerencia)
        cont = self._api(self.contador)
        fac = self._api(self.facturacion)
        hoy = timezone.localdate().isoformat()

        # 1. Compra 1: facturadas 100 lb a L 30.00, pero Bodega recibe físicamente 80 lb
        c1 = ger.post(
            "/api/compras/",
            {
                "proveedor_id": self.prov.id,
                "numero_factura": "F-0001",
                "fecha": hoy,
                "ubicacion_destino_id": self.bp.id,
                "lineas": [
                    {
                        "producto_id": self.prod.id,
                        "cantidad": "100",
                        "peso_libras_facturado": "100",
                        "costo_unitario": "30.00",
                        "lote": "L1",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(c1.status_code, 201, c1.data)
        compra1_id = c1.data["compra"]["id"]
        linea1_id = c1.data["compra"]["lineas"][0]["id"]

        # Antes de confirmar en bodega, no debe existir movimiento en Kárdex
        self.assertEqual(KardexMovimiento.objects.filter(producto=self.prod).count(), 0)

        conf1 = bod.post(
            f"/api/bodega/recepciones-pendientes/{compra1_id}/confirmar/",
            {
                "lineas": [{"linea_id": linea1_id, "peso_libras_recibido": "80.000", "lote_recibido": "L1"}],
                "nota_recepcion": "Llegaron 80 lb reales",
            },
            format="json",
        )
        self.assertEqual(conf1.status_code, 200, conf1.data)
        self.prod.refresh_from_db()
        # Saldo: 80 lb @ L 30.0000 = L 2,400.00
        self.assertEqual(self.prod.costo_promedio, Decimal("30.0000"))

        # 2. Compra 2: recibidas 20 lb a L 40.00 -> Nuevo CPP = (2400 + 800) / 100 = L 32.0000
        c2 = ger.post(
            "/api/compras/",
            {
                "proveedor_id": self.prov.id,
                "numero_factura": "F-0002",
                "fecha": hoy,
                "ubicacion_destino_id": self.bp.id,
                "lineas": [
                    {
                        "producto_id": self.prod.id,
                        "cantidad": "20",
                        "peso_libras_facturado": "20",
                        "costo_unitario": "40.00",
                        "lote": "L2",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(c2.status_code, 201, c2.data)
        compra2_id = c2.data["compra"]["id"]
        linea2_id = c2.data["compra"]["lineas"][0]["id"]
        conf2 = bod.post(
            f"/api/bodega/recepciones-pendientes/{compra2_id}/confirmar/",
            {"lineas": [{"linea_id": linea2_id, "peso_libras_recibido": "20.000", "lote_recibido": "L2"}]},
            format="json",
        )
        self.assertEqual(conf2.status_code, 200, conf2.data)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.costo_promedio, Decimal("32.0000"))
        last_k = KardexMovimiento.objects.filter(producto=self.prod).order_by("-id").first()
        self.assertEqual(last_k.saldo_cantidad, Decimal("100.000"))
        self.assertEqual(last_k.saldo_costo_promedio, Decimal("32.0000"))
        self.assertEqual(last_k.saldo_valor_total, Decimal("3200.00"))

        # 3. Traslado interno Bodega Principal -> Cuarto Frío (30 lb): mantiene CPP intacto, valor total 3200.00
        ex_bp = Existencia.objects.get(producto=self.prod, ubicacion=self.bp, lote="L1")
        tr = bod.post(
            "/api/bodega/traslados/",
            {"existencia_id": ex_bp.id, "ubicacion_destino_id": self.cf.id, "cantidad": "30"},
            format="json",
        )
        self.assertEqual(tr.status_code, 201, tr.data)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.costo_promedio, Decimal("32.0000"))
        last_k = KardexMovimiento.objects.filter(producto=self.prod).order_by("-id").first()
        self.assertEqual(last_k.tipo_movimiento, TipoKardex.TRASLADO_ENTRADA)
        self.assertEqual(last_k.saldo_cantidad, Decimal("100.000"))
        self.assertEqual(last_k.saldo_costo_promedio, Decimal("32.0000"))
        self.assertEqual(last_k.saldo_valor_total, Decimal("3200.00"))

        # 4. Traslado directo a Punto de Venta (20 lb) y Venta de 10 lb -> congela costo L 32.0000 (total L 320.00)
        tr_pos = bod.post(
            "/api/bodega/traslado-punto/",
            {"existencia_id": ex_bp.id, "punto_id": self.punto.id, "cantidad": "20"},
            format="json",
        )
        self.assertEqual(tr_pos.status_code, 201, tr_pos.data)
        ex_pos = Existencia.objects.get(producto=self.prod, ubicacion__punto_venta=self.punto, lote="L1")
        venta = fac.post(
            "/api/facturacion/facturas/",
            {
                "punto_id": self.punto.id,
                "cliente_id": self.cliente.id,
                "fecha": hoy,
                "lineas": [{"existencia_id": ex_pos.id, "cantidad": "10"}],
                "pagos": [],
            },
            format="json",
        )
        self.assertEqual(venta.status_code, 201, venta.data)
        factura = Factura.objects.get(pk=venta.data["factura_id"])
        fl = factura.lineas.first()
        self.assertEqual(fl.costo_unitario, Decimal("32.0000"))
        self.assertEqual(fl.costo_total, Decimal("320.00"))
        last_k = KardexMovimiento.objects.filter(producto=self.prod).order_by("-id").first()
        self.assertEqual(last_k.tipo_movimiento, TipoKardex.VENTA)
        self.assertEqual(last_k.salida_costo_unitario, Decimal("32.0000"))
        self.assertEqual(last_k.salida_costo_total, Decimal("320.00"))
        self.assertEqual(last_k.saldo_cantidad, Decimal("90.000"))
        self.assertEqual(last_k.saldo_valor_total, Decimal("2880.00"))

        # 5. Merma autorizada de 5 lb en Cuarto Frío -> congela costo L 32.0000 (total L 160.00)
        ex_cf = Existencia.objects.get(producto=self.prod, ubicacion=self.cf, lote="L1")
        mov_m = Movimiento.objects.create(
            ubicacion=self.cf,
            tipo="salida_danado",
            producto=self.prod,
            lote="L1",
            cantidad=Decimal("5.000"),
            nota="Producto dañado en cuarto frío",
            creado_por=self.bodega,
        )
        from bodega.services import aplicar_movimiento

        aplicar_movimiento(mov_m)
        mov_m.refresh_from_db()
        self.assertEqual(mov_m.costo_unitario, Decimal("32.0000"))
        self.assertEqual(mov_m.costo_total, Decimal("160.00"))
        last_k = KardexMovimiento.objects.filter(producto=self.prod).order_by("-id").first()
        self.assertEqual(last_k.tipo_movimiento, TipoKardex.MERMA)
        self.assertEqual(last_k.saldo_cantidad, Decimal("85.000"))
        self.assertEqual(last_k.saldo_valor_total, Decimal("2720.00"))

        # 6. Compensación (Nota de crédito) de la factura -> revierte exactamente L 320.00 y 10 lb al saldo
        comp = ger.post(
            f"/api/facturacion/facturas/{factura.id}/anular/",
            {"accion": "compensar", "motivo": "Devolución total autorizada"},
            format="json",
        )
        self.assertEqual(comp.status_code, 200, comp.data)
        nc_linea = NotaCreditoLinea.objects.filter(factura_linea=fl).first()
        self.assertIsNotNone(nc_linea)
        self.assertEqual(nc_linea.costo_unitario, Decimal("32.0000"))
        self.assertEqual(nc_linea.costo_total, Decimal("320.00"))
        last_k = KardexMovimiento.objects.filter(producto=self.prod).order_by("-id").first()
        self.assertEqual(last_k.tipo_movimiento, TipoKardex.COMPENSACION)
        self.assertEqual(last_k.entrada_costo_total, Decimal("320.00"))
        self.assertEqual(last_k.saldo_cantidad, Decimal("95.000"))
        self.assertEqual(last_k.saldo_valor_total, Decimal("3040.00"))

        # 7. Permisos y exportaciones de Kárdex Valorizado (Gerencia y Contabilidad SÍ; Facturación/Vendedor NO)
        self.assertEqual(fac.get("/api/contabilidad/kardex/").status_code, 403)
        self.assertEqual(self._api(self.vendedor).get("/api/contabilidad/kardex/").status_code, 403)

        k_res = cont.get(
            "/api/contabilidad/kardex/",
            {"producto": self.prod.id, "desde": hoy, "hasta": hoy},
        )
        self.assertEqual(k_res.status_code, 200, k_res.data)
        self.assertGreaterEqual(k_res.data["count"], 6)
        self.assertEqual(k_res.data["resumen"]["saldo_valor_total"], "3040.00")

        # Filtro por ubicación específica (Cuarto Frío: entró 30, merma 5 -> saldo ubicación 25 lb @ 32 = 800)
        k_cf = ger.get("/api/contabilidad/kardex/", {"producto": self.prod.id, "ubicacion": self.cf.id})
        self.assertEqual(k_cf.status_code, 200)
        self.assertEqual(k_cf.data["resumen"]["saldo_cantidad"], "25.000")
        self.assertEqual(k_cf.data["resumen"]["saldo_valor_total"], "800.00")

        # Exportación Excel y CSV
        xlsx = cont.get("/api/contabilidad/kardex/excel/", {"producto": self.prod.id})
        self.assertEqual(xlsx.status_code, 200)
        self.assertIn("spreadsheetml.sheet", xlsx["Content-Type"])

        csv_res = cont.get("/api/contabilidad/kardex/csv/", {"producto": self.prod.id})
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("text/csv", csv_res["Content-Type"])
        self.assertIn("KDX-01", csv_res.content.decode("utf-8-sig"))

    def test_bitacora_inmutable_y_registro_de_cambios_criticos(self):
        ger = self._api(self.gerencia)
        cont = self._api(self.contador)

        # 1. Edición de precio y regla fiscal en producto
        res_p = ger.patch(
            f"/api/productos/{self.prod.id}/",
            {"precio_base": "55.00", "tipo_impuesto": TipoImpuesto.ISV_15},
            format="json",
        )
        self.assertEqual(res_p.status_code, 200, res_p.data)

        # 2. Regla fiscal CAI
        res_cai = cont.post(
            "/api/facturacion/rangos/",
            {
                "punto_id": self.punto.id,
                "tipo": "FACTURA",
                "serie": "000-001-01",
                "cai": "111111-222222-333333-444444-555555-66",
                "fecha_limite": "2027-12-31",
                "desde": 1,
                "hasta": 500,
            },
            format="json",
        )
        self.assertEqual(res_cai.status_code, 201, res_cai.data)

        # 3. Apertura y cierre de período contable
        res_ab = ger.post(
            "/api/contabilidad/periodos/abrir/",
            {"anio": 2026, "mes": 11, "notas": "Apertura controlada"},
            format="json",
        )
        self.assertEqual(res_ab.status_code, 201, res_ab.data)
        res_ce = cont.post(
            "/api/contabilidad/periodos/cerrar/",
            {"anio": 2026, "mes": 11, "notas": "Cierre mensual"},
            format="json",
        )
        self.assertEqual(res_ce.status_code, 201, res_ce.data)

        # 4. Verificar que BitacoraContable expone datos_anteriores y datos_nuevos
        bit_res = cont.get("/api/contabilidad/bitacora/")
        self.assertEqual(bit_res.status_code, 200)
        by_action = {row["accion"]: row for row in bit_res.data["results"]}
        self.assertIn("edicion_precio", by_action)
        self.assertEqual(by_action["edicion_precio"]["datos_anteriores"]["precio_base"], "50.00")
        self.assertEqual(by_action["edicion_precio"]["datos_nuevos"]["precio_base"], "55.00")
        self.assertIn("regla_fiscal_producto", by_action)
        self.assertIn("regla_fiscal_cai", by_action)
        self.assertIn("apertura_periodo", by_action)
        self.assertIn("cierre_periodo", by_action)

        # 5. Inmutabilidad estricta de BitacoraContable
        entry = BitacoraContable.objects.first()
        with self.assertRaises(BitacoraInmutableError):
            entry.detalle = "Alterado"
            entry.save()
        with self.assertRaises(BitacoraInmutableError):
            entry.delete()
        with self.assertRaises(BitacoraInmutableError):
            BitacoraContable.objects.filter(pk=entry.pk).update(detalle="Alterado")
        with self.assertRaises(BitacoraInmutableError):
            BitacoraContable.objects.filter(pk=entry.pk).delete()

    def test_backup_db_online_integrity_and_rotation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_db = Path(tmpdir) / "test_source.sqlite3"
            out_dir = Path(tmpdir) / "backups"
            conn = sqlite3.connect(str(src_db))
            conn.execute("CREATE TABLE prueba (id INTEGER PRIMARY KEY, valor TEXT)")
            conn.execute("INSERT INTO prueba (valor) VALUES ('pollo_o_ok')")
            conn.commit()
            conn.close()

            fake_db = {
                "default": {
                    "ENGINE": "django.db.backends.sqlite3",
                    "NAME": src_db,
                }
            }
            with patch("libros.management.commands.backup_db.settings.DATABASES", fake_db):
                # Ejecutar 4 respaldos con retención --keep 3
                for _ in range(4):
                    call_command("backup_db", output_dir=str(out_dir), keep=3)

            files = sorted(out_dir.glob("pollo_o_backup_*.sqlite3"))
            self.assertEqual(len(files), 3)
            check_conn = sqlite3.connect(str(files[-1]))
            row = check_conn.execute("SELECT valor FROM prueba").fetchone()
            integrity = check_conn.execute("PRAGMA integrity_check;").fetchone()
            check_conn.close()
            self.assertEqual(row, ("pollo_o_ok",))
            self.assertEqual(integrity[0].lower(), "ok")
