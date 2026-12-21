from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access
from bodega.models import Existencia
from bodega.services import StockError
from productos.models import Producto

from .models import (
    Carga,
    EncargoGerencia,
    EstadoCarga,
    EstadoEncargo,
    EstadoSolicitudCarga,
    HistorialTransicion,
    ModalidadJornada,
    SolicitudCarga,
    Vehiculo,
)
from .workflow import (
    WorkflowError,
    actualizar_estado_encargo,
    cerrar_ruta_gerencia,
    chequear_y_despachar_solicitud,
    crear_encargo_gerencia,
    crear_solicitud_carga,
    finalizar_ruta_vendedor,
    revisar_solicitud_gerencia,
)

User = get_user_model()


def _nombre_usuario(u):
    if not u:
        return ""
    return u.get_full_name().strip() or u.username


def _fecha_param(raw):
    if not raw:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": "Fecha inválida (usa formato YYYY-MM-DD)."}) from exc


def _serializar_solicitud(sol):
    return {
        "id": sol.id,
        "codigo": sol.codigo,
        "mobile_uuid": str(sol.mobile_uuid) if sol.mobile_uuid else None,
        "vendedor_id": sol.vendedor_id,
        "vendedor_nombre": _nombre_usuario(sol.vendedor),
        "vehiculo_id": sol.vehiculo_id,
        "vehiculo_nombre": sol.vehiculo.nombre,
        "vehiculo_codigo": sol.vehiculo.codigo,
        "ruta_solicitada": sol.ruta_solicitada,
        "ruta_solicitada_label": sol.get_ruta_solicitada_display(),
        "ruta_aprobada": sol.ruta_aprobada,
        "ruta_aprobada_label": sol.get_ruta_aprobada_display() if sol.ruta_aprobada else "",
        "modalidad_jornada": sol.modalidad_jornada,
        "modalidad_label": sol.get_modalidad_jornada_display(),
        "fecha_solicitada": sol.fecha_solicitada.isoformat(),
        "observaciones": sol.observaciones,
        "estado": sol.estado,
        "estado_label": sol.get_estado_display(),
        "instrucciones_gerencia": sol.instrucciones_gerencia,
        "aprobado_por_nombre": _nombre_usuario(sol.aprobado_por),
        "aprobado_en": sol.aprobado_en.isoformat() if sol.aprobado_en else None,
        "chequeado_por_nombre": _nombre_usuario(sol.chequeado_por),
        "chequeado_en": sol.chequeado_en.isoformat() if sol.chequeado_en else None,
        "notas_bodega": sol.notas_bodega,
        "carga_id": sol.carga_id,
        "creado_en": sol.creado_en.isoformat(),
        "lineas": [
            {
                "id": l.id,
                "producto_id": l.producto_id,
                "producto_codigo": l.producto.codigo or "",
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "cantidad_solicitada": f"{l.cantidad_solicitada:.3f}",
                "cantidad_aprobada": f"{l.cantidad_aprobada:.3f}" if l.cantidad_aprobada is not None else None,
                "cantidad_preparada": f"{l.cantidad_preparada:.3f}" if l.cantidad_preparada is not None else None,
                "observacion": l.observacion,
            }
            for l in sol.lineas.all()
        ],
    }


def _serializar_encargo(enc):
    return {
        "id": enc.id,
        "codigo": enc.codigo,
        "asunto": enc.asunto,
        "descripcion": enc.descripcion,
        "vendedor_id": enc.vendedor_id,
        "vendedor_nombre": _nombre_usuario(enc.vendedor),
        "vehiculo_id": enc.vehiculo_id,
        "vehiculo_nombre": enc.vehiculo.nombre if enc.vehiculo_id else "",
        "ruta_destino": enc.ruta_destino,
        "fecha_prevista": enc.fecha_prevista.isoformat(),
        "instrucciones": enc.instrucciones,
        "observaciones": enc.observaciones,
        "estado": enc.estado,
        "estado_label": enc.get_estado_display(),
        "resultado_vendedor": enc.resultado_vendedor,
        "asignado_por_nombre": _nombre_usuario(enc.asignado_por),
        "recibido_en": enc.recibido_en.isoformat() if enc.recibido_en else None,
        "completado_en": enc.completado_en.isoformat() if enc.completado_en else None,
        "creado_en": enc.creado_en.isoformat(),
        "lineas": [
            {
                "id": l.id,
                "producto_id": l.producto_id,
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "cantidad": f"{l.cantidad:.3f}",
            }
            for l in enc.lineas.all()
        ],
    }


