import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from bodega.models import Existencia
from bodega.services import StockError, existencias_bodega_fefo
from distribucion.models import (
    Carga,
    CargaLinea,
    EstadoCarga,
    MovimientoVehiculo,
    Retorno,
    TipoMovimientoVehiculo,
)
from distribucion.services import agregar_linea
from facturacion.services import en_camion
from productos.models import Producto

from .views_auth import _assigned_vehicle, _require_mobile_access


def _serialize_transfer(carga):
    from productos.views import ensure_niveles_precio

    niveles = ensure_niveles_precio()
    lineas = []
    for line in carga.lineas.select_related("producto__categoria").all():
        despachado, vendido, disponible = en_camion(line)
        piso = line.producto.calcular_precio_piso(niveles)
        lineas.append(
            {
                "carga_linea_id": line.id,
                "producto_id": line.producto_id,
                "codigo": line.producto.codigo,
                "descripcion": line.producto.nombre,
                "categoria_nombre": line.producto.categoria.nombre if line.producto.categoria_id else "",
                "unidad": line.producto.unidad,
                "unidad_medida": line.producto.unidad_codigo,
                "lote": line.lote,
                "fecha_vencimiento": line.fecha_vencimiento.isoformat() if line.fecha_vencimiento else None,
                "cantidad_cargada": f"{line.cantidad:.3f}",
                "despachado": f"{despachado:.3f}",
                "vendido": f"{vendido:.3f}",
                "disponible": f"{disponible:.3f}",
                "precio_vigente": f"{line.producto.precio_base:.2f}",
                "precio_minimo": f"{piso:.2f}",
                "precios_niveles": line.producto.calcular_niveles_protegidos(niveles),
            }
        )
    return {
        "transfer_id": carga.id,
        "mobile_uuid": str(carga.mobile_uuid) if carga.mobile_uuid else None,
        "bodega_origen": "Bodega Principal",
        "vehiculo": {
            "id": carga.vehiculo_id,
            "codigo": carga.vehiculo.codigo,
            "nombre": carga.vehiculo.nombre,
        },
        "vendedor": (
            {
                "id": carga.vehiculo.vendedor_id,
                "nombre": carga.vehiculo.vendedor.get_full_name().strip() or carga.vehiculo.vendedor.username,
            }
            if carga.vehiculo.vendedor_id
            else None
        ),
        "fecha": carga.fecha.isoformat(),
        "estado": carga.estado,
        "ruta_autorizada": carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada,
        "modalidad_jornada": carga.modalidad_jornada,
        "origen": carga.origen,
        "finish_uuid": str(carga.finish_uuid) if carga.finish_uuid else None,
        "confirmada_en": carga.confirmada_en.isoformat() if carga.confirmada_en else None,
        "chequeo_salida_aprobado": carga.chequeo_salida_aprobado,
        "chequeo_salida_en": carga.chequeo_salida_en.isoformat() if carga.chequeo_salida_en else None,
        "regreso_declarado_en": carga.regreso_declarado_en.isoformat() if carga.regreso_declarado_en else None,
        "declaracion_regreso": carga.declaracion_regreso or None,
        "creado_en": carga.creado_en.isoformat(),
        "lineas": lineas,
    }


def _parse_date(raw):
    if not raw:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError as exc:
        raise ValidationError({"fecha": "Fecha inválida. Usa formato YYYY-MM-DD."}) from exc


class MobileVehicleInventoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        if vehicle is None:
            return Response(
                {"detail": "No tienes un vehículo asignado.", "carga": None, "bodega_disponible": []},
                status=status.HTTP_404_NOT_FOUND,
            )
        fecha = _parse_date(request.query_params.get("fecha"))
        carga_qs = (
            Carga.objects.select_related("vehiculo__vendedor")
            .prefetch_related("lineas__producto__categoria")
            .filter(vehiculo=vehicle, fecha=fecha)
        )
        carga = (
            carga_qs.filter(retorno__isnull=True)
            .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
            .order_by("-id")
            .first()
            or carga_qs.order_by("-id").first()
        )
        from productos.views import ensure_niveles_precio

        niveles = ensure_niveles_precio()
        stock_rows = (
            Existencia.objects.filter(cantidad__gt=0, producto__activo=True)
            .values("producto_id")
            .annotate(disponible=Sum("cantidad"))
        )
        disp_map = {row["producto_id"]: row["disponible"] for row in stock_rows}
        prods = Producto.objects.filter(id__in=disp_map.keys()).order_by("nombre")
        bodega_disponible = [
            {
                "producto_id": prod.id,
                "codigo": prod.codigo,
                "descripcion": prod.nombre,
                "unidad": prod.unidad,
                "unidad_medida": "LB" if prod.unidad == "libra" else "UN",
                "precio_vigente": f"{prod.precio_base:.2f}",
                "precio_minimo": f"{prod.calcular_precio_piso(niveles):.2f}",
                "disponible_bodega": f"{disp_map[prod.id]:.3f}",
            }
            for prod in prods
        ]
        return Response(
            {
                "vehiculo": {
                    "id": vehicle.id,
                    "codigo": vehicle.codigo,
                    "nombre": vehicle.nombre,
                },
                "fecha": fecha.isoformat(),
                "carga": _serialize_transfer(carga) if carga else None,
                "bodega_disponible": bodega_disponible,
                "server_time": timezone.now().isoformat(),
            }
        )


class MobileTransferListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        if vehicle is None:
            return Response({"results": [], "server_time": timezone.now().isoformat()})
        cargas = (
            Carga.objects.filter(vehiculo=vehicle)
            .select_related("vehiculo__vendedor")
            .prefetch_related("lineas__producto__categoria")
            .order_by("-fecha", "-id")[:20]
        )
        return Response(
            {
                "results": [_serialize_transfer(c) for c in cargas],
                "server_time": timezone.now().isoformat(),
            }
        )

    def post(self, request):
        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        if vehicle is None:
            raise ValidationError({"vehiculo": "No tienes un vehículo activo asignado."})

        raw_uuid = request.data.get("mobile_uuid")
        parsed_uuid = None
        if raw_uuid:
            try:
                parsed_uuid = uuid.UUID(str(raw_uuid))
            except (ValueError, TypeError) as exc:
                raise ValidationError({"mobile_uuid": "UUID de transferencia inválido."}) from exc
            existing = (
                Carga.objects.select_related("vehiculo__vendedor")
                .prefetch_related("lineas__producto__categoria")
                .filter(mobile_uuid=parsed_uuid)
                .first()
            )
            if existing is not None:
                if existing.vehiculo_id != vehicle.id:
                    raise PermissionDenied("Esa transferencia pertenece a otro vehículo.")
                return Response(
                    {"status": "already_processed", "transfer": _serialize_transfer(existing)},
                    status=status.HTTP_200_OK,
                )

        fecha = _parse_date(request.data.get("fecha"))
        nota = (request.data.get("nota") or "Carga solicitada desde Android").strip()[:200]
        raw_items = request.data.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValidationError({"items": "Debes indicar al menos un producto y cantidad a cargar."})

        parsed_items = []
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                raise ValidationError({"items": f"Elemento {idx + 1} inválido."})
            prod_id = item.get("producto_id")
            try:
                prod_id = int(prod_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"items": f"producto_id inválido en la línea {idx + 1}."}) from exc
            try:
                qty = Decimal(str(item.get("cantidad")))
            except (InvalidOperation, TypeError) as exc:
                raise ValidationError({"items": f"Cantidad inválida en la línea {idx + 1}."}) from exc
            if qty <= 0:
                raise ValidationError({"items": f"La cantidad en la línea {idx + 1} debe ser mayor que cero."})
            parsed_items.append((prod_id, qty))

        try:
            with transaction.atomic():
                carga = (
                    Carga.objects.select_for_update()
                    .filter(vehiculo=vehicle, fecha=fecha, retorno__isnull=True)
                    .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
                    .order_by("-id")
                    .first()
                )
                if carga is None:
                    carga = Carga.objects.create(
                        vehiculo=vehicle,
                        fecha=fecha,
                        nota=nota,
                        estado=EstadoCarga.CONFIRMADA,
                        origen="android",
                        mobile_uuid=parsed_uuid,
                        creado_por=request.user,
                    )
                elif parsed_uuid and carga.mobile_uuid is None:
                    carga.mobile_uuid = parsed_uuid
                    carga.save(update_fields=["mobile_uuid"])

                now = timezone.now()
                for prod_id, qty_needed in parsed_items:
                    producto = Producto.objects.filter(pk=prod_id, activo=True).first()
                    if producto is None:
                        raise StockError(f"El producto #{prod_id} no existe o está inactivo.")

                    existencias = existencias_bodega_fefo(producto)
                    total_disp = sum((e.cantidad for e in existencias), Decimal("0"))
                    if total_disp < qty_needed:
                        raise StockError(
                            f"Existencia vigente insuficiente en bodega para {producto.nombre}: "
                            f"solicitado {qty_needed}, disponible {total_disp}."
                        )

                    restante = qty_needed
                    for ex in existencias:
                        if restante <= 0:
                            break
                        tomar = min(ex.cantidad, restante)
                        agregar_linea(carga, ex.id, tomar, request.user)
                        MovimientoVehiculo.objects.create(
                            vehiculo=vehicle,
                            carga=carga,
                            producto=producto,
                            cantidad=tomar,
                            unidad=producto.unidad_codigo,
                            tipo=TipoMovimientoVehiculo.CARGA_BODEGA,
                            vendedor=request.user,
                            fecha=now,
                        )
                        restante -= tomar

                if carga.estado == EstadoCarga.SOLICITADA:
                    carga.estado = EstadoCarga.CONFIRMADA
                    carga.save(update_fields=["estado"])
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        carga = (
            Carga.objects.select_related("vehiculo__vendedor")
            .prefetch_related("lineas__producto__categoria")
            .get(pk=carga.pk)
        )
        return Response(
            {"status": "confirmed", "transfer": _serialize_transfer(carga)},
            status=status.HTTP_201_CREATED,
        )


