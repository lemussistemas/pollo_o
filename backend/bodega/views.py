from decimal import Decimal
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
from .models import (
    EstadoJornadaBodega,
    Existencia,
    JornadaBodega,
    ManifiestoBodegaSeca,
    ManifiestoBodegaSecaLinea,
    Movimiento,
    StockBodega,
    TipoKardex,
    TipoMovimiento,
    TipoUbicacion,
    Ubicacion,
)
from .serializers import (
    ExistenciaSerializer,
    IngresoRapidoLoteSerializer,
    ManifiestoBodegaSecaSerializer,
    MovimientoSerializer,
    MovimientoWriteSerializer,
    StockBodegaSerializer,
)
from .services import (
    StockError,
    aplicar_movimiento,
    asegurar_tres_bodegas,
    exigir_bodega_abierta,
    ubicacion_bodega_seca,
    ubicacion_default,
    validar_regla_termica,
    verificar_stock_minimo,
)


class MovimientoPagination(PageNumberPagination):
    page_size = 25


class BodegaOpcionesView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]

    def get(self, request):
        from accounts.permissions import filtrar_queryset_por_ubicacion

        bodegas = filtrar_queryset_por_ubicacion(asegurar_tres_bodegas(), request.user, "id")
        products = (
            Producto.objects.filter(activo=True)
            .select_related("bodega_asignada")
            .prefetch_related("codigos_barra")
            .order_by("nombre")
        )
        return Response(
            {
                "ubicaciones": [
                    {
                        "id": u.id,
                        "codigo": u.codigo,
                        "nombre": u.nombre,
                        "tipo": u.tipo,
                        "tipo_label": u.get_tipo_display(),
                    }
                    for u in bodegas
                ],
                "productos": [
                    {
                        "id": product.id,
                        "nombre": product.nombre,
                        "codigo": product.codigo,
                        "codigo_barra": product.codigo_barra,
                        "codigos_barra": [
                            {
                                "id": cb.id,
                                "codigo": cb.codigo,
                                "tipo_empaque": cb.tipo_empaque,
                                "factor_conversion": f"{cb.factor_conversion:.3f}",
                                "es_principal": cb.es_principal,
                            }
                            for cb in product.codigos_barra.all()
                            if cb.activo
                        ],
                        "unidad": product.unidad,
                        "unidad_label": product.get_unidad_display(),
                        "controla_lote": product.controla_lote,
                        "bodega_asignada_id": product.bodega_asignada_id,
                        "bodega_asignada_nombre": product.bodega_asignada.nombre if product.bodega_asignada_id else "",
                        "bodega_asignada_tipo": product.bodega_asignada.tipo if product.bodega_asignada_id else "",
                    }
                    for product in products
                ],
            }
        )


class ExistenciaListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]
    serializer_class = ExistenciaSerializer
    pagination_class = None

    def get_queryset(self):
        from accounts.permissions import filtrar_queryset_por_ubicacion, validar_acceso_ubicacion

        qs = Existencia.objects.select_related("producto", "ubicacion").filter(cantidad__gt=0)
        qs = filtrar_queryset_por_ubicacion(qs, self.request.user, "ubicacion_id")
        params = self.request.query_params
        ubicacion_id = (params.get("ubicacion") or params.get("ubicacion_id") or "").strip()
        if ubicacion_id.isdigit():
            validar_acceso_ubicacion(self.request.user, int(ubicacion_id), operar=False)
            return qs.filter(ubicacion_id=int(ubicacion_id))
        ubicacion_tipo = (params.get("ubicacion_tipo") or "").strip()
        if ubicacion_tipo:
            return qs.filter(ubicacion__tipo=ubicacion_tipo)
        if params.get("todas") == "1":
            return qs
        return qs.filter(
            Q(ubicacion__isnull=True)
            | Q(
                ubicacion__tipo__in=[
                    TipoUbicacion.BODEGA_PRINCIPAL,
                    TipoUbicacion.CUARTO_FRIO,
                    TipoUbicacion.BODEGA_SECA,
                ]
            )
        )

    def get_serializer_context(self):
        from django.db.models import Sum

        ctx = super().get_serializer_context()
        stocks_bodega = list(StockBodega.objects.all())
        ctx["stock_minimo_map"] = {
            (sb.producto_id, sb.ubicacion_id): sb.stock_minimo
            for sb in stocks_bodega
            if sb.stock_minimo is not None and sb.stock_minimo > 0
        }
        ctx["stock_maximo_map"] = {
            (sb.producto_id, sb.ubicacion_id): sb.stock_maximo
            for sb in stocks_bodega
            if sb.stock_maximo is not None
        }
        ctx["total_ubicacion_map"] = {
            (row["producto_id"], row["ubicacion_id"]): row["total"]
            for row in Existencia.objects.filter(cantidad__gt=0)
            .values("producto_id", "ubicacion_id")
            .annotate(total=Sum("cantidad"))
        }
        return ctx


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
            from accounts.permissions import validar_acceso_ubicacion

            existencia = get_object_or_404(
                Existencia.objects.select_for_update().select_related("producto", "ubicacion"), pk=pk
            )
            ub_ex = existencia.ubicacion or ubicacion_default()
            validar_acceso_ubicacion(request.user, ub_ex.id, operar=True)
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
                if new_qty != old_qty:
                    if not request.user.has_access("inventario.ingreso", "full"):
                        raise PermissionDenied(
                            "Solo Gerencia o Administración puede modificar la cantidad directamente en bodega."
                        )
                    nota_motivo = (request.data.get("nota") or "").strip()
                    if len(nota_motivo) < 5:
                        raise ValidationError(
                            {"nota": "Indica un motivo obligatorio (mínimo 5 caracteres) para modificar la cantidad."}
                        )
                existencia.cantidad = new_qty

            if "lote" in request.data:
                existencia.lote = (request.data.get("lote") or "").strip()[:40]

            if "fecha_vencimiento" in request.data:
                raw_fecha = request.data.get("fecha_vencimiento")
                if raw_fecha in (None, ""):
                    existencia.fecha_vencimiento = None
                else:
                    try:
                        parsed_fecha = date.fromisoformat(str(raw_fecha)[:10])
                    except ValueError as exc:
                        raise ValidationError({"fecha_vencimiento": "Fecha inválida."}) from exc
                    if parsed_fecha < timezone.localdate():
                        raise ValidationError({"fecha_vencimiento": "La fecha de vencimiento ya pasó."})
                    existencia.fecha_vencimiento = parsed_fecha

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
            verificar_stock_minimo(
                existencia.producto,
                ub_ex,
                origen="ajuste",
                referencia=f"AJU-MOV-{mov_aj.id:05d}",
                usuario=request.user,
            )

        existencia = Existencia.objects.select_related("producto", "ubicacion").get(pk=existencia.pk)
        return Response(ExistenciaSerializer(existencia).data)


class MovimientoListCreateView(generics.ListCreateAPIView):
    pagination_class = MovimientoPagination

    def get_permissions(self):
        return [IsAuthenticated(), require_access("inventario.ingreso")()]

    def get_queryset(self):
        from accounts.permissions import filtrar_queryset_por_ubicacion

        qs = Movimiento.objects.select_related("producto", "creado_por", "ubicacion")
        return filtrar_queryset_por_ubicacion(qs, self.request.user, "ubicacion_id")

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
        from accounts.permissions import validar_acceso_ubicacion

        ubic_obj = write.validated_data.get("ubicacion") or ubicacion_default()
        validar_acceso_ubicacion(request.user, ubic_obj.id, operar=True)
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


