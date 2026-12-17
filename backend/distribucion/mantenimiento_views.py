from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Count, Max, Min, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from bodega.models import Compra
from libros.models import Proveedor

from .models import (
    EstadoOrdenMantenimiento,
    OrdenMantenimiento,
    OrigenKilometraje,
    PlanMantenimientoPreventivo,
    RegistroKilometraje,
    TipoOrdenMantenimiento,
    Vehiculo,
)
from .serializers import tipo_vehiculo_label
from .views import _es_gerencia


def _parse_int(value, field_name, allow_null=False, min_value=0):
    if value in (None, ""):
        if allow_null:
            return None
        raise ValidationError({field_name: "Este campo es requerido."})
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: "Debe ser un número entero válido."}) from exc
    if parsed < min_value:
        raise ValidationError({field_name: f"Debe ser mayor o igual a {min_value}."})
    return parsed


def _parse_decimal(value, field_name, default="0"):
    if value in (None, ""):
        return Decimal(default)
    try:
        parsed = Decimal(str(value))
    except Exception as exc:
        raise ValidationError({field_name: "Debe ser un monto decimal válido."}) from exc
    if parsed < 0:
        raise ValidationError({field_name: "El monto no puede ser negativo."})
    return parsed.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_date(value, field_name, default=None):
    if value in (None, ""):
        return default
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ValidationError({field_name: "Formato de fecha inválido (use YYYY-MM-DD)."}) from exc


def evaluar_alerta_plan(plan: PlanMantenimientoPreventivo, hoy=None):
    if hoy is None:
        hoy = timezone.localdate()

    km_actual = plan.vehiculo.kilometraje_actual or 0
    km_restantes = None
    dias_restantes = None
    estado_km = "al_dia"
    estado_fecha = "al_dia"
    motivos = []

    if plan.proximo_km is not None:
        km_restantes = plan.proximo_km - km_actual
        if km_actual >= plan.proximo_km:
            estado_km = "vencido"
            exceso = km_actual - plan.proximo_km
            motivos.append(
                f"Vencido por kilometraje ({km_actual:,} / {plan.proximo_km:,} km"
                + (f", +{exceso:,} km" if exceso > 0 else "")
                + ")"
            )
        elif km_restantes <= (plan.alerta_km_previo or 0):
            estado_km = "proximo"
            motivos.append(f"Próximo por kilometraje (faltan {km_restantes:,} km)")

    if plan.proxima_fecha is not None:
        dias_restantes = (plan.proxima_fecha - hoy).days
        if hoy >= plan.proxima_fecha:
            estado_fecha = "vencido"
            motivos.append(
                f"Vencido por fecha ({plan.proxima_fecha.strftime('%d/%m/%Y')})"
            )
        elif dias_restantes <= (plan.alerta_dias_previo or 0):
            estado_fecha = "proximo"
            motivos.append(f"Próximo por fecha (en {dias_restantes} días)")

    if estado_km == "vencido" or estado_fecha == "vencido":
        estado_alerta = "vencido"
    elif estado_km == "proximo" or estado_fecha == "proximo":
        estado_alerta = "proximo"
    else:
        estado_alerta = "al_dia"

    return {
        "estado_alerta": estado_alerta,
        "km_restantes": km_restantes,
        "dias_restantes": dias_restantes,
        "motivo": " · ".join(motivos) if motivos else "Al día",
    }