def _stock_bodega_resumen():
    agregado = (
        Existencia.objects.filter(cantidad__gt=0, producto__activo=True)
        .values("producto_id")
        .annotate(disponible=Sum("cantidad"))
    )
    mapa = {row["producto_id"]: row["disponible"] for row in agregado}
    productos = Producto.objects.filter(activo=True).select_related("categoria").order_by("nombre")
    return [
        {
            "id": p.id,
            "codigo": p.codigo or "",
            "nombre": p.nombre,
            "unidad": p.unidad,
            "categoria_nombre": p.categoria.nombre if p.categoria_id else "",
            "stock_disponible": f"{mapa.get(p.id, Decimal('0')):.3f}",
        }
        for p in productos
    ]


class SolicitudCargaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if not (
            user.has_access("distribucion.carga", "view")
            or user.has_access("distribucion.despacho", "view")
        ):
            raise PermissionDenied("No tienes permiso para ver solicitudes de carga.")

        qs = (
            SolicitudCarga.objects.select_related(
                "vendedor", "vehiculo", "aprobado_por", "chequeado_por", "carga"
            )
            .prefetch_related("lineas__producto")
            .order_by("-fecha_solicitada", "-id")
        )
        level = user.access_map().get("distribucion.carga", "none")
        if level == "own" and not user.has_access("distribucion.carga", "operate"):
            qs = qs.filter(vendedor=user)

        estado_param = (request.query_params.get("estado") or "").strip()
        if estado_param:
            qs = qs.filter(estado=estado_param)

        vehiculos_qs = Vehiculo.objects.filter(activo=True).select_related("vendedor")
        if level == "own" and not user.has_access("distribucion.carga", "operate"):
            vehiculos_qs = vehiculos_qs.filter(vendedor=user)

        return Response(
            {
                "solicitudes": [_serializar_solicitud(s) for s in qs[:60]],
                "vehiculos": [
                    {
                        "id": v.id,
                        "codigo": v.codigo,
                        "nombre": v.nombre,
                        "ruta_predeterminada": v.ruta_predeterminada,
                        "vendedor_id": v.vendedor_id,
                        "vendedor_nombre": _nombre_usuario(v.vendedor),
                    }
                    for v in vehiculos_qs
                ],
                "stock_bodega": _stock_bodega_resumen(),
                "modalidades": [{"value": k, "label": v} for k, v in ModalidadJornada.choices],
                "puede_aprobar": user.has_access("distribucion.carga", "full"),
                "puede_chequear_bodega": user.has_access("distribucion.carga", "operate"),
                "puede_solicitar": user.has_access("distribucion.carga", "own"),
            }
        )

    def post(self, request):
        user = request.user
        if not user.has_access("distribucion.carga", "own"):
            raise PermissionDenied("No tienes permiso para crear solicitudes de carga.")

        vehiculo_id = request.data.get("vehiculo_id")
        if vehiculo_id:
            vehiculo = get_object_or_404(Vehiculo, pk=vehiculo_id, activo=True)
        else:
            vehiculo = Vehiculo.objects.filter(vendedor=user, activo=True).first()
            if vehiculo is None:
                raise ValidationError({"vehiculo_id": "Debes seleccionar un vehículo."})

        level = user.access_map().get("distribucion.carga", "none")
        if level == "own" and not user.has_access("distribucion.carga", "operate"):
            if vehiculo.vendedor_id != user.id:
                raise PermissionDenied("Solo puedes solicitar carga para tu vehículo asignado.")

        try:
            solicitud, created = crear_solicitud_carga(
                vendedor=user,
                vehiculo=vehiculo,
                ruta_solicitada=request.data.get("ruta_solicitada") or vehiculo.ruta_predeterminada,
                modalidad_jornada=request.data.get("modalidad_jornada") or ModalidadJornada.RUTA_COMERCIAL,
                fecha_solicitada=_fecha_param(request.data.get("fecha_solicitada")),
                items=request.data.get("lineas") or request.data.get("items") or [],
                observaciones=request.data.get("observaciones") or "",
                mobile_uuid=request.data.get("mobile_uuid"),
                origen=request.data.get("origen") or "web",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        solicitud = (
            SolicitudCarga.objects.select_related("vendedor", "vehiculo", "aprobado_por", "chequeado_por", "carga")
            .prefetch_related("lineas__producto")
            .get(pk=solicitud.pk)
        )
        return Response(
            {"created": created, "solicitud": _serializar_solicitud(solicitud)},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class SolicitudCargaDecidirView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga", "full")]

    def post(self, request, pk):
        solicitud = get_object_or_404(SolicitudCarga, pk=pk)
        try:
            solicitud = revisar_solicitud_gerencia(
                solicitud=solicitud,
                decision=request.data.get("decision"),
                usuario=request.user,
                ruta_aprobada=request.data.get("ruta_aprobada"),
                modalidad_jornada=request.data.get("modalidad_jornada"),
                instrucciones=request.data.get("instrucciones_gerencia") or request.data.get("instrucciones") or "",
                items_modificados=request.data.get("lineas"),
                origen="web",
                modo_emergencia=bool(request.data.get("modo_emergencia")),
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        solicitud = (
            SolicitudCarga.objects.select_related("vendedor", "vehiculo", "aprobado_por", "chequeado_por", "carga")
            .prefetch_related("lineas__producto")
            .get(pk=solicitud.pk)
        )
        return Response({"solicitud": _serializar_solicitud(solicitud)})


class SolicitudCargaChequearSalidaView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga", "operate")]

    def post(self, request, pk):
        solicitud = get_object_or_404(SolicitudCarga, pk=pk)
        try:
            solicitud, carga = chequear_y_despachar_solicitud(
                solicitud=solicitud,
                usuario=request.user,
                items_preparados=request.data.get("lineas"),
                notas_bodega=request.data.get("notas_bodega") or "",
                origen="web",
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
                "solicitud": _serializar_solicitud(solicitud),
                "carga_id": carga.id,
                "carga_estado": carga.estado,
            }
        )


class CargaFinalizarRutaView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.retorno", "own")]

    def post(self, request, carga_id):
        carga = get_object_or_404(Carga.objects.select_related("vehiculo__vendedor"), pk=carga_id)
        level = request.user.access_map().get("distribucion.retorno", "none")
        if level == "own" and not request.user.has_access("distribucion.retorno", "operate"):
            if carga.vehiculo.vendedor_id != request.user.id:
                raise PermissionDenied("Solo puedes finalizar la ruta de tu vehículo asignado.")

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
                finish_uuid=request.data.get("finish_uuid"),
                declaracion=declaracion,
                origen=request.data.get("origen") or "web",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        return Response(
            {
                "status": "regreso_pendiente_chequeo",
                "changed": changed,
                "carga_id": carga.id,
                "estado": carga.estado,
                "regreso_declarado_en": carga.regreso_declarado_en.isoformat() if carga.regreso_declarado_en else None,
            }
        )


class CargaCerrarGerenciaView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, carga_id):
        role_code = getattr(getattr(request.user, "role", None), "code", "")
        if not (request.user.is_superuser or role_code in ("admin", "gerencia")):
            raise PermissionDenied("Solo Gerencia o Admin puede terminar una ruta y enviarla a recepción.")

        carga = get_object_or_404(Carga.objects.select_related("vehiculo__vendedor"), pk=carga_id)
        motivo = ""
        if isinstance(request.data, dict):
            motivo = request.data.get("motivo") or request.data.get("observaciones") or ""
        try:
            carga, changed = cerrar_ruta_gerencia(
                carga=carga,
                usuario=request.user,
                motivo=motivo,
                origen="web",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        return Response(
            {
                "status": "regreso_pendiente_chequeo",
                "changed": changed,
                "carga_id": carga.id,
                "estado": carga.estado,
                "cerrado_por_gerencia": True,
                "cerrado_por_id": request.user.id,
                "cerrado_por_nombre": _nombre_usuario(request.user),
                "regreso_declarado_en": carga.regreso_declarado_en.isoformat() if carga.regreso_declarado_en else None,
            }
        )


class EncargoGerenciaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if not user.has_access("distribucion.despacho", "view"):
            raise PermissionDenied("No tienes permiso para ver encargos de gerencia.")

        qs = (
            EncargoGerencia.objects.select_related("vendedor", "vehiculo", "asignado_por")
            .prefetch_related("lineas__producto")
            .order_by("-fecha_prevista", "-id")
        )
        level = user.access_map().get("distribucion.despacho", "none")
        if level == "own" and not user.has_access("distribucion.despacho", "operate"):
            qs = qs.filter(vendedor=user)

        estado_param = (request.query_params.get("estado") or "").strip()
        if estado_param:
            qs = qs.filter(estado=estado_param)

        vendedores = User.objects.filter(is_active=True).order_by("first_name", "username")
        vehiculos = Vehiculo.objects.filter(activo=True).select_related("vendedor")
        return Response(
            {
                "encargos": [_serializar_encargo(e) for e in qs[:60]],
                "vendedores": [{"id": u.id, "nombre": _nombre_usuario(u), "username": u.username} for u in vendedores],
                "vehiculos": [{"id": v.id, "nombre": v.nombre, "vendedor_id": v.vendedor_id} for v in vehiculos],
                "puede_crear": user.has_access("distribucion.despacho", "full"),
                "puede_actualizar": user.has_access("distribucion.despacho", "own"),
            }
        )

    def post(self, request):
        if not request.user.has_access("distribucion.despacho", "full"):
            raise PermissionDenied("Solo Gerencia puede crear encargos especiales.")

        vendedor = get_object_or_404(User, pk=request.data.get("vendedor_id"), is_active=True)
        vehiculo = None
        if request.data.get("vehiculo_id"):
            vehiculo = get_object_or_404(Vehiculo, pk=request.data.get("vehiculo_id"), activo=True)
        else:
            vehiculo = Vehiculo.objects.filter(vendedor=vendedor, activo=True).first()

        try:
            encargo = crear_encargo_gerencia(
                asunto=request.data.get("asunto"),
                vendedor=vendedor,
                fecha_prevista=_fecha_param(request.data.get("fecha_prevista")),
                usuario=request.user,
                vehiculo=vehiculo,
                ruta_destino=request.data.get("ruta_destino") or "",
                descripcion=request.data.get("descripcion") or "",
                instrucciones=request.data.get("instrucciones") or "",
                observaciones=request.data.get("observaciones") or "",
                items=request.data.get("lineas") or [],
                origen="web",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        encargo = (
            EncargoGerencia.objects.select_related("vendedor", "vehiculo", "asignado_por")
            .prefetch_related("lineas__producto")
            .get(pk=encargo.pk)
        )
        return Response({"encargo": _serializar_encargo(encargo)}, status=status.HTTP_201_CREATED)


class EncargoGerenciaEstadoView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.despacho", "own")]

    def post(self, request, pk):
        encargo = get_object_or_404(EncargoGerencia, pk=pk)
        level = request.user.access_map().get("distribucion.despacho", "none")
        nuevo_estado = (request.data.get("estado") or "").strip()

        if nuevo_estado == EstadoEncargo.CANCELADO and not request.user.has_access("distribucion.despacho", "full"):
            raise PermissionDenied("Solo Gerencia puede cancelar un encargo.")
        if level == "own" and not request.user.has_access("distribucion.despacho", "full"):
            if encargo.vendedor_id != request.user.id:
                raise PermissionDenied("Solo puedes actualizar los encargos asignados a ti.")

        try:
            encargo = actualizar_estado_encargo(
                encargo=encargo,
                nuevo_estado=nuevo_estado,
                usuario=request.user,
                resultado=request.data.get("resultado") or request.data.get("resultado_vendedor") or "",
                origen=request.data.get("origen") or "web",
            )
        except (WorkflowError, StockError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        encargo = (
            EncargoGerencia.objects.select_related("vendedor", "vehiculo", "asignado_por")
            .prefetch_related("lineas__producto")
            .get(pk=encargo.pk)
        )
        return Response({"encargo": _serializar_encargo(encargo)})


class HistorialTransicionListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if not (
            user.has_access("distribucion.despacho", "view")
            or user.has_access("contabilidad.libros", "view")
        ):
            raise PermissionDenied("No tienes permiso para ver el historial de transiciones.")

        qs = HistorialTransicion.objects.select_related("usuario").order_by("-fecha_hora", "-id")
        entidad = (request.query_params.get("entidad") or "").strip()
        if entidad:
            qs = qs.filter(entidad=entidad)
        entidad_id = (request.query_params.get("entidad_id") or "").strip()
        if entidad_id.isdigit():
            qs = qs.filter(entidad_id=int(entidad_id))

        return Response(
            {
                "historial": [
                    {
                        "id": h.id,
                        "entidad": h.entidad,
                        "entidad_id": h.entidad_id,
                        "estado_anterior": h.estado_anterior,
                        "estado_nuevo": h.estado_nuevo,
                        "usuario_nombre": _nombre_usuario(h.usuario),
                        "origen": h.origen,
                        "operacion_uuid": h.operacion_uuid,
                        "observaciones": h.observaciones,
                        "fecha_hora": h.fecha_hora.isoformat(),
                    }
                    for h in qs[:100]
                ]
            }
        )


def _serializar_solicitud_especial(sol):
    return {
        "id": sol.id,
        "vendedor_id": sol.vendedor_id,
        "vendedor_nombre": _nombre_usuario(sol.vendedor),
        "producto_id": sol.producto_id,
        "producto_codigo": sol.producto.codigo if sol.producto_id else "",
        "producto_nombre": sol.producto.nombre if sol.producto_id else sol.producto_descripcion,
        "producto_descripcion": sol.producto_descripcion,
        "unidad": sol.producto.unidad if sol.producto_id else "unidad",
        "cantidad_solicitada": f"{sol.cantidad_solicitada:.3f}",
        "nota_vendedor": sol.nota_vendedor,
        "estado": sol.estado,
        "estado_label": sol.get_estado_display(),
        "respuesta_gerencia": sol.respuesta_gerencia,
        "fecha_disponibilidad": sol.fecha_disponibilidad.isoformat() if sol.fecha_disponibilidad else None,
        "resuelto_por_nombre": _nombre_usuario(sol.resuelto_por),
        "creado_en": sol.creado_en.isoformat(),
        "actualizado_en": sol.actualizado_en.isoformat(),
    }


class SolicitudProductoEspecialListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .models import EstadoSolicitudProductoEspecial, SolicitudProductoEspecial

        if not (
            request.user.has_access("distribucion.despacho", "view")
            or request.user.has_access("usuarios.gestionar", "full")
        ):
            raise PermissionDenied("No tienes permiso para ver solicitudes de productos de vendedores.")

        qs = SolicitudProductoEspecial.objects.select_related("vendedor", "producto", "resuelto_por").all()
        estado = (request.query_params.get("estado") or "").strip().upper()
        if estado and estado != "ALL":
            qs = qs.filter(estado=estado)
        pendientes = SolicitudProductoEspecial.objects.filter(
            estado=EstadoSolicitudProductoEspecial.PENDIENTE
        ).count()
        return Response(
            {
                "pendientes_count": pendientes,
                "results": [_serializar_solicitud_especial(s) for s in qs[:100]],
            }
        )


class SolicitudProductoEspecialResponderView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from datetime import date as date_cls
        from decimal import Decimal, InvalidOperation

        from django.db import transaction
        from django.db.models import Q, Sum
        from bodega.models import Existencia, Movimiento, TipoMovimiento, TipoUbicacion
        from bodega.services import aplicar_movimiento

        from .models import EstadoSolicitudProductoEspecial, SolicitudProductoEspecial

        if not (
            request.user.has_access("distribucion.despacho", "operate")
            or request.user.has_access("usuarios.gestionar", "full")
        ):
            raise PermissionDenied("Solo Gerencia o Despacho autorizado puede responder estas solicitudes.")

        sol = get_object_or_404(
            SolicitudProductoEspecial.objects.select_related("vendedor", "producto", "resuelto_por"),
            pk=pk,
        )
        raw_estado = (request.data.get("estado") or request.data.get("accion") or "").strip().upper()
        action_aliases = {
            "HABILITAR": EstadoSolicitudProductoEspecial.DISPONIBLE_EN_BODEGA,
            "DISPONIBLE_EN_BODEGA": EstadoSolicitudProductoEspecial.DISPONIBLE_EN_BODEGA,
            "PROGRAMAR": EstadoSolicitudProductoEspecial.PROGRAMADO,
            "PROGRAMADO": EstadoSolicitudProductoEspecial.PROGRAMADO,
            "RECHAZAR": EstadoSolicitudProductoEspecial.RECHAZADO,
            "RECHAZADO": EstadoSolicitudProductoEspecial.RECHAZADO,
        }
        nuevo_estado = action_aliases.get(raw_estado)
        if not nuevo_estado:
            raise ValidationError(
                {"estado": "Estado inválido. Usa DISPONIBLE_EN_BODEGA, PROGRAMADO o RECHAZADO."}
            )

        respuesta = (request.data.get("respuesta_gerencia") or request.data.get("respuesta") or "").strip()
        fecha_disp = None
        if nuevo_estado == EstadoSolicitudProductoEspecial.PROGRAMADO:
            raw_fecha = (request.data.get("fecha_disponibilidad") or "").strip()
            if not raw_fecha:
                raise ValidationError({"fecha_disponibilidad": "Debes indicar la fecha estimada de disponibilidad."})
            try:
                fecha_disp = date_cls.fromisoformat(raw_fecha)
            except ValueError as exc:
                raise ValidationError({"fecha_disponibilidad": "Fecha inválida. Usa formato YYYY-MM-DD."}) from exc

        qty_ingreso = None
        raw_qty = request.data.get("cantidad_ingreso")
        if raw_qty not in (None, ""):
            try:
                qty_ingreso = Decimal(str(raw_qty))
            except (InvalidOperation, TypeError) as exc:
                raise ValidationError({"cantidad_ingreso": "Cantidad de ingreso inválida."}) from exc
            if qty_ingreso < 0:
                raise ValidationError({"cantidad_ingreso": "La cantidad de ingreso no puede ser negativa."})

        with transaction.atomic():
            sol.estado = nuevo_estado
            sol.respuesta_gerencia = respuesta
            sol.fecha_disponibilidad = fecha_disp
            sol.resuelto_por = request.user
            sol.save(
                update_fields=[
                    "estado",
                    "respuesta_gerencia",
                    "fecha_disponibilidad",
                    "resuelto_por",
                    "actualizado_en",
                ]
            )

            if nuevo_estado == EstadoSolicitudProductoEspecial.DISPONIBLE_EN_BODEGA and sol.producto_id:
                prod = sol.producto
                if not prod.activo:
                    prod.activo = True
                    prod.save(update_fields=["activo"])
                current_stock = (
                    Existencia.objects.filter(producto=prod, cantidad__gt=0)
                    .filter(
                        Q(ubicacion__isnull=True)
                        | Q(ubicacion__tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO])
                    )
                    .aggregate(t=Sum("cantidad"))["t"]
                    or Decimal("0.000")
                )
                to_add = qty_ingreso if qty_ingreso is not None else (
                    sol.cantidad_solicitada if current_stock <= 0 else Decimal("0.000")
                )
                if to_add > 0:
                    mov = Movimiento.objects.create(
                        tipo=TipoMovimiento.INGRESO,
                        producto=prod,
                        cantidad=to_add,
                        nota=f"Habilitado en bodega por solicitud #{sol.id}",
                        creado_por=request.user,
                    )
                    aplicar_movimiento(mov)

        sol = SolicitudProductoEspecial.objects.select_related("vendedor", "producto", "resuelto_por").get(pk=sol.pk)
        return Response({"solicitud": _serializar_solicitud_especial(sol)})
