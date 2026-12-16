import calendar
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Carga, GastoDirectoRuta, Ruta, TipoGastoRuta, Vehiculo

User = get_user_model()


def _role_code(user) -> str:
    return getattr(getattr(user, "role", None), "code", "") or ""


def _es_admin_gerencia_contador(user) -> bool:
    return bool(user.is_superuser or _role_code(user) in ("admin", "gerencia", "contador"))


def _puede_ver_gastos(user) -> bool:
    return bool(
        _es_admin_gerencia_contador(user)
        or user.has_access("reportes.finanzas", "view")
        or user.has_access("distribucion.retorno", "view")
    )


def _puede_crear_gastos(user) -> bool:
    return bool(_es_admin_gerencia_contador(user) or user.has_access("distribucion.retorno", "operate"))


def _parse_decimal_pos(value, field_name: str) -> Decimal:
    try:
        dec = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({field_name: "Debe ser un monto decimal válido."}) from exc
    if dec <= 0:
        raise ValidationError({field_name: "El monto debe ser mayor que cero."})
    return dec


def _parse_date(value, field_name: str, default=None):
    if value in (None, ""):
        return default
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ValidationError({field_name: "Formato de fecha inválido (YYYY-MM-DD)."}) from exc


def _serializar_gasto(g: GastoDirectoRuta) -> dict:
    vendedor_nombre = ""
    if g.vendedor_id:
        vendedor_nombre = g.vendedor.get_full_name().strip() or g.vendedor.username
    elif g.vehiculo_id and g.vehiculo.vendedor_id:
        vendedor_nombre = g.vehiculo.vendedor.get_full_name().strip() or g.vehiculo.vendedor.username

    return {
        "id": g.id,
        "carga": g.carga_id,
        "carga_label": f"Carga #{g.carga_id} ({g.carga.fecha})" if g.carga_id else "",
        "vehiculo": g.vehiculo_id,
        "vehiculo_nombre": g.vehiculo.nombre if g.vehiculo_id else "",
        "ruta": g.ruta_id,
        "ruta_codigo": g.ruta_codigo or "",
        "ruta_nombre": g.ruta.nombre if g.ruta_id else (g.ruta_codigo or "Sin ruta"),
        "vendedor": g.vendedor_id,
        "vendedor_nombre": vendedor_nombre or "Sin asignar",
        "fecha": g.fecha.isoformat(),
        "tipo": g.tipo,
        "tipo_label": g.get_tipo_display(),
        "monto": f"{g.monto:.2f}",
        "comprobante_ref": g.comprobante_ref,
        "observaciones": g.observaciones,
        "registrado_por_nombre": (
            (g.registrado_por.get_full_name().strip() or g.registrado_por.username)
            if g.registrado_por_id
            else ""
        ),
        "creado_en": g.creado_en.isoformat(),
    }


class GastoDirectoRutaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_gastos(request.user):
            raise PermissionDenied("No tiene permisos para consultar gastos directos de ruta.")

        qs = GastoDirectoRuta.objects.select_related(
            "carga",
            "vehiculo",
            "vehiculo__vendedor",
            "ruta",
            "vendedor",
            "registrado_por",
        ).order_by("-fecha", "-id")

        mes = (request.query_params.get("mes") or "").strip()
        desde = (request.query_params.get("desde") or "").strip()
        hasta = (request.query_params.get("hasta") or "").strip()
        if mes and not desde and not hasta:
            try:
                year_s, month_s = mes.split("-", 1)
                y, m = int(year_s), int(month_s)
                last_day = calendar.monthrange(y, m)[1]
                desde = f"{y:04d}-{m:02d}-01"
                hasta = f"{y:04d}-{m:02d}-{last_day:02d}"
            except ValueError:
                raise ValidationError({"mes": "Formato de mes inválido (YYYY-MM)."})

        if desde:
            qs = qs.filter(fecha__gte=_parse_date(desde, "desde"))
        if hasta:
            qs = qs.filter(fecha__lte=_parse_date(hasta, "hasta"))

        vehiculo_id = (request.query_params.get("vehiculo") or "").strip()
        if vehiculo_id and vehiculo_id.isdigit():
            qs = qs.filter(vehiculo_id=int(vehiculo_id))

        carga_id = (request.query_params.get("carga") or "").strip()
        if carga_id and carga_id.isdigit():
            qs = qs.filter(carga_id=int(carga_id))

        ruta_val = (request.query_params.get("ruta") or "").strip().lower()
        if ruta_val:
            qs = qs.filter(Q(ruta_codigo__iexact=ruta_val) | Q(ruta__codigo__iexact=ruta_val))

        vendedor_id = (request.query_params.get("vendedor") or "").strip()
        if vendedor_id and vendedor_id.isdigit():
            vid = int(vendedor_id)
            qs = qs.filter(Q(vendedor_id=vid) | Q(vehiculo__vendedor_id=vid))

        tipo = (request.query_params.get("tipo") or "").strip()
        if tipo:
            qs = qs.filter(tipo=tipo)

        items = list(qs)
        total_monto = sum((g.monto for g in items), Decimal("0.00"))
        por_tipo = {}
        for choice_val, _choice_label in TipoGastoRuta.choices:
            por_tipo[choice_val] = "0.00"
        acum = {choice_val: Decimal("0.00") for choice_val, _ in TipoGastoRuta.choices}
        for g in items:
            acum[g.tipo] = acum.get(g.tipo, Decimal("0.00")) + g.monto
        for k, v in acum.items():
            por_tipo[k] = f"{v:.2f}"

        return Response(
            {
                "gastos": [_serializar_gasto(g) for g in items],
                "total_monto": f"{total_monto:.2f}",
                "por_tipo": por_tipo,
                "tipos": [{"value": v, "label": l} for v, l in TipoGastoRuta.choices],
            }
        )

    def post(self, request):
        if not _puede_crear_gastos(request.user):
            raise PermissionDenied("No tiene permisos para registrar gastos directos de ruta.")

        data = request.data if isinstance(request.data, dict) else {}
        carga = None
        if data.get("carga") not in (None, ""):
            carga = get_object_or_404(Carga.objects.select_related("vehiculo__vendedor"), pk=data["carga"])

        vehiculo = None
        if data.get("vehiculo") not in (None, ""):
            vehiculo = get_object_or_404(Vehiculo.objects.select_related("vendedor"), pk=data["vehiculo"])

        ruta = None
        if data.get("ruta") not in (None, ""):
            ruta = get_object_or_404(Ruta, pk=data["ruta"])

        ruta_codigo = (data.get("ruta_codigo") or "").strip().lower()
        if not any([carga, vehiculo, ruta, ruta_codigo]):
            raise ValidationError({"detail": "Debe indicar al menos una carga, vehículo o ruta."})

        vendedor = None
        if data.get("vendedor") not in (None, ""):
            vendedor = get_object_or_404(User, pk=data["vendedor"])

        tipo = (data.get("tipo") or TipoGastoRuta.COMBUSTIBLE).strip()
        if tipo not in TipoGastoRuta.values:
            raise ValidationError({"tipo": "Tipo de gasto inválido."})

        monto = _parse_decimal_pos(data.get("monto"), "monto")
        fecha = _parse_date(data.get("fecha"), "fecha", default=timezone.localdate())
        comprobante_ref = (data.get("comprobante_ref") or "").strip()[:80]
        observaciones = (data.get("observaciones") or "").strip()

        gasto = GastoDirectoRuta.objects.create(
            carga=carga,
            vehiculo=vehiculo,
            ruta=ruta,
            ruta_codigo=ruta_codigo,
            vendedor=vendedor,
            fecha=fecha,
            tipo=tipo,
            monto=monto,
            comprobante_ref=comprobante_ref,
            observaciones=observaciones,
            registrado_por=request.user,
        )
        return Response(_serializar_gasto(gasto), status=status.HTTP_201_CREATED)


class GastoDirectoRutaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not _puede_ver_gastos(request.user):
            raise PermissionDenied("No tiene permisos para consultar gastos directos de ruta.")
        gasto = get_object_or_404(
            GastoDirectoRuta.objects.select_related("carga", "vehiculo", "ruta", "vendedor", "registrado_por"),
            pk=pk,
        )
        return Response(_serializar_gasto(gasto))

    def patch(self, request, pk):
        if not _es_admin_gerencia_contador(request.user):
            raise PermissionDenied("Solo Gerencia, Contabilidad o Admin puede modificar gastos de ruta.")
        gasto = get_object_or_404(GastoDirectoRuta, pk=pk)
        data = request.data if isinstance(request.data, dict) else {}

        if "tipo" in data:
            tipo = (data.get("tipo") or "").strip()
            if tipo not in TipoGastoRuta.values:
                raise ValidationError({"tipo": "Tipo de gasto inválido."})
            gasto.tipo = tipo
        if "monto" in data:
            gasto.monto = _parse_decimal_pos(data.get("monto"), "monto")
        if "fecha" in data:
            gasto.fecha = _parse_date(data.get("fecha"), "fecha")
        if "comprobante_ref" in data:
            gasto.comprobante_ref = (data.get("comprobante_ref") or "").strip()[:80]
        if "observaciones" in data:
            gasto.observaciones = (data.get("observaciones") or "").strip()
        if "ruta_codigo" in data:
            gasto.ruta_codigo = (data.get("ruta_codigo") or "").strip().lower()

        gasto.save()
        return Response(_serializar_gasto(gasto))

    def delete(self, request, pk):
        if not _es_admin_gerencia_contador(request.user):
            raise PermissionDenied("Solo Gerencia, Contabilidad o Admin puede eliminar gastos de ruta.")
        gasto = get_object_or_404(GastoDirectoRuta, pk=pk)
        gasto.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