class MobileTransferConfirmView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, carga_id):
        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        if vehicle is None:
            raise PermissionDenied("No tienes un vehículo asignado.")
        carga = get_object_or_404(
            Carga.objects.select_related("vehiculo__vendedor").prefetch_related("lineas__producto__categoria"),
            pk=carga_id,
        )
        if carga.vehiculo_id != vehicle.id:
            raise PermissionDenied("No puedes confirmar la carga de otro vehículo.")
        if Retorno.objects.filter(carga=carga).exists():
            raise ValidationError({"detail": "Esta carga ya fue cerrada con retorno a bodega."})
        if not carga.lineas.exists():
            raise ValidationError({"detail": "No puedes iniciar ruta sin productos cargados en el vehículo."})

        carga.estado = EstadoCarga.EN_RUTA
        carga.confirmada_por = request.user
        carga.confirmada_en = timezone.now()
        carga.save(update_fields=["estado", "confirmada_por", "confirmada_en"])

        return Response(
            {
                "status": "en_ruta",
                "message": "Recepción de carga confirmada. Ruta iniciada.",
                "transfer": _serialize_transfer(carga),
            }
        )


class MobileTransferFinishView(APIView):
    """
    POST /api/mobile/v1/transfers/<carga_id>/finish/
    Declara el fin de ruta del vendedor desde Android de forma idempotente (finish_uuid).
    Pasa la carga a `regreso_pendiente_chequeo` para que Bodega verifique físicamente
    el vehículo en la pantalla web "Pendiente de chequeo de carga al regresar".
    NUNCA libera el vehículo a Disponible automáticamente.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, carga_id):
        from distribucion.workflow import WorkflowError, estado_unico_vehiculo, finalizar_ruta_vendedor

        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        if vehicle is None:
            raise PermissionDenied("No tienes un vehículo asignado.")
        carga = get_object_or_404(
            Carga.objects.select_related("vehiculo__vendedor").prefetch_related("lineas__producto__categoria"),
            pk=carga_id,
        )
        if carga.vehiculo_id != vehicle.id:
            raise PermissionDenied("No puedes finalizar la ruta de otro vehículo.")

        declaracion = {
            "observaciones": (request.data.get("observaciones") or "").strip(),
            "inventario_restante": request.data.get("inventario_restante") if "inventario_restante" in request.data else [],
            "danados": request.data.get("danados") if "danados" in request.data else [],
            "perdidas": request.data.get("perdidas") if "perdidas" in request.data else [],
            "emitida_local_en": request.data.get("emitida_local_en"),
        }
        try:
            carga, changed = finalizar_ruta_vendedor(
                carga=carga,
                usuario=request.user,
                finish_uuid=request.data.get("finish_uuid") or request.data.get("uuid"),
                declaracion=declaracion,
                origen="android",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        carga = (
            Carga.objects.select_related("vehiculo__vendedor")
            .prefetch_related("lineas__producto__categoria")
            .get(pk=carga.pk)
        )
        return Response(
            {
                "status": "regreso_pendiente_chequeo",
                "already_processed": not changed,
                "message": "Ruta finalizada. El vehículo quedó pendiente de chequeo físico de regreso en bodega.",
                "vehicle_state": estado_unico_vehiculo(vehicle),
                "transfer": _serialize_transfer(carga),
                "server_time": timezone.now().isoformat(),
            }
        )


class MobileSolicitudCargaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from distribucion.models import ModalidadJornada, SolicitudCarga
        from distribucion.views_workflow import _serializar_solicitud, _stock_bodega_resumen

        _require_mobile_access(request.user)
        qs = (
            SolicitudCarga.objects.filter(vendedor=request.user)
            .select_related("vendedor", "vehiculo", "aprobado_por", "chequeado_por", "carga")
            .prefetch_related("lineas__producto")
            .order_by("-fecha_solicitada", "-id")[:30]
        )
        return Response(
            {
                "results": [_serializar_solicitud(s) for s in qs],
                "bodega_disponible": _stock_bodega_resumen(),
                "modalidades": [{"value": k, "label": v} for k, v in ModalidadJornada.choices],
                "server_time": timezone.now().isoformat(),
            }
        )

    def post(self, request):
        from distribucion.models import ModalidadJornada, SolicitudCarga
        from distribucion.views_workflow import _serializar_solicitud
        from distribucion.workflow import WorkflowError, crear_solicitud_carga

        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        if vehicle is None:
            raise ValidationError({"vehiculo": "No tienes un vehículo activo asignado."})

        try:
            solicitud, created = crear_solicitud_carga(
                vendedor=request.user,
                vehiculo=vehicle,
                ruta_solicitada=request.data.get("ruta_solicitada") or vehicle.ruta_predeterminada,
                modalidad_jornada=request.data.get("modalidad_jornada") or ModalidadJornada.RUTA_COMERCIAL,
                fecha_solicitada=_parse_date(request.data.get("fecha_solicitada") or request.data.get("fecha")),
                items=request.data.get("items") or request.data.get("lineas") or [],
                observaciones=request.data.get("observaciones") or "",
                mobile_uuid=request.data.get("mobile_uuid") or request.data.get("uuid"),
                origen="android",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        solicitud = (
            SolicitudCarga.objects.select_related("vendedor", "vehiculo", "aprobado_por", "chequeado_por", "carga")
            .prefetch_related("lineas__producto")
            .get(pk=solicitud.pk)
        )
        return Response(
            {
                "status": "created" if created else "already_processed",
                "request": _serializar_solicitud(solicitud),
                "server_time": timezone.now().isoformat(),
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class MobileEncargoListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from distribucion.models import EncargoGerencia
        from distribucion.views_workflow import _serializar_encargo

        _require_mobile_access(request.user)
        qs = (
            EncargoGerencia.objects.filter(vendedor=request.user)
            .select_related("vendedor", "vehiculo", "asignado_por")
            .prefetch_related("lineas__producto")
            .order_by("-fecha_prevista", "-id")[:30]
        )
        return Response(
            {
                "results": [_serializar_encargo(e) for e in qs],
                "server_time": timezone.now().isoformat(),
            }
        )


class MobileEncargoEstadoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from distribucion.models import EncargoGerencia, EstadoEncargo
        from distribucion.views_workflow import _serializar_encargo
        from distribucion.workflow import WorkflowError, actualizar_estado_encargo

        _require_mobile_access(request.user)
        encargo = get_object_or_404(EncargoGerencia, pk=pk)
        if encargo.vendedor_id != request.user.id:
            raise PermissionDenied("Solo puedes actualizar tus propios encargos.")
        nuevo_estado = (request.data.get("estado") or "").strip()
        if nuevo_estado == EstadoEncargo.CANCELADO:
            raise PermissionDenied("Solo Gerencia puede cancelar un encargo.")
        try:
            encargo = actualizar_estado_encargo(
                encargo=encargo,
                nuevo_estado=nuevo_estado,
                usuario=request.user,
                resultado=request.data.get("resultado") or request.data.get("resultado_vendedor") or "",
                origen="android",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        encargo = (
            EncargoGerencia.objects.select_related("vendedor", "vehiculo", "asignado_por")
            .prefetch_related("lineas__producto")
            .get(pk=encargo.pk)
        )
        return Response(
            {
                "status": encargo.estado,
                "task": _serializar_encargo(encargo),
                "server_time": timezone.now().isoformat(),
            }
        )


class MobileSpecialProductRequestListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from distribucion.models import SolicitudProductoEspecial
        from distribucion.views_workflow import _serializar_solicitud_especial

        _require_mobile_access(request.user)
        qs = (
            SolicitudProductoEspecial.objects.filter(vendedor=request.user)
            .select_related("vendedor", "producto", "resuelto_por")
            .order_by("-creado_en", "-id")[:50]
        )
        return Response(
            {
                "count": qs.count(),
                "results": [_serializar_solicitud_especial(s) for s in qs],
                "server_time": timezone.now().isoformat(),
            }
        )

    def post(self, request):
        from distribucion.models import SolicitudProductoEspecial
        from distribucion.views_workflow import _serializar_solicitud_especial

        _require_mobile_access(request.user)
        prod_id = request.data.get("producto_id") or request.data.get("producto")
        producto = None
        if prod_id not in (None, ""):
            try:
                prod_id_int = int(prod_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"producto_id": "producto_id inválido."}) from exc
            producto = Producto.objects.filter(pk=prod_id_int).first()
            if producto is None:
                raise ValidationError({"producto_id": f"El producto #{prod_id_int} no existe."})

        descripcion = (
            request.data.get("producto_descripcion")
            or request.data.get("descripcion")
            or (producto.nombre if producto else "")
        ).strip()[:200]
        if producto is None and not descripcion:
            raise ValidationError(
                {"producto_descripcion": "Debes indicar un producto o descripción del producto solicitado."}
            )

        raw_qty = request.data.get("cantidad_solicitada", request.data.get("cantidad", "1"))
        try:
            cantidad = Decimal(str(raw_qty))
        except (InvalidOperation, TypeError) as exc:
            raise ValidationError({"cantidad_solicitada": "Cantidad solicitada inválida."}) from exc
        if cantidad <= 0:
            raise ValidationError({"cantidad_solicitada": "La cantidad solicitada debe ser mayor que cero."})

        nota = (request.data.get("nota_vendedor") or request.data.get("nota") or "").strip()
        sol = SolicitudProductoEspecial.objects.create(
            vendedor=request.user,
            producto=producto,
            producto_descripcion=descripcion,
            cantidad_solicitada=cantidad,
            nota_vendedor=nota,
        )
        sol = SolicitudProductoEspecial.objects.select_related("vendedor", "producto", "resuelto_por").get(pk=sol.pk)
        return Response(
            {
                "status": "created",
                "solicitud": _serializar_solicitud_especial(sol),
                "server_time": timezone.now().isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )
