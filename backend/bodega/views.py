from django.db import transaction
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access
from productos.models import Producto

from .kardex import _d2 as _k_d2, costo_vigente_producto, registrar_kardex_entrada, registrar_kardex_salida
from .models import Existencia, Movimiento, TipoKardex, TipoMovimiento
from .serializers import ExistenciaSerializer, MovimientoSerializer, MovimientoWriteSerializer
from .services import StockError, aplicar_movimiento, ubicacion_default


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
        return Existencia.objects.select_related("producto").filter(cantidad__gt=0)


class ExistenciaDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso", "operate")]

    def patch(self, request, pk):
        from datetime import date
        from decimal import Decimal, InvalidOperation
        from django.shortcuts import get_object_or_404
        from .models import clave_de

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
        write = MovimientoWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        tipo = write.validated_data["tipo"]
        if tipo not in (TipoMovimiento.INGRESO, TipoMovimiento.SALIDA_DANADO):
            raise ValidationError({"tipo": "El movimiento es un ingreso o una salida por dañado."})
        if tipo == TipoMovimiento.INGRESO and not request.user.has_access("inventario.ingreso", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        if tipo == TipoMovimiento.SALIDA_DANADO and not request.user.has_access("inventario.mal_estado", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        with transaction.atomic():
            from django.utils import timezone
            from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
            from libros.motor_contable import contabilizar_merma

            try:
                verificar_periodo_abierto(timezone.localdate(), request.user, "bodega", tipo, "movimiento_bodega")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc

            movimiento = write.save(creado_por=request.user)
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
        movimiento = Movimiento.objects.select_related("producto", "creado_por").get(pk=movimiento.pk)
        return Response(MovimientoSerializer(movimiento).data, status=status.HTTP_201_CREATED)