def sincronizar_estado_mantenimiento_vehiculo(vehiculo: Vehiculo, orden_referencia: OrdenMantenimiento = None):
    activas = OrdenMantenimiento.objects.filter(
        vehiculo=vehiculo,
        estado__in=[EstadoOrdenMantenimiento.ABIERTA, EstadoOrdenMantenimiento.EN_PROCESO],
    ).order_by("-fecha_ingreso", "-id")
    primera_activa = activas.first()

    if primera_activa is not None:
        ref = (
            orden_referencia
            if orden_referencia is not None
            and orden_referencia.estado in (EstadoOrdenMantenimiento.ABIERTA, EstadoOrdenMantenimiento.EN_PROCESO)
            else primera_activa
        )
        motivo_orden = f"OM-{ref.id}: {ref.descripcion[:180]}"
        vehiculo.en_mantenimiento = True
        if not vehiculo.motivo_mantenimiento or (
            orden_referencia is not None
            and orden_referencia.estado in (EstadoOrdenMantenimiento.ABIERTA, EstadoOrdenMantenimiento.EN_PROCESO)
        ):
            vehiculo.motivo_mantenimiento = motivo_orden[:240]
        if not vehiculo.mantenimiento_desde:
            vehiculo.mantenimiento_desde = timezone.now()
        vehiculo.save(update_fields=["en_mantenimiento", "motivo_mantenimiento", "mantenimiento_desde"])
    else:
        vehiculo.en_mantenimiento = False
        vehiculo.motivo_mantenimiento = ""
        vehiculo.mantenimiento_desde = None
        vehiculo.save(update_fields=["en_mantenimiento", "motivo_mantenimiento", "mantenimiento_desde"])


def registrar_kilometraje(
    vehiculo: Vehiculo,
    kilometraje: int,
    origen: str,
    fecha: date,
    usuario,
    observaciones: str = "",
):
    registro = RegistroKilometraje.objects.create(
        vehiculo=vehiculo,
        fecha=fecha,
        kilometraje=kilometraje,
        origen=origen,
        observaciones=(observaciones or "").strip()[:240],
        registrado_por=usuario,
    )
    if kilometraje > (vehiculo.kilometraje_actual or 0):
        vehiculo.kilometraje_actual = kilometraje
        vehiculo.save(update_fields=["kilometraje_actual"])
    return registro


def _serializar_plan(plan: PlanMantenimientoPreventivo, hoy=None):
    alerta = evaluar_alerta_plan(plan, hoy=hoy)
    return {
        "id": plan.id,
        "vehiculo": plan.vehiculo_id,
        "vehiculo_codigo": plan.vehiculo.codigo,
        "vehiculo_nombre": plan.vehiculo.nombre,
        "kilometraje_actual": plan.vehiculo.kilometraje_actual,
        "nombre_servicio": plan.nombre_servicio,
        "cada_km": plan.cada_km,
        "cada_dias": plan.cada_dias,
        "ultimo_km": plan.ultimo_km,
        "ultima_fecha": plan.ultima_fecha.isoformat() if plan.ultima_fecha else None,
        "proximo_km": plan.proximo_km,
        "proxima_fecha": plan.proxima_fecha.isoformat() if plan.proxima_fecha else None,
        "alerta_km_previo": plan.alerta_km_previo,
        "alerta_dias_previo": plan.alerta_dias_previo,
        "activo": plan.activo,
        **alerta,
    }


def _serializar_orden(orden: OrdenMantenimiento):
    return {
        "id": orden.id,
        "codigo": f"OM-{orden.id}",
        "vehiculo": orden.vehiculo_id,
        "vehiculo_codigo": orden.vehiculo.codigo,
        "vehiculo_nombre": orden.vehiculo.nombre,
        "vehiculo_en_mantenimiento": orden.vehiculo.en_mantenimiento,
        "plan_preventivo": orden.plan_preventivo_id,
        "plan_nombre": orden.plan_preventivo.nombre_servicio if orden.plan_preventivo_id else None,
        "tipo": orden.tipo,
        "tipo_label": orden.get_tipo_display(),
        "descripcion": orden.descripcion,
        "taller_proveedor": orden.taller_proveedor_id,
        "taller_nombre": orden.taller_proveedor.nombre if orden.taller_proveedor_id else "",
        "fecha_ingreso": orden.fecha_ingreso.isoformat(),
        "fecha_salida": orden.fecha_salida.isoformat() if orden.fecha_salida else None,
        "kilometraje_ingreso": orden.kilometraje_ingreso,
        "estado": orden.estado,
        "estado_label": orden.get_estado_display(),
        "costo_mano_obra": f"{orden.costo_mano_obra:.2f}",
        "costo_repuestos": f"{orden.costo_repuestos:.2f}",
        "costo_total": f"{orden.costo_total:.2f}",
        "compra_vinculada": orden.compra_vinculada_id,
        "compra_codigo": orden.compra_vinculada.codigo if orden.compra_vinculada_id else None,
        "compra_factura": orden.compra_vinculada.numero_factura if orden.compra_vinculada_id else None,
        "creado_en": orden.creado_en.isoformat(),
    }


