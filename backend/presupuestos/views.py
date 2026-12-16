from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from libros.models import CuentaContable, TipoCuenta

from .models import EstadoPresupuesto, PresupuestoAnual, PresupuestoLinea
from .services import (
    calcular_comparativo_real_vs_presupuestado,
    calcular_flujo_caja_proyectado,
    clonar_presupuesto,
)


def _role_code(user) -> str:
    return getattr(getattr(user, "role", None), "code", "") or ""


def _puede_gestionar_presupuestos(user) -> bool:
    return bool(user.is_superuser or _role_code(user) in ("admin", "gerencia", "contador"))


def _puede_aprobar_presupuestos(user) -> bool:
    return bool(user.is_superuser or _role_code(user) in ("admin", "gerencia"))


def _parse_int(value, field_name: str, min_val: int = None, max_val: int = None, default=None):
    if value in (None, ""):
        if default is not None:
            return default
        raise ValidationError({field_name: "Este campo es requerido."})
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: "Debe ser un número entero válido."}) from exc
    if min_val is not None and parsed < min_val:
        raise ValidationError({field_name: f"Debe ser mayor o igual a {min_val}."})
    if max_val is not None and parsed > max_val:
        raise ValidationError({field_name: f"Debe ser menor o igual a {max_val}."})
    return parsed


def _parse_decimal(value, field_name: str) -> Decimal:
    if value in (None, ""):
        return Decimal("0.00")
    try:
        parsed = Decimal(str(value))
    except Exception as exc:
        raise ValidationError({field_name: "Debe ser un monto decimal válido."}) from exc
    if parsed < 0:
        raise ValidationError({field_name: "El monto no puede ser negativo."})
    return parsed.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _serializar_presupuesto(p: PresupuestoAnual, incluir_lineas: bool = False) -> dict:
    data = {
        "id": p.id,
        "anio": p.anio,
        "nombre": p.nombre,
        "version": p.version,
        "estado": p.estado,
        "estado_label": p.get_estado_display(),
        "notas": p.notas,
        "version_origen": p.version_origen_id,
        "creado_por_nombre": (
            (p.creado_por.get_full_name().strip() or p.creado_por.username)
            if p.creado_por_id
            else ""
        ),
        "aprobado_por_nombre": (
            (p.aprobado_por.get_full_name().strip() or p.aprobado_por.username)
            if p.aprobado_por_id
            else ""
        ),
        "aprobado_en": p.aprobado_en.isoformat() if p.aprobado_en else None,
        "creado_en": p.creado_en.isoformat(),
        "actualizado_en": p.actualizado_en.isoformat(),
    }
    if incluir_lineas:
        lineas = p.lineas.select_related("cuenta_contable").order_by("cuenta_contable__codigo", "mes")
        data["lineas"] = [
            {
                "id": l.id,
                "cuenta_contable": l.cuenta_contable_id,
                "cuenta_codigo": l.cuenta_contable.codigo,
                "cuenta_nombre": l.cuenta_contable.nombre,
                "cuenta_tipo": l.cuenta_contable.tipo,
                "mes": l.mes,
                "monto_presupuestado": f"{l.monto_presupuestado:.2f}",
                "notas": l.notas,
            }
            for l in lineas
        ]
    return data


class PresupuestoListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para consultar presupuestos.")
        qs = PresupuestoAnual.objects.select_related("creado_por", "aprobado_por").order_by("-anio", "-version", "-id")
        anio = request.query_params.get("anio")
        if anio:
            qs = qs.filter(anio=_parse_int(anio, "anio", min_val=2000, max_val=2100))
        cuentas = list(
            CuentaContable.objects.filter(activo=True, es_movimiento=True)
            .order_by("codigo")
            .values("id", "codigo", "nombre", "tipo", "naturaleza")
        )
        return Response(
            {
                "presupuestos": [_serializar_presupuesto(p) for p in qs],
                "cuentas_contables": cuentas,
            }
        )

    def post(self, request):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para crear presupuestos.")
        data = request.data if isinstance(request.data, dict) else {}
        anio = _parse_int(data.get("anio"), "anio", min_val=2000, max_val=2100)
        nombre = (data.get("nombre") or "").strip()
        if not nombre:
            raise ValidationError({"nombre": "El nombre del presupuesto es requerido."})
        version = _parse_int(data.get("version", 1), "version", min_val=1, default=1)
        notas = (data.get("notas") or "").strip()

        try:
            presupuesto = PresupuestoAnual.objects.create(
                anio=anio,
                nombre=nombre[:160],
                version=version,
                estado=EstadoPresupuesto.BORRADOR,
                notas=notas,
                creado_por=request.user,
            )
        except IntegrityError as exc:
            raise ValidationError({"detail": "Ya existe un presupuesto con ese año, nombre y versión."}) from exc

        return Response(_serializar_presupuesto(presupuesto, incluir_lineas=True), status=status.HTTP_201_CREATED)


class PresupuestoDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para consultar presupuestos.")
        presupuesto = get_object_or_404(
            PresupuestoAnual.objects.select_related("creado_por", "aprobado_por"), pk=pk
        )
        return Response(_serializar_presupuesto(presupuesto, incluir_lineas=True))

    def patch(self, request, pk):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para modificar presupuestos.")
        presupuesto = get_object_or_404(PresupuestoAnual, pk=pk)
        data = request.data if isinstance(request.data, dict) else {}

        if "nombre" in data:
            if presupuesto.estado != EstadoPresupuesto.BORRADOR:
                raise ValidationError({"detail": "Solo se puede renombrar un presupuesto en borrador."})
            nombre = (data.get("nombre") or "").strip()
            if not nombre:
                raise ValidationError({"nombre": "El nombre no puede estar vacío."})
            presupuesto.nombre = nombre[:160]

        if "notas" in data:
            presupuesto.notas = (data.get("notas") or "").strip()

        if "estado" in data:
            nuevo_estado = (data.get("estado") or "").strip()
            if nuevo_estado not in EstadoPresupuesto.values:
                raise ValidationError({"estado": "Estado inválido."})
            if nuevo_estado != presupuesto.estado:
                if nuevo_estado == EstadoPresupuesto.APROBADO:
                    if not _puede_aprobar_presupuestos(request.user):
                        raise PermissionDenied("Solo Gerencia o Admin puede aprobar presupuestos.")
                    if presupuesto.estado != EstadoPresupuesto.BORRADOR:
                        raise ValidationError({"estado": "Solo un borrador puede pasar a Aprobado."})
                    presupuesto.estado = EstadoPresupuesto.APROBADO
                    presupuesto.aprobado_por = request.user
                    presupuesto.aprobado_en = timezone.now()
                elif nuevo_estado == EstadoPresupuesto.CERRADO:
                    if not _puede_aprobar_presupuestos(request.user):
                        raise PermissionDenied("Solo Gerencia o Admin puede cerrar presupuestos.")
                    presupuesto.estado = EstadoPresupuesto.CERRADO
                else:
                    raise ValidationError({"estado": "No se puede revertir a borrador; use la opción Clonar versión."})

        try:
            presupuesto.save()
        except IntegrityError as exc:
            raise ValidationError({"detail": "Ya existe un presupuesto con ese año, nombre y versión."}) from exc
        return Response(_serializar_presupuesto(presupuesto, incluir_lineas=True))

    def delete(self, request, pk):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para eliminar presupuestos.")
        presupuesto = get_object_or_404(PresupuestoAnual, pk=pk)
        if presupuesto.estado != EstadoPresupuesto.BORRADOR:
            raise ValidationError({"detail": "Solo se pueden eliminar presupuestos en estado borrador."})
        presupuesto.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PresupuestoLineasBulkUpsertView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para editar líneas de presupuesto.")
        presupuesto = get_object_or_404(PresupuestoAnual, pk=pk)
        if presupuesto.estado != EstadoPresupuesto.BORRADOR:
            raise ValidationError({"detail": "Solo se pueden editar montos cuando el presupuesto está en borrador."})

        data = request.data if isinstance(request.data, dict) else {}
        lineas_raw = data.get("lineas")
        if not isinstance(lineas_raw, list):
            raise ValidationError({"lineas": "Se requiere una lista de líneas."})

        with transaction.atomic():
            for idx, item in enumerate(lineas_raw):
                if not isinstance(item, dict):
                    raise ValidationError({"lineas": f"Elemento #{idx + 1} inválido."})
                cuenta_id = _parse_int(item.get("cuenta_contable"), f"lineas[{idx}].cuenta_contable", min_val=1)
                cuenta = get_object_or_404(CuentaContable, pk=cuenta_id, activo=True)
                mes = _parse_int(item.get("mes"), f"lineas[{idx}].mes", min_val=1, max_val=12)
                monto = _parse_decimal(item.get("monto_presupuestado"), f"lineas[{idx}].monto_presupuestado")
                notas = (item.get("notas") or "").strip()[:240]

                PresupuestoLinea.objects.update_or_create(
                    presupuesto=presupuesto,
                    cuenta_contable=cuenta,
                    mes=mes,
                    defaults={"monto_presupuestado": monto, "notas": notas},
                )

        return Response(_serializar_presupuesto(presupuesto, incluir_lineas=True))


class PresupuestoClonarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para clonar presupuestos.")
        presupuesto = get_object_or_404(PresupuestoAnual, pk=pk)
        data = request.data if isinstance(request.data, dict) else {}
        nuevo_nombre = (data.get("nombre") or "").strip() or None
        clon = clonar_presupuesto(presupuesto, request.user, nuevo_nombre=nuevo_nombre)
        return Response(_serializar_presupuesto(clon, incluir_lineas=True), status=status.HTTP_201_CREATED)


class PresupuestoComparativoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para consultar el comparativo.")
        presupuesto = get_object_or_404(PresupuestoAnual, pk=pk)
        mes_desde = _parse_int(request.query_params.get("mes_desde"), "mes_desde", min_val=1, max_val=12, default=1)
        mes_hasta = _parse_int(request.query_params.get("mes_hasta"), "mes_hasta", min_val=1, max_val=12, default=12)
        if mes_desde > mes_hasta:
            raise ValidationError({"detail": "mes_desde no puede ser mayor que mes_hasta."})
        tipo_cuenta = (request.query_params.get("tipo_cuenta") or "").strip() or None
        if tipo_cuenta and tipo_cuenta not in TipoCuenta.values:
            raise ValidationError({"tipo_cuenta": "Tipo de cuenta inválido."})

        resultado = calcular_comparativo_real_vs_presupuestado(
            presupuesto=presupuesto,
            mes_desde=mes_desde,
            mes_hasta=mes_hasta,
            tipo_cuenta=tipo_cuenta,
        )
        return Response(resultado)


class FlujoCajaProyectadoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_gestionar_presupuestos(request.user):
            raise PermissionDenied("No tiene permisos para consultar el flujo proyectado.")
        hoy = timezone.localdate()
        anio = _parse_int(request.query_params.get("anio"), "anio", min_val=2000, max_val=2100, default=hoy.year)
        mes = _parse_int(request.query_params.get("mes"), "mes", min_val=1, max_val=12, default=hoy.month)
        presupuesto_id = request.query_params.get("presupuesto_id")
        pid = _parse_int(presupuesto_id, "presupuesto_id", min_val=1) if presupuesto_id else None

        resultado = calcular_flujo_caja_proyectado(anio=anio, mes=mes, presupuesto_id=pid)
        return Response(resultado)
