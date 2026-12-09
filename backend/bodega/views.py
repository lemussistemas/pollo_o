from django.db import transaction
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access
from productos.models import Producto

from .models import Existencia, Movimiento, TipoMovimiento
from .serializers import ExistenciaSerializer, MovimientoSerializer, MovimientoWriteSerializer
from .services import StockError, aplicar_movimiento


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
            existencia = get_object_or_404(Existencia.objects.select_for_update().select_related("producto"), pk=pk)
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

            new_clave = clave_de(existencia.lote, existencia.fecha_vencimiento)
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

            Movimiento.objects.create(
                tipo=TipoMovimiento.AJUSTE,
                producto=existencia.producto,
                lote=existencia.lote,
                fecha_vencimiento=existencia.fecha_vencimiento,
                codigo_barra=existencia.codigo_barra,
                cantidad=abs(existencia.cantidad - old_qty),
                nota=summary[:200],
                creado_por=request.user,
            )
            from libros.accounting import registrar_trazabilidad

            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="ajuste_bodega",
                referencia=existencia.producto.codigo or str(existencia.id),
                detalle=summary[:200],
                datos_anteriores={"cantidad": str(old_qty), "lote": old_lote},
                datos_nuevos={"cantidad": str(existencia.cantidad), "lote": existencia.lote},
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
            movimiento = write.save(creado_por=request.user)
            try:
                aplicar_movimiento(movimiento)
            except StockError as exc:
                raise ValidationError({"cantidad": exc.message}) from exc
        movimiento = Movimiento.objects.select_related("producto", "creado_por").get(pk=movimiento.pk)
        return Response(MovimientoSerializer(movimiento).data, status=status.HTTP_201_CREATED)