def _serializar_registro_km(reg: RegistroKilometraje):
    return {
        "id": reg.id,
        "vehiculo": reg.vehiculo_id,
        "vehiculo_codigo": reg.vehiculo.codigo,
        "vehiculo_nombre": reg.vehiculo.nombre,
        "fecha": reg.fecha.isoformat(),
        "kilometraje": reg.kilometraje,
        "origen": reg.origen,
        "origen_label": reg.get_origen_display(),
        "observaciones": reg.observaciones,
        "registrado_por_nombre": (
            (reg.registrado_por.get_full_name().strip() or reg.registrado_por.username)
            if reg.registrado_por_id
            else ""
        ),
        "creado_en": reg.creado_en.isoformat(),
    }


class MantenimientoResumenView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        hoy = timezone.localdate()
        vehiculos = list(Vehiculo.objects.filter(activo=True).select_related("vendedor").order_by("codigo"))
        planes = list(
            PlanMantenimientoPreventivo.objects.filter(activo=True, vehiculo__activo=True)
            .select_related("vehiculo")
            .order_by("vehiculo__codigo", "nombre_servicio")
        )
        ordenes = list(
            OrdenMantenimiento.objects.select_related("vehiculo", "plan_preventivo", "taller_proveedor", "compra_vinculada")
            .order_by("-fecha_ingreso", "-id")[:100]
        )

        planes_serializados = [_serializar_plan(p, hoy=hoy) for p in planes]
        alertas = [p for p in planes_serializados if p["estado_alerta"] in ("vencido", "proximo")]

        ordenes_abiertas_por_vehiculo = dict(
            OrdenMantenimiento.objects.filter(
                estado__in=[EstadoOrdenMantenimiento.ABIERTA, EstadoOrdenMantenimiento.EN_PROCESO]
            )
            .values("vehiculo_id")
            .annotate(total=Count("id"))
            .values_list("vehiculo_id", "total")
        )
        alertas_por_vehiculo = {}
        for a in alertas:
            vid = a["vehiculo"]
            alertas_por_vehiculo.setdefault(vid, []).append(a)

        vehiculos_data = []
        for v in vehiculos:
            v_alertas = alertas_por_vehiculo.get(v.id, [])
            vehiculos_data.append(
                {
                    "id": v.id,
                    "codigo": v.codigo,
                    "nombre": v.nombre,
                    "tipo": v.tipo,
                    "tipo_label": tipo_vehiculo_label(v.tipo),
                    "kilometraje_actual": v.kilometraje_actual,
                    "en_mantenimiento": v.en_mantenimiento,
                    "motivo_mantenimiento": v.motivo_mantenimiento,
                    "mantenimiento_desde": v.mantenimiento_desde.isoformat() if v.mantenimiento_desde else None,
                    "ordenes_abiertas": ordenes_abiertas_por_vehiculo.get(v.id, 0),
                    "alertas_count": len(v_alertas),
                    "tiene_vencidas": any(a["estado_alerta"] == "vencido" for a in v_alertas),
                }
            )

        proveedores = list(
            Proveedor.objects.filter(activo=True).order_by("nombre").values("id", "nombre")
        )
        compras_qs = Compra.objects.select_related("proveedor").order_by("-fecha", "-id")[:50]
        compras = [
            {
                "id": c.id,
                "codigo": c.codigo,
                "numero_factura": c.numero_factura,
                "proveedor_nombre": c.proveedor.nombre if c.proveedor_id else "",
                "total": f"{c.total:.2f}",
                "fecha": c.fecha.isoformat(),
            }
            for c in compras_qs
        ]
        kilometrajes_recientes = [
            _serializar_registro_km(r)
            for r in RegistroKilometraje.objects.select_related("vehiculo", "registrado_por").order_by("-fecha", "-id")[:30]
        ]

        return Response(
            {
                "vehiculos": vehiculos_data,
                "alertas": alertas,
                "planes": planes_serializados,
                "ordenes": [_serializar_orden(o) for o in ordenes],
                "kilometrajes": kilometrajes_recientes,
                "proveedores": proveedores,
                "compras": compras,
            }
        )


class RegistroKilometrajeListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = RegistroKilometraje.objects.select_related("vehiculo", "registrado_por").order_by("-fecha", "-id")
        vehiculo_id = request.query_params.get("vehiculo_id")
        if vehiculo_id:
            qs = qs.filter(vehiculo_id=_parse_int(vehiculo_id, "vehiculo_id", min_value=1))
        return Response([_serializar_registro_km(r) for r in qs[:100]])

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        vehiculo_id = _parse_int(data.get("vehiculo"), "vehiculo", min_value=1)
        vehiculo = get_object_or_404(Vehiculo, pk=vehiculo_id, activo=True)
        kilometraje = _parse_int(data.get("kilometraje"), "kilometraje", min_value=0)
        origen = (data.get("origen") or OrigenKilometraje.MANUAL).strip()
        if origen not in OrigenKilometraje.values:
            raise ValidationError({"origen": "Origen inválido. Use 'ruta' o 'manual'."})
        fecha = _parse_date(data.get("fecha"), "fecha", default=timezone.localdate())
        observaciones = data.get("observaciones") or ""

        with transaction.atomic():
            vehiculo_locked = Vehiculo.objects.select_for_update().get(pk=vehiculo.pk)
            registro = registrar_kilometraje(
                vehiculo=vehiculo_locked,
                kilometraje=kilometraje,
                origen=origen,
                fecha=fecha,
                usuario=request.user,
                observaciones=observaciones,
            )
        return Response(_serializar_registro_km(registro), status=status.HTTP_201_CREATED)


class PlanMantenimientoListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        hoy = timezone.localdate()
        qs = PlanMantenimientoPreventivo.objects.select_related("vehiculo").order_by("vehiculo__codigo", "nombre_servicio")
        vehiculo_id = request.query_params.get("vehiculo_id")
        if vehiculo_id:
            qs = qs.filter(vehiculo_id=_parse_int(vehiculo_id, "vehiculo_id", min_value=1))
        solo_activos = request.query_params.get("activo", "true").lower() != "false"
        if solo_activos:
            qs = qs.filter(activo=True)
        return Response([_serializar_plan(p, hoy=hoy) for p in qs])

    def post(self, request):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede crear planes de mantenimiento preventivo.")
        data = request.data if isinstance(request.data, dict) else {}
        vehiculo_id = _parse_int(data.get("vehiculo"), "vehiculo", min_value=1)
        vehiculo = get_object_or_404(Vehiculo, pk=vehiculo_id, activo=True)
        nombre_servicio = (data.get("nombre_servicio") or "").strip()
        if not nombre_servicio:
            raise ValidationError({"nombre_servicio": "El nombre del servicio es requerido."})

        cada_km = _parse_int(data.get("cada_km"), "cada_km", allow_null=True, min_value=1)
        cada_dias = _parse_int(data.get("cada_dias"), "cada_dias", allow_null=True, min_value=1)
        if not cada_km and not cada_dias:
            raise ValidationError({"detail": "Debe especificar intervalo en kilómetros (cada_km) o en días (cada_dias)."})

        ultimo_km = _parse_int(data.get("ultimo_km", vehiculo.kilometraje_actual), "ultimo_km", min_value=0)
        ultima_fecha = _parse_date(data.get("ultima_fecha"), "ultima_fecha", default=timezone.localdate())
        proximo_km = _parse_int(data.get("proximo_km"), "proximo_km", allow_null=True, min_value=0)
        proxima_fecha = _parse_date(data.get("proxima_fecha"), "proxima_fecha", default=None)
        alerta_km_previo = _parse_int(data.get("alerta_km_previo", 500), "alerta_km_previo", min_value=0)
        alerta_dias_previo = _parse_int(data.get("alerta_dias_previo", 7), "alerta_dias_previo", min_value=0)

        plan = PlanMantenimientoPreventivo.objects.create(
            vehiculo=vehiculo,
            nombre_servicio=nombre_servicio[:120],
            cada_km=cada_km,
            cada_dias=cada_dias,
            ultimo_km=ultimo_km,
            ultima_fecha=ultima_fecha,
            proximo_km=proximo_km,
            proxima_fecha=proxima_fecha,
            alerta_km_previo=alerta_km_previo,
            alerta_dias_previo=alerta_dias_previo,
            activo=True,
        )
        return Response(_serializar_plan(plan), status=status.HTTP_201_CREATED)


class PlanMantenimientoDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede editar planes preventivos.")
        plan = get_object_or_404(PlanMantenimientoPreventivo.objects.select_related("vehiculo"), pk=pk)
        data = request.data if isinstance(request.data, dict) else {}

        if "nombre_servicio" in data:
            nombre = (data.get("nombre_servicio") or "").strip()
            if not nombre:
                raise ValidationError({"nombre_servicio": "No puede estar vacío."})
            plan.nombre_servicio = nombre[:120]
        if "cada_km" in data:
            plan.cada_km = _parse_int(data.get("cada_km"), "cada_km", allow_null=True, min_value=1)
        if "cada_dias" in data:
            plan.cada_dias = _parse_int(data.get("cada_dias"), "cada_dias", allow_null=True, min_value=1)
        if "ultimo_km" in data:
            plan.ultimo_km = _parse_int(data.get("ultimo_km"), "ultimo_km", min_value=0)
        if "ultima_fecha" in data:
            plan.ultima_fecha = _parse_date(data.get("ultima_fecha"), "ultima_fecha")
        if "proximo_km" in data:
            plan.proximo_km = _parse_int(data.get("proximo_km"), "proximo_km", allow_null=True, min_value=0)
        if "proxima_fecha" in data:
            plan.proxima_fecha = _parse_date(data.get("proxima_fecha"), "proxima_fecha")
        if "alerta_km_previo" in data:
            plan.alerta_km_previo = _parse_int(data.get("alerta_km_previo"), "alerta_km_previo", min_value=0)
        if "alerta_dias_previo" in data:
            plan.alerta_dias_previo = _parse_int(data.get("alerta_dias_previo"), "alerta_dias_previo", min_value=0)
        if "activo" in data:
            plan.activo = bool(data.get("activo"))

        plan.save()
        return Response(_serializar_plan(plan))

    def delete(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede eliminar planes preventivos.")
        plan = get_object_or_404(PlanMantenimientoPreventivo, pk=pk)
        plan.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AlertasMantenimientoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        hoy = timezone.localdate()
        planes = PlanMantenimientoPreventivo.objects.filter(activo=True, vehiculo__activo=True).select_related("vehiculo")
        alertas = []
        for plan in planes:
            item = _serializar_plan(plan, hoy=hoy)
            if item["estado_alerta"] in ("vencido", "proximo"):
                alertas.append(item)
        return Response({"count": len(alertas), "items": alertas})


def _avanzar_plan_preventivo(plan: PlanMantenimientoPreventivo, km_servicio: int, fecha_servicio: date):
    plan.ultimo_km = km_servicio
    plan.ultima_fecha = fecha_servicio
    plan.proximo_km = (km_servicio + plan.cada_km) if plan.cada_km else None
    plan.proxima_fecha = (fecha_servicio + timedelta(days=plan.cada_dias)) if plan.cada_dias else None
    plan.save()


class OrdenMantenimientoListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = OrdenMantenimiento.objects.select_related(
            "vehiculo", "plan_preventivo", "taller_proveedor", "compra_vinculada"
        ).order_by("-fecha_ingreso", "-id")
        vehiculo_id = request.query_params.get("vehiculo_id")
        if vehiculo_id:
            qs = qs.filter(vehiculo_id=_parse_int(vehiculo_id, "vehiculo_id", min_value=1))
        estado = request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)
        return Response([_serializar_orden(o) for o in qs[:150]])

    def post(self, request):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede crear órdenes de mantenimiento.")
        data = request.data if isinstance(request.data, dict) else {}

        vehiculo_id = _parse_int(data.get("vehiculo"), "vehiculo", min_value=1)
        vehiculo = get_object_or_404(Vehiculo, pk=vehiculo_id, activo=True)

        tipo = (data.get("tipo") or TipoOrdenMantenimiento.CORRECTIVO).strip()
        if tipo not in TipoOrdenMantenimiento.values:
            raise ValidationError({"tipo": "Tipo inválido. Use 'preventivo' o 'correctivo'."})

        descripcion = (data.get("descripcion") or "").strip()
        if not descripcion:
            raise ValidationError({"descripcion": "La descripción del trabajo es requerida."})

        estado = (data.get("estado") or EstadoOrdenMantenimiento.ABIERTA).strip()
        if estado not in EstadoOrdenMantenimiento.values:
            raise ValidationError({"estado": "Estado inválido."})

        plan_id = _parse_int(data.get("plan_preventivo"), "plan_preventivo", allow_null=True, min_value=1)
        plan = None
        if plan_id:
            plan = get_object_or_404(PlanMantenimientoPreventivo, pk=plan_id, vehiculo=vehiculo)

        taller_id = _parse_int(data.get("taller_proveedor"), "taller_proveedor", allow_null=True, min_value=1)
        taller = get_object_or_404(Proveedor, pk=taller_id) if taller_id else None

        compra_id = _parse_int(data.get("compra_vinculada"), "compra_vinculada", allow_null=True, min_value=1)
        compra = get_object_or_404(Compra, pk=compra_id) if compra_id else None

        fecha_ingreso = _parse_date(data.get("fecha_ingreso"), "fecha_ingreso", default=timezone.localdate())
        fecha_salida = _parse_date(data.get("fecha_salida"), "fecha_salida", default=None)
        kilometraje_ingreso = _parse_int(
            data.get("kilometraje_ingreso", vehiculo.kilometraje_actual), "kilometraje_ingreso", min_value=0
        )
        costo_mano_obra = _parse_decimal(data.get("costo_mano_obra"), "costo_mano_obra")
        costo_repuestos = _parse_decimal(data.get("costo_repuestos"), "costo_repuestos")

        with transaction.atomic():
            vehiculo_locked = Vehiculo.objects.select_for_update().get(pk=vehiculo.pk)
            if kilometraje_ingreso > (vehiculo_locked.kilometraje_actual or 0):
                vehiculo_locked.kilometraje_actual = kilometraje_ingreso
                vehiculo_locked.save(update_fields=["kilometraje_actual"])

            if estado == EstadoOrdenMantenimiento.COMPLETADA and fecha_salida is None:
                fecha_salida = timezone.localdate()

            orden = OrdenMantenimiento.objects.create(
                vehiculo=vehiculo_locked,
                plan_preventivo=plan,
                tipo=tipo,
                descripcion=descripcion,
                taller_proveedor=taller,
                fecha_ingreso=fecha_ingreso,
                fecha_salida=fecha_salida,
                kilometraje_ingreso=kilometraje_ingreso,
                estado=estado,
                costo_mano_obra=costo_mano_obra,
                costo_repuestos=costo_repuestos,
                compra_vinculada=compra,
                creado_por=request.user,
            )

            if orden.estado == EstadoOrdenMantenimiento.COMPLETADA and orden.plan_preventivo_id:
                km_serv = max(vehiculo_locked.kilometraje_actual or 0, orden.kilometraje_ingreso or 0)
                _avanzar_plan_preventivo(orden.plan_preventivo, km_serv, orden.fecha_salida or timezone.localdate())

            sincronizar_estado_mantenimiento_vehiculo(vehiculo_locked, orden)

        orden.refresh_from_db()
        return Response(_serializar_orden(orden), status=status.HTTP_201_CREATED)


class OrdenMantenimientoDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede modificar órdenes de mantenimiento.")
        data = request.data if isinstance(request.data, dict) else {}

        with transaction.atomic():
            orden = get_object_or_404(
                OrdenMantenimiento.objects.select_for_update().select_related(
                    "vehiculo", "plan_preventivo", "taller_proveedor", "compra_vinculada"
                ),
                pk=pk,
            )
            vehiculo_locked = Vehiculo.objects.select_for_update().get(pk=orden.vehiculo_id)
            estado_anterior = orden.estado

            if "tipo" in data:
                tipo = (data.get("tipo") or "").strip()
                if tipo not in TipoOrdenMantenimiento.values:
                    raise ValidationError({"tipo": "Tipo inválido."})
                orden.tipo = tipo
            if "descripcion" in data:
                desc = (data.get("descripcion") or "").strip()
                if not desc:
                    raise ValidationError({"descripcion": "La descripción no puede estar vacía."})
                orden.descripcion = desc
            if "taller_proveedor" in data:
                taller_id = _parse_int(data.get("taller_proveedor"), "taller_proveedor", allow_null=True, min_value=1)
                orden.taller_proveedor = get_object_or_404(Proveedor, pk=taller_id) if taller_id else None
            if "compra_vinculada" in data:
                compra_id = _parse_int(data.get("compra_vinculada"), "compra_vinculada", allow_null=True, min_value=1)
                orden.compra_vinculada = get_object_or_404(Compra, pk=compra_id) if compra_id else None
            if "fecha_ingreso" in data:
                orden.fecha_ingreso = _parse_date(data.get("fecha_ingreso"), "fecha_ingreso", default=orden.fecha_ingreso)
            if "fecha_salida" in data:
                orden.fecha_salida = _parse_date(data.get("fecha_salida"), "fecha_salida", default=None)
            if "kilometraje_ingreso" in data:
                km_ing = _parse_int(data.get("kilometraje_ingreso"), "kilometraje_ingreso", min_value=0)
                orden.kilometraje_ingreso = km_ing
                if km_ing > (vehiculo_locked.kilometraje_actual or 0):
                    vehiculo_locked.kilometraje_actual = km_ing
                    vehiculo_locked.save(update_fields=["kilometraje_actual"])
            if "costo_mano_obra" in data:
                orden.costo_mano_obra = _parse_decimal(data.get("costo_mano_obra"), "costo_mano_obra")
            if "costo_repuestos" in data:
                orden.costo_repuestos = _parse_decimal(data.get("costo_repuestos"), "costo_repuestos")
            if "estado" in data:
                nuevo_estado = (data.get("estado") or "").strip()
                if nuevo_estado not in EstadoOrdenMantenimiento.values:
                    raise ValidationError({"estado": "Estado inválido."})
                orden.estado = nuevo_estado
                if nuevo_estado == EstadoOrdenMantenimiento.COMPLETADA and orden.fecha_salida is None:
                    orden.fecha_salida = timezone.localdate()

            orden.save()

            if (
                estado_anterior != EstadoOrdenMantenimiento.COMPLETADA
                and orden.estado == EstadoOrdenMantenimiento.COMPLETADA
                and orden.plan_preventivo_id
            ):
                km_serv = max(vehiculo_locked.kilometraje_actual or 0, orden.kilometraje_ingreso or 0)
                _avanzar_plan_preventivo(orden.plan_preventivo, km_serv, orden.fecha_salida or timezone.localdate())

            sincronizar_estado_mantenimiento_vehiculo(vehiculo_locked, orden)

        orden.refresh_from_db()
        return Response(_serializar_orden(orden))


class ReporteCostosMantenimientoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        mes = (request.query_params.get("mes") or "").strip()
        fecha_desde = _parse_date(request.query_params.get("fecha_desde"), "fecha_desde", default=None)
        fecha_hasta = _parse_date(request.query_params.get("fecha_hasta"), "fecha_hasta", default=None)
        vehiculo_id = request.query_params.get("vehiculo_id")

        if mes and not fecha_desde and not fecha_hasta:
            try:
                year, month = [int(p) for p in mes.split("-")]
                fecha_desde = date(year, month, 1)
                if month == 12:
                    fecha_hasta = date(year + 1, 1, 1) - timedelta(days=1)
                else:
                    fecha_hasta = date(year, month + 1, 1) - timedelta(days=1)
            except Exception as exc:
                raise ValidationError({"mes": "Formato de mes inválido (use YYYY-MM)."}) from exc

        ordenes_qs = OrdenMantenimiento.objects.exclude(estado=EstadoOrdenMantenimiento.CANCELADA)
        km_qs = RegistroKilometraje.objects.all()

        if fecha_desde:
            ordenes_qs = ordenes_qs.filter(fecha_ingreso__gte=fecha_desde)
            km_qs = km_qs.filter(fecha__gte=fecha_desde)
        if fecha_hasta:
            ordenes_qs = ordenes_qs.filter(fecha_ingreso__lte=fecha_hasta)
            km_qs = km_qs.filter(fecha__lte=fecha_hasta)

        vehiculos_qs = Vehiculo.objects.filter(activo=True).order_by("codigo")
        if vehiculo_id:
            vid = _parse_int(vehiculo_id, "vehiculo_id", min_value=1)
            vehiculos_qs = vehiculos_qs.filter(id=vid)
            ordenes_qs = ordenes_qs.filter(vehiculo_id=vid)
            km_qs = km_qs.filter(vehiculo_id=vid)

        ordenes_por_v = {
            row["vehiculo_id"]: row
            for row in ordenes_qs.values("vehiculo_id").annotate(
                ordenes_count=Count("id"),
                costo_mano_obra=Sum("costo_mano_obra"),
                costo_repuestos=Sum("costo_repuestos"),
                costo_total=Sum("costo_total"),
            )
        }
        km_por_v = {
            row["vehiculo_id"]: row
            for row in km_qs.values("vehiculo_id").annotate(
                km_min=Min("kilometraje"),
                km_max=Max("kilometraje"),
                registros_count=Count("id"),
            )
        }

        filas = []
        total_ordenes = 0
        total_mano_obra = Decimal("0.00")
        total_repuestos = Decimal("0.00")
        total_costo = Decimal("0.00")

        for v in vehiculos_qs:
            agg = ordenes_por_v.get(v.id, {})
            km_agg = km_por_v.get(v.id, {})
            count_ord = agg.get("ordenes_count") or 0
            mano_obra = Decimal(agg.get("costo_mano_obra") or 0).quantize(Decimal("0.01"))
            repuestos = Decimal(agg.get("costo_repuestos") or 0).quantize(Decimal("0.01"))
            costo_tot = Decimal(agg.get("costo_total") or 0).quantize(Decimal("0.01"))

            if (km_agg.get("registros_count") or 0) >= 2:
                km_recorridos = max(0, (km_agg["km_max"] or 0) - (km_agg["km_min"] or 0))
            elif (v.kilometraje_actual or 0) > 0:
                km_recorridos = v.kilometraje_actual
            else:
                km_recorridos = 0

            if km_recorridos > 0 and costo_tot > 0:
                costo_por_km = (costo_tot / Decimal(km_recorridos)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                costo_por_km = Decimal("0.00")

            total_ordenes += count_ord
            total_mano_obra += mano_obra
            total_repuestos += repuestos
            total_costo += costo_tot

            filas.append(
                {
                    "vehiculo_id": v.id,
                    "vehiculo_codigo": v.codigo,
                    "vehiculo_nombre": v.nombre,
                    "kilometraje_actual": v.kilometraje_actual,
                    "ordenes_count": count_ord,
                    "costo_mano_obra": f"{mano_obra:.2f}",
                    "costo_repuestos": f"{repuestos:.2f}",
                    "costo_total": f"{costo_tot:.2f}",
                    "km_recorridos": km_recorridos,
                    "costo_por_km": f"{costo_por_km:.2f}",
                }
            )

        return Response(
            {
                "filtros": {
                    "mes": mes or None,
                    "fecha_desde": fecha_desde.isoformat() if fecha_desde else None,
                    "fecha_hasta": fecha_hasta.isoformat() if fecha_hasta else None,
                },
                "totales": {
                    "total_ordenes": total_ordenes,
                    "total_mano_obra": f"{total_mano_obra:.2f}",
                    "total_repuestos": f"{total_repuestos:.2f}",
                    "total_costo": f"{total_costo:.2f}",
                },
                "vehiculos": filas,
            }
        )