class IngresoRapidoLoteView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]

    @transaction.atomic
    def post(self, request):
        if not request.user.has_access("inventario.ingreso", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")

        serializer = IngresoRapidoLoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        from accounts.permissions import validar_acceso_ubicacion
        from libros.accounting import PeriodoCerradoError, verificar_periodo_abierto

        ubic_obj = data.get("ubicacion") or ubicacion_default()
        validar_acceso_ubicacion(request.user, ubic_obj.id, operar=True)

        try:
            exigir_bodega_abierta("registrar ingresos en bodega")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        tipo = data["tipo_movimiento"]
        try:
            verificar_periodo_abierto(timezone.localdate(), request.user, "bodega", tipo, "movimiento_bodega")
        except PeriodoCerradoError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        producto = data["producto"]
        lote = data["lote"]
        fecha_vencimiento = data["fecha_vencimiento"]
        nota = data["nota"]
        estado_default = data["estado_temperatura"]

        total_peso_etiqueta = Decimal("0.000")
        total_peso_real = Decimal("0.000")
        diferencia_total = Decimal("0.000")
        ids = []

        for item in data["items"]:
            peso_etiqueta = item.get("peso_etiqueta")
            peso_real = item.get("peso_real")
            estado_item = item.get("estado_temperatura") or estado_default
            cantidad = item["cantidad"]

            movimiento = Movimiento.objects.create(
                ubicacion=ubic_obj,
                tipo=tipo,
                producto=producto,
                lote=lote,
                fecha_vencimiento=fecha_vencimiento,
                codigo_barra=item["codigo_barra"],
                cantidad=cantidad,
                peso_etiqueta=peso_etiqueta,
                peso_real=peso_real,
                estado_temperatura=estado_item,
                nota=nota,
                creado_por=request.user,
            )
            try:
                aplicar_movimiento(movimiento)
            except StockError as exc:
                raise ValidationError({"detail": exc.message}) from exc

            ids.append(movimiento.id)
            if peso_etiqueta is not None:
                total_peso_etiqueta += peso_etiqueta
            if peso_real is not None:
                total_peso_real += peso_real
            if movimiento.diferencia_peso is not None:
                diferencia_total += movimiento.diferencia_peso

        registrar_auditoria(
            usuario=request.user,
            modulo="BODEGA",
            accion="INGRESO_RAPIDO_LOTE",
            detalle=(
                f"Ingreso rápido de {len(ids)} cajas de {producto.nombre} en {ubic_obj.nombre} "
                f"(peso real total: {total_peso_real:.3f}, peso etiqueta total: {total_peso_etiqueta:.3f})"
            ),
            referencia=f"LOTE-{ids[0]:05d}" if ids else "",
            origen="WEB",
        )

        return Response(
            {
                "cajas_registradas": len(ids),
                "total_peso_etiqueta": total_peso_etiqueta.quantize(Decimal("0.001")),
                "total_peso_real": total_peso_real.quantize(Decimal("0.001")),
                "diferencia_total": diferencia_total.quantize(Decimal("0.001")),
                "ids": ids,
            },
            status=status.HTTP_201_CREATED,
        )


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
                "diferencia": f"{(a.cantidad_propuesta - a.cantidad_actual):.3f}",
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


class StockMinimoListUpsertView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]

    def get(self, request):
        qs = StockBodega.objects.select_related("producto", "ubicacion").order_by("ubicacion__nombre", "producto__nombre")
        ubicacion_id = (request.query_params.get("ubicacion_id") or "").strip()
        producto_id = (request.query_params.get("producto_id") or "").strip()
        if ubicacion_id.isdigit():
            qs = qs.filter(ubicacion_id=int(ubicacion_id))
        if producto_id.isdigit():
            qs = qs.filter(producto_id=int(producto_id))
        return Response({"results": StockBodegaSerializer(qs, many=True).data})

    def post(self, request):
        if not request.user.has_access("inventario.ingreso", "operate"):
            raise PermissionDenied("No tienes permiso para configurar stock mínimo.")
        from decimal import Decimal, InvalidOperation
        from django.shortcuts import get_object_or_404

        producto_id = request.data.get("producto_id") or request.data.get("producto")
        ubicacion_id = request.data.get("ubicacion_id") or request.data.get("ubicacion")
        raw_min = request.data.get("stock_minimo")
        raw_max = request.data.get("stock_maximo")
        if not producto_id or not ubicacion_id:
            raise ValidationError({"detail": "Debes indicar producto_id y ubicacion_id."})
        try:
            stock_min = Decimal(str(raw_min))
        except (InvalidOperation, TypeError) as exc:
            raise ValidationError({"stock_minimo": "Indica un stock mínimo válido."}) from exc
        if stock_min < 0:
            raise ValidationError({"stock_minimo": "El stock mínimo no puede ser negativo."})

        stock_max = None
        if raw_max is not None and str(raw_max).strip() != "":
            try:
                stock_max = Decimal(str(raw_max))
            except (InvalidOperation, TypeError) as exc:
                raise ValidationError({"stock_maximo": "Indica un stock máximo válido."}) from exc
            if stock_max < 0:
                raise ValidationError({"stock_maximo": "El stock máximo no puede ser negativo."})
            if stock_max < stock_min:
                raise ValidationError({"stock_maximo": "El stock máximo debe ser mayor o igual al stock mínimo."})

        producto = get_object_or_404(Producto, pk=producto_id)
        ubicacion = get_object_or_404(Ubicacion, pk=ubicacion_id)
        sb, _ = StockBodega.objects.update_or_create(
            producto=producto,
            ubicacion=ubicacion,
            defaults={"stock_minimo": stock_min, "stock_maximo": stock_max},
        )
        if producto.bodega_asignada_id in (None, ubicacion.id):
            producto.stock_minimo = stock_min
            producto.minima = stock_min
            producto.stock_maximo = stock_max
            producto.save(update_fields=["stock_minimo", "minima", "stock_maximo", "actualizado_en"])
        verificar_stock_minimo(
            producto,
            ubicacion,
            origen="configuracion",
            referencia=f"MIN-{producto.id}-{ubicacion.id}",
            usuario=request.user,
        )
        sb = StockBodega.objects.select_related("producto", "ubicacion").get(pk=sb.pk)
        return Response(StockBodegaSerializer(sb).data, status=status.HTTP_200_OK)


class ManifiestoBodegaSecaListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso")]

    def get(self, request):
        qs = (
            ManifiestoBodegaSeca.objects.select_related("ubicacion", "creado_por")
            .prefetch_related("lineas__producto")
            .order_by("-fecha", "-id")[:100]
        )
        return Response({"results": ManifiestoBodegaSecaSerializer(qs, many=True).data})

    def post(self, request):
        if not request.user.has_access("inventario.ingreso", "operate"):
            raise PermissionDenied("No tienes permiso para registrar manifiestos en Bodega Seca.")
        from datetime import date
        from decimal import Decimal, InvalidOperation

        try:
            exigir_bodega_abierta("registrar manifiesto en Bodega Seca")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        numero = (request.data.get("numero_manifiesto") or "").strip()
        proveedor = (request.data.get("proveedor_origen") or "").strip()
        nota = (request.data.get("nota") or "").strip()[:255]
        raw_fecha = request.data.get("fecha")
        if not numero:
            raise ValidationError({"numero_manifiesto": "Indica el número de manifiesto."})
        if not proveedor:
            raise ValidationError({"proveedor_origen": "Indica el proveedor u origen del manifiesto."})
        if ManifiestoBodegaSeca.objects.filter(numero_manifiesto__iexact=numero).exists():
            raise ValidationError({"numero_manifiesto": f"Ya existe un manifiesto con el número '{numero}'."})

        if raw_fecha in (None, ""):
            fecha = timezone.localdate()
        else:
            try:
                fecha = date.fromisoformat(str(raw_fecha)[:10])
            except ValueError as exc:
                raise ValidationError({"fecha": "Fecha inválida."}) from exc

        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or len(raw_lineas) == 0:
            raise ValidationError({"lineas": "Agrega al menos un producto al manifiesto."})

        ub_seca = ubicacion_bodega_seca()
        productos_map = {p.id: p for p in Producto.objects.filter(activo=True).select_related("bodega_asignada")}
        lineas_limpias = []
        for idx, item in enumerate(raw_lineas, start=1):
            pid = item.get("producto_id") or item.get("producto")
            try:
                pid_int = int(pid)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"lineas": f"Producto inválido en línea {idx}."}) from exc
            prod = productos_map.get(pid_int)
            if prod is None:
                raise ValidationError({"lineas": f"Producto no encontrado en línea {idx}."})
            try:
                validar_regla_termica(prod, ub_seca)
            except StockError as exc:
                raise ValidationError({"lineas": f"Línea {idx}: {exc.message}"}) from exc
            try:
                qty = Decimal(str(item.get("cantidad")))
            except (InvalidOperation, TypeError) as exc:
                raise ValidationError({"lineas": f"Cantidad inválida en línea {idx}."}) from exc
            if qty <= 0:
                raise ValidationError({"lineas": f"La cantidad debe ser mayor que cero en línea {idx}."})

            raw_cu = item.get("costo_unitario")
            if raw_cu not in (None, ""):
                try:
                    cu = Decimal(str(raw_cu))
                except (InvalidOperation, TypeError) as exc:
                    raise ValidationError({"lineas": f"Costo inválido en línea {idx}."}) from exc
                if cu < 0:
                    raise ValidationError({"lineas": f"El costo no puede ser negativo en línea {idx}."})
            else:
                cu = prod.costo_referencia or Decimal("0.0000")

            lote = (item.get("lote") or "").strip()[:40]
            raw_vence = item.get("fecha_vencimiento")
            vence = None
            if raw_vence not in (None, ""):
                try:
                    vence = date.fromisoformat(str(raw_vence)[:10])
                except ValueError as exc:
                    raise ValidationError({"lineas": f"Fecha de vencimiento inválida en línea {idx}."}) from exc
                if vence < timezone.localdate():
                    raise ValidationError({"lineas": f"La fecha de vencimiento en línea {idx} ya pasó."})

            lineas_limpias.append((prod, qty, cu, lote, vence))

        with transaction.atomic():
            from libros.accounting import registrar_trazabilidad

            manifiesto = ManifiestoBodegaSeca.objects.create(
                numero_manifiesto=numero,
                fecha=fecha,
                proveedor_origen=proveedor,
                ubicacion=ub_seca,
                nota=nota,
                creado_por=request.user,
            )
            doc_ref = f"MAN-{manifiesto.numero_manifiesto}"
            for prod, qty, cu, lote, vence in lineas_limpias:
                ManifiestoBodegaSecaLinea.objects.create(
                    manifiesto=manifiesto,
                    producto=prod,
                    cantidad=qty,
                    costo_unitario=cu,
                    lote=lote,
                    fecha_vencimiento=vence,
                )
                mov = Movimiento.objects.create(
                    ubicacion=ub_seca,
                    tipo=TipoMovimiento.INGRESO,
                    producto=prod,
                    lote=lote,
                    fecha_vencimiento=vence,
                    codigo_barra=prod.codigo_barra or "",
                    cantidad=qty,
                    costo_unitario=cu,
                    nota=f"Manifiesto {manifiesto.numero_manifiesto} · {proveedor}"[:200],
                    creado_por=request.user,
                )
                aplicar_movimiento(
                    mov,
                    registrar_kardex=True,
                    kardex_tipo=TipoKardex.INGRESO,
                    documento=doc_ref,
                    recalcular_cpp=bool(cu > 0),
                )

            registrar_auditoria(
                usuario=request.user,
                modulo="BODEGA",
                accion="MANIFIESTO_BODEGA_SECA",
                detalle=f"Ingreso de Manifiesto {manifiesto.numero_manifiesto} ({proveedor}) con {len(lineas_limpias)} línea(s) a Bodega Seca.",
                referencia=doc_ref,
                origen="WEB",
            )
            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="manifiesto_bodega_seca",
                referencia=doc_ref,
                detalle=f"Manifiesto {manifiesto.numero_manifiesto} desde {proveedor} ingresado a Bodega Seca.",
                datos_nuevos={
                    "numero_manifiesto": manifiesto.numero_manifiesto,
                    "proveedor_origen": proveedor,
                    "lineas": len(lineas_limpias),
                },
            )

        manifiesto = (
            ManifiestoBodegaSeca.objects.select_related("ubicacion", "creado_por")
            .prefetch_related("lineas__producto")
            .get(pk=manifiesto.pk)
        )
        return Response(ManifiestoBodegaSecaSerializer(manifiesto).data, status=status.HTTP_201_CREATED)


class RegistroTemperaturaListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), require_access("inventario.ingreso", "operate")()]
        return [IsAuthenticated(), require_access("inventario.ingreso", "view")()]

    def get(self, request):
        from .models import RegistroTemperatura

        qs = RegistroTemperatura.objects.select_related("ubicacion", "registrado_por").all()
        ubicacion_id = (request.query_params.get("ubicacion_id") or "").strip()
        if ubicacion_id.isdigit():
            qs = qs.filter(ubicacion_id=int(ubicacion_id))
        return Response(
            [
                {
                    "id": r.id,
                    "ubicacion_id": r.ubicacion_id,
                    "ubicacion_nombre": r.ubicacion.nombre,
                    "temperatura_c": str(r.temperatura_c),
                    "rango_min": str(r.rango_min),
                    "rango_max": str(r.rango_max),
                    "fuera_de_rango": r.fuera_de_rango,
                    "observacion": r.observacion,
                    "registrado_por": (
                        (r.registrado_por.get_full_name().strip() or r.registrado_por.username)
                        if r.registrado_por_id
                        else ""
                    ),
                    "registrado_en": r.registrado_en.isoformat(),
                }
                for r in qs[:100]
            ]
        )

    def post(self, request):
        from decimal import Decimal, InvalidOperation
        from django.shortcuts import get_object_or_404
        from accounts.alertas_service import evaluar_alertas_sistema
        from accounts.permissions import validar_acceso_ubicacion
        from .models import RegistroTemperatura, Ubicacion

        ubicacion_id = request.data.get("ubicacion_id")
        if not ubicacion_id:
            raise ValidationError({"ubicacion_id": "La ubicación es obligatoria."})
        ubicacion = get_object_or_404(Ubicacion, pk=ubicacion_id, activa=True)
        validar_acceso_ubicacion(request.user, ubicacion.id, operar=True)

        try:
            temperatura_c = Decimal(str(request.data.get("temperatura_c")))
            rango_min = Decimal(str(request.data.get("rango_min", "-2.00")))
            rango_max = Decimal(str(request.data.get("rango_max", "4.00")))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError({"temperatura_c": "Ingresa valores numéricos válidos."}) from exc

        reg = RegistroTemperatura.objects.create(
            ubicacion=ubicacion,
            temperatura_c=temperatura_c,
            rango_min=rango_min,
            rango_max=rango_max,
            observacion=str(request.data.get("observacion") or "").strip()[:255],
            registrado_por=request.user,
        )
        if reg.fuera_de_rango:
            evaluar_alertas_sistema()
        return Response(
            {
                "id": reg.id,
                "ubicacion_id": reg.ubicacion_id,
                "ubicacion_nombre": ubicacion.nombre,
                "temperatura_c": str(reg.temperatura_c),
                "rango_min": str(reg.rango_min),
                "rango_max": str(reg.rango_max),
                "fuera_de_rango": reg.fuera_de_rango,
                "observacion": reg.observacion,
                "registrado_en": reg.registrado_en.isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )
