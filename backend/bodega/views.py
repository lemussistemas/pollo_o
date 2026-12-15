import uuid

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from accounts.permissions import require_access
from productos.models import Producto

from .kardex import _d2 as _k_d2, costo_vigente_producto, registrar_kardex_entrada, registrar_kardex_salida
from .models import EstadoJornadaBodega, Existencia, JornadaBodega, Movimiento, TipoKardex, TipoMovimiento, TipoUbicacion
from .serializers import ExistenciaSerializer, MovimientoSerializer, MovimientoWriteSerializer
from .services import StockError, aplicar_movimiento, exigir_bodega_abierta, ubicacion_default


class MovimientoPagination(PageNumberPagination):
    page_size = 25


class BodegaOpcionesView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]

    def get(self, request):
        products = Producto.objects.filter(activo=True).order_by("nombre")
        return Response(
            {
                "productos": [
                    {
                        "id": product.id,
                        "nombre": product.nombre,
                        "codigo": product.codigo,
                        "codigo_barra": product.codigo_barra,
                        "unidad": product.unidad,
                        "unidad_label": product.get_unidad_display(),
                        "controla_lote": product.controla_lote,
                    }
                    for product in products
                ]
            }
        )


class ExistenciaListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]
    serializer_class = ExistenciaSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Existencia.objects.select_related("producto", "ubicacion").filter(cantidad__gt=0)
        params = self.request.query_params
        ubicacion_id = (params.get("ubicacion") or params.get("ubicacion_id") or "").strip()
        if ubicacion_id.isdigit():
            return qs.filter(ubicacion_id=int(ubicacion_id))
        if params.get("todas") == "1":
            return qs
        return qs.filter(
            Q(ubicacion__isnull=True)
            | Q(ubicacion__tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO])
        )


class ExistenciaDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso", "operate")]

    def patch(self, request, pk):
        from datetime import date
        from decimal import Decimal, InvalidOperation
        from django.shortcuts import get_object_or_404
        from .models import clave_de

        try:
            exigir_bodega_abierta("editar existencias en bodega")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        with transaction.atomic():
            from django.db.models import Sum

            existencia = get_object_or_404(
                Existencia.objects.select_for_update().select_related("producto", "ubicacion"), pk=pk
            )
            ub_ex = existencia.ubicacion or ubicacion_default()
            prev_global_qty = (
                Existencia.objects.filter(producto=existencia.producto).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            prev_loc_qty = (
                Existencia.objects.filter(producto=existencia.producto, ubicacion=ub_ex).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            old_qty = existencia.cantidad
            old_lote = existencia.lote
            old_vence = existencia.fecha_vencimiento

            if "cantidad" in request.data and request.data["cantidad"] not in (None, ""):
                try:
                    new_qty = Decimal(str(request.data["cantidad"]))
                except (InvalidOperation, TypeError) as exc:
                    raise ValidationError({"cantidad": "Indica una cantidad válida."}) from exc
                if new_qty < 0:
                    raise ValidationError({"cantidad": "La cantidad no puede ser negativa."})
                existencia.cantidad = new_qty

            if "lote" in request.data:
                existencia.lote = (request.data.get("lote") or "").strip()[:40]

            if "fecha_vencimiento" in request.data:
                raw_fecha = request.data.get("fecha_vencimiento")
                if raw_fecha in (None, ""):
                    existencia.fecha_vencimiento = None
                else:
                    try:
                        existencia.fecha_vencimiento = date.fromisoformat(str(raw_fecha)[:10])
                    except ValueError as exc:
                        raise ValidationError({"fecha_vencimiento": "Fecha inválida."}) from exc

            if "codigo_barra" in request.data:
                existencia.codigo_barra = (request.data.get("codigo_barra") or "").strip()[:64]
                if existencia.codigo_barra:
                    existencia.producto.codigo_barra = existencia.codigo_barra
                    existencia.producto.save(update_fields=["codigo_barra"])

            new_clave = clave_de(existencia.lote, existencia.fecha_vencimiento, existencia.ubicacion_id)
            conflict = Existencia.objects.filter(producto=existencia.producto, clave=new_clave).exclude(pk=existencia.pk).first()
            if conflict is not None:
                raise ValidationError({"lote": "Ya existe otro registro en bodega con ese mismo lote y fecha de vencimiento."})

            existencia.clave = new_clave
            existencia.save()

            nota = (request.data.get("nota") or "").strip()
            detail_parts = []
            if existencia.cantidad != old_qty:
                detail_parts.append(f"cantidad {old_qty} → {existencia.cantidad}")
            if existencia.lote != old_lote:
                detail_parts.append(f"lote '{old_lote}' → '{existencia.lote}'")
            if existencia.fecha_vencimiento != old_vence:
                detail_parts.append(f"vence {old_vence} → {existencia.fecha_vencimiento}")
            summary = f"Edición bodega ({', '.join(detail_parts) or 'datos actualizados'})"
            if nota:
                summary = f"{summary}: {nota}"

            diff = existencia.cantidad - old_qty
            cu = costo_vigente_producto(existencia.producto, fallback=existencia.costo_unitario)
            ct = _k_d2(abs(diff) * cu)

            mov_aj = Movimiento.objects.create(
                ubicacion=ub_ex,
                tipo=TipoMovimiento.AJUSTE,
                producto=existencia.producto,
                lote=existencia.lote,
                fecha_vencimiento=existencia.fecha_vencimiento,
                codigo_barra=existencia.codigo_barra,
                cantidad=abs(diff),
                costo_unitario=cu,
                costo_total=ct,
                nota=summary[:200],
                creado_por=request.user,
            )
            if diff > 0:
                registrar_kardex_entrada(
                    producto=existencia.producto,
                    ubicacion=ub_ex,
                    cantidad=diff,
                    costo_unitario=cu,
                    tipo_movimiento=TipoKardex.AJUSTE_ENTRADA,
                    documento=f"AJU-MOV-{mov_aj.id:05d}",
                    lote=existencia.lote,
                    nota=summary[:255],
                    usuario=request.user,
                    recalcular_cpp=False,
                    fallback_global_qty=prev_global_qty,
                    fallback_loc_qty=prev_loc_qty,
                )
            elif diff < 0:
                registrar_kardex_salida(
                    producto=existencia.producto,
                    ubicacion=ub_ex,
                    cantidad=abs(diff),
                    tipo_movimiento=TipoKardex.AJUSTE_SALIDA,
                    documento=f"AJU-MOV-{mov_aj.id:05d}",
                    lote=existencia.lote,
                    nota=summary[:255],
                    usuario=request.user,
                    costo_unitario_override=cu,
                    fallback_global_qty=prev_global_qty,
                    fallback_loc_qty=prev_loc_qty,
                )
            registrar_auditoria(
                usuario=request.user,
                modulo="BODEGA",
                accion="AJUSTE_BODEGA",
                detalle=f"Ajuste en {existencia.producto.nombre}: {summary}",
                referencia=f"AJU-MOV-{mov_aj.id:05d}",
                monto=ct,
                origen="WEB",
            )

            from libros.accounting import registrar_trazabilidad

            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="ajuste_bodega",
                referencia=existencia.producto.codigo or f"EX-{existencia.id}",
                detalle=summary[:200],
                datos_anteriores={
                    "cantidad": str(old_qty),
                    "lote": old_lote,
                    "valor": f"{_k_d2(old_qty * cu):.2f}",
                },
                datos_nuevos={
                    "cantidad": str(existencia.cantidad),
                    "lote": existencia.lote,
                    "costo_unitario": f"{cu:.4f}",
                    "valor": f"{_k_d2(existencia.cantidad * cu):.2f}",
                },
            )

        existencia = Existencia.objects.select_related("producto").get(pk=existencia.pk)
        return Response(ExistenciaSerializer(existencia).data)


class MovimientoListCreateView(generics.ListCreateAPIView):
    pagination_class = MovimientoPagination

    def get_permissions(self):
        return [IsAuthenticated(), require_access("inventario.ingreso")()]

    def get_queryset(self):
        return Movimiento.objects.select_related("producto", "creado_por")

    def get_serializer_class(self):
        if self.request.method == "POST":
            return MovimientoWriteSerializer
        return MovimientoSerializer

    def create(self, request, *args, **kwargs):
        raw_client_uuid = request.data.get("client_uuid")
        client_uuid = None
        if raw_client_uuid not in (None, ""):
            try:
                client_uuid = uuid.UUID(str(raw_client_uuid))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValidationError({"client_uuid": "UUID de cliente inválido."}) from exc
        if client_uuid is not None:
            existing = Movimiento.objects.select_related("producto", "creado_por").filter(client_uuid=client_uuid).first()
            if existing is not None:
                return Response(MovimientoSerializer(existing).data, status=status.HTTP_200_OK)

        write = MovimientoWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        tipo = write.validated_data["tipo"]
        if tipo not in (TipoMovimiento.INGRESO, TipoMovimiento.SALIDA_DANADO):
            raise ValidationError({"tipo": "El movimiento es un ingreso o una salida por dañado."})
        if tipo == TipoMovimiento.INGRESO and not request.user.has_access("inventario.ingreso", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        if tipo == TipoMovimiento.SALIDA_DANADO and not request.user.has_access("inventario.mal_estado", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        try:
            exigir_bodega_abierta("registrar ingresos o salidas en bodega")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        try:
            with transaction.atomic():
                from django.utils import timezone
                from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
                from libros.motor_contable import contabilizar_merma

                try:
                    verificar_periodo_abierto(timezone.localdate(), request.user, "bodega", tipo, "movimiento_bodega")
                except PeriodoCerradoError as exc:
                    raise ValidationError({"detail": exc.message}) from exc

                movimiento = write.save(creado_por=request.user, client_uuid=client_uuid)
            try:
                existencia_res = aplicar_movimiento(movimiento)
            except StockError as exc:
                raise ValidationError({"cantidad": exc.message}) from exc
            if tipo == TipoMovimiento.SALIDA_DANADO:
                contabilizar_merma(movimiento, usuario=request.user)
                registrar_trazabilidad(
                    usuario=request.user,
                    modulo="bodega",
                    accion="merma_autorizada",
                    referencia=f"MERMA-{movimiento.id:05d}",
                    detalle=(
                        f"Merma autorizada de {movimiento.cantidad} {movimiento.producto.unidad_codigo} de "
                        f"{movimiento.producto.nombre} en {movimiento.ubicacion.nombre} "
                        f"(costo unit. L {movimiento.costo_unitario:.4f}, total L {movimiento.costo_total:.2f}). "
                        f"{movimiento.nota}"
                    ).strip()[:500],
                    datos_anteriores={
                        "cantidad": f"{(existencia_res.cantidad + movimiento.cantidad):.3f}",
                    },
                    datos_nuevos={
                        "cantidad": f"{existencia_res.cantidad:.3f}",
                        "merma": f"{movimiento.cantidad:.3f}",
                        "costo_unitario": f"{movimiento.costo_unitario:.4f}",
                        "costo_total": f"{movimiento.costo_total:.2f}",
                    },
                )
            registrar_auditoria(
                usuario=request.user,
                modulo="BODEGA",
                accion=f"MOVIMIENTO_{tipo.upper()}",
                detalle=f"{movimiento.get_tipo_display()}: {movimiento.cantidad} {movimiento.producto.nombre}",
                referencia=f"MOV-{movimiento.id:05d}",
                monto=movimiento.costo_total,
                origen="WEB",
            )
        except IntegrityError as exc:
            if client_uuid is not None:
                existing = Movimiento.objects.select_related("producto", "creado_por").filter(client_uuid=client_uuid).first()
                if existing is not None:
                    return Response(MovimientoSerializer(existing).data, status=status.HTTP_200_OK)
            raise ValidationError({"detail": "Conflicto de integridad al registrar el movimiento."}) from exc
        movimiento = Movimiento.objects.select_related("producto", "creado_por").get(pk=movimiento.pk)
        return Response(MovimientoSerializer(movimiento).data, status=status.HTTP_201_CREATED)


class MermasDanadosView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]

    def get(self, request):
        from decimal import Decimal, InvalidOperation
        from distribucion.models import Carga, EstadoCarga, RetornoLinea
        from .models import SolicitudAjusteInventario

        ruta_label_map = {"olanchito": "Olanchito", "valle_arriba": "Valle Arriba"}
        mermas_ruta = []

        for rl in (
            RetornoLinea.objects.filter(danado__gt=0)
            .select_related("retorno__carga__vehiculo__vendedor", "retorno__creado_por", "linea__producto")
            .order_by("-retorno__creado_en", "-id")[:100]
        ):
            carga = rl.retorno.carga
            vendedor = carga.vehiculo.vendedor
            ruta_eff = carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada
            mermas_ruta.append(
                {
                    "id": f"ret-{rl.id}",
                    "carga_id": carga.id,
                    "vehiculo": carga.vehiculo.nombre,
                    "producto_id": rl.linea.producto_id,
                    "codigo": rl.linea.producto.codigo or "",
                    "producto": rl.linea.producto.nombre,
                    "unidad": rl.linea.producto.unidad,
                    "cantidad": f"{rl.danado:.3f}",
                    "vendedor": (vendedor.get_full_name().strip() or vendedor.username) if vendedor else "Sin asignar",
                    "ruta": ruta_label_map.get(ruta_eff, ruta_eff or "Sin ruta"),
                    "fecha": carga.fecha.isoformat(),
                    "motivo": "Dañado / merma en retorno físico",
                    "estado": "Registrado en retorno",
                }
            )

        for carga in (
            Carga.objects.filter(estado=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO)
            .select_related("vehiculo__vendedor")
            .order_by("-fecha", "-id")[:50]
        ):
            if not isinstance(carga.declaracion_regreso, dict):
                continue
            vendedor = carga.vehiculo.vendedor
            ruta_eff = carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada
            for idx, d in enumerate(carga.declaracion_regreso.get("danados") or []):
                if not isinstance(d, dict):
                    continue
                try:
                    qty = Decimal(str(d.get("cantidad") or 0))
                except (InvalidOperation, TypeError):
                    qty = Decimal("0")
                if qty <= 0:
                    continue
                mermas_ruta.append(
                    {
                        "id": f"dec-{carga.id}-{idx}",
                        "carga_id": carga.id,
                        "vehiculo": carga.vehiculo.nombre,
                        "producto_id": d.get("producto_id"),
                        "codigo": d.get("codigo") or "",
                        "producto": d.get("producto") or d.get("nombre") or "Producto declarado",
                        "unidad": d.get("unidad") or "unidad",
                        "cantidad": f"{qty:.3f}",
                        "vendedor": (vendedor.get_full_name().strip() or vendedor.username) if vendedor else "Sin asignar",
                        "ruta": ruta_label_map.get(ruta_eff, ruta_eff or "Sin ruta"),
                        "fecha": carga.fecha.isoformat(),
                        "motivo": (d.get("motivo") or "Declarado por vendedor al finalizar ruta").strip(),
                        "estado": "Pendiente chequeo físico",
                    }
                )

        movs = (
            Movimiento.objects.filter(tipo=TipoMovimiento.SALIDA_DANADO)
            .select_related("producto", "creado_por", "ubicacion")
            .order_by("-creado_en", "-id")[:100]
        )
        movimientos_danado = [
            {
                "id": m.id,
                "codigo": m.producto.codigo or "",
                "producto": m.producto.nombre,
                "unidad": m.producto.unidad,
                "cantidad": f"{m.cantidad:.3f}",
                "costo_unitario": f"{m.costo_unitario:.4f}",
                "costo_total": f"{m.costo_total:.2f}",
                "ubicacion": m.ubicacion.nombre if m.ubicacion_id else "Bodega Principal",
                "usuario": (m.creado_por.get_full_name().strip() or m.creado_por.username) if m.creado_por_id else "Sistema",
                "nota": m.nota,
                "fecha": m.creado_en.isoformat(),
            }
            for m in movs
        ]

        ajustes = (
            SolicitudAjusteInventario.objects.select_related(
                "existencia__producto", "existencia__ubicacion", "solicitado_por", "resuelto_por"
            )
            .order_by("-creado_en", "-id")[:100]
        )
        solicitudes_ajuste = [
            {
                "id": a.id,
                "codigo": a.existencia.producto.codigo or "",
                "producto": a.existencia.producto.nombre,
                "unidad": a.existencia.producto.unidad,
                "ubicacion": a.existencia.ubicacion.nombre if a.existencia.ubicacion_id else "Bodega Principal",
                "cantidad_actual": f"{a.cantidad_actual:.3f}",
                "cantidad_propuesta": f"{a.cantidad_propuesta:.3f}",
                "diferencia": f"{a.diferencia:.3f}",
                "motivo": a.motivo,
                "estado": a.estado,
                "estado_label": a.get_estado_display(),
                "solicitante": (
                    (a.solicitado_por.get_full_name().strip() or a.solicitado_por.username)
                    if a.solicitado_por_id
                    else "Bodega"
                ),
                "creado_en": a.creado_en.isoformat(),
            }
            for a in ajustes
        ]
        pendientes_ajuste_count = sum(1 for a in solicitudes_ajuste if a["estado"] == "pendiente_aprobacion")

        return Response(
            {
                "total_count": len(mermas_ruta) + len(movimientos_danado),
                "mermas_ruta_count": len(mermas_ruta),
                "movimientos_danado_count": len(movimientos_danado),
                "pendientes_ajuste_count": pendientes_ajuste_count,
                "mermas_ruta": mermas_ruta,
                "movimientos_danado": movimientos_danado,
                "solicitudes_ajuste": solicitudes_ajuste,
            }
        )


def _serialize_jornada_bodega(jornada: JornadaBodega | None):
    if jornada is None:
        return None
    return {
        "id": jornada.id,
        "fecha": jornada.fecha.isoformat(),
        "estado": jornada.estado,
        "abierta_por": (
            (jornada.abierta_por.get_full_name().strip() or jornada.abierta_por.username)
            if jornada.abierta_por_id
            else ""
        ),
        "abierta_en": jornada.abierta_en.isoformat(),
        "cerrada_por": (
            (jornada.cerrada_por.get_full_name().strip() or jornada.cerrada_por.username)
            if jornada.cerrada_por_id
            else ""
        ),
        "cerrada_en": jornada.cerrada_en.isoformat() if jornada.cerrada_en else None,
    }


class JornadaBodegaView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]

    def get(self, request):
        today = timezone.localdate()
        jornada = (
            JornadaBodega.objects.filter(estado=EstadoJornadaBodega.ABIERTA)
            .select_related("abierta_por", "cerrada_por")
            .order_by("-abierta_en", "-id")
            .first()
        )
        if jornada is None:
            jornada = (
                JornadaBodega.objects.filter(fecha=today)
                .select_related("abierta_por", "cerrada_por")
                .order_by("-id")
                .first()
            )
        return Response(
            {
                "estado": jornada.estado if jornada else EstadoJornadaBodega.CERRADA,
                "jornada": _serialize_jornada_bodega(jornada),
            }
        )


class JornadaBodegaAbrirView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso", "operate")]

    def post(self, request):
        abierta = JornadaBodega.objects.filter(estado=EstadoJornadaBodega.ABIERTA).first()
        if abierta is not None:
            return Response(
                {"detail": "Ya existe una jornada de bodega abierta."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        jornada = JornadaBodega.objects.create(
            fecha=timezone.localdate(),
            abierta_por=request.user,
            estado=EstadoJornadaBodega.ABIERTA,
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="BODEGA",
            accion="JORNADA_ABIERTA",
            detalle=f"Jornada de bodega abierta para {jornada.fecha:%Y-%m-%d}.",
            referencia=f"JORNADA-{jornada.id}",
        )
        return Response(_serialize_jornada_bodega(jornada), status=status.HTTP_201_CREATED)


class JornadaBodegaCerrarView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso", "operate")]

    def post(self, request):
        jornada = (
            JornadaBodega.objects.filter(estado=EstadoJornadaBodega.ABIERTA)
            .order_by("-abierta_en", "-id")
            .first()
        )
        if jornada is None:
            return Response(
                {"detail": "No hay una jornada de bodega abierta para cerrar."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        jornada.estado = EstadoJornadaBodega.CERRADA
        jornada.cerrada_por = request.user
        jornada.cerrada_en = timezone.now()
        jornada.save(update_fields=["estado", "cerrada_por", "cerrada_en"])
        registrar_auditoria(
            usuario=request.user,
            modulo="BODEGA",
            accion="JORNADA_CERRADA",
            detalle=f"Jornada de bodega cerrada ({jornada.fecha:%Y-%m-%d}).",
            referencia=f"JORNADA-{jornada.id}",
        )
        return Response(_serialize_jornada_bodega(jornada))
