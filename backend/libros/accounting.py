from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access

from .models import BitacoraContable, DocumentoVenta, EstadoPeriodo, PeriodoContable

MESES_NOMBRES = [
    "",
    "Enero",
    "Febrero",
    "Marzo",
    "Abril",
    "Mayo",
    "Junio",
    "Julio",
    "Agosto",
    "Septiembre",
    "Octubre",
    "Noviembre",
    "Diciembre",
]


class PeriodoCerradoError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)


def registrar_trazabilidad(usuario, modulo, accion, referencia, detalle, datos_anteriores=None, datos_nuevos=None):
    return BitacoraContable.objects.create(
        usuario=usuario if getattr(usuario, "is_authenticated", False) else None,
        modulo=modulo[:32],
        accion=accion[:40],
        referencia=(referencia or "")[:80],
        detalle=detalle,
        datos_anteriores=datos_anteriores,
        datos_nuevos=datos_nuevos,
    )


def verificar_periodo_abierto(fecha_op, usuario, modulo, referencia="", accion="modificacion"):
    if fecha_op is None:
        return
    hoy = timezone.localdate()
    anio, mes = fecha_op.year, fecha_op.month
    etiqueta = f"{MESES_NOMBRES[mes]} {anio}"

    periodo = PeriodoContable.objects.filter(anio=anio, mes=mes).first()
    if periodo is not None and periodo.estado == EstadoPeriodo.CERRADO:
        msg = f"El período contable de {etiqueta} está cerrado. No se permiten modificaciones."
        registrar_trazabilidad(
            usuario=usuario,
            modulo=modulo,
            accion="intento_bloqueado",
            referencia=referencia or f"{anio}-{mes:02d}",
            detalle=f"Intento bloqueado ({accion}): {msg}",
            datos_nuevos={"fecha": fecha_op.isoformat(), "estado_periodo": "cerrado"},
        )
        raise PeriodoCerradoError(msg)

    # Restricción por defecto para operaciones de meses anteriores sin reapertura explícita
    if (anio, mes) < (hoy.year, hoy.month):
        if periodo is None or periodo.estado != EstadoPeriodo.ABIERTO:
            msg = (
                f"No se pueden modificar operaciones de meses anteriores ({etiqueta}) "
                "sin reapertura autorizada por Gerencia."
            )
            registrar_trazabilidad(
                usuario=usuario,
                modulo=modulo,
                accion="intento_bloqueado",
                referencia=referencia or f"{anio}-{mes:02d}",
                detalle=f"Intento bloqueado ({accion}): {msg}",
                datos_nuevos={"fecha": fecha_op.isoformat(), "motivo": "mes_anterior"},
            )
            raise PeriodoCerradoError(msg)


def _calcular_totales_periodo(anio, mes):
    from facturacion.models import EstadoFactura, EstadoNota, Factura, FormaPago, NotaCredito, Pago

    zero = Decimal("0.00")
    facturas = Factura.objects.filter(
        estado=EstadoFactura.VIGENTE,
        fecha__year=anio,
        fecha__month=mes,
    )
    count_fac = facturas.count()
    if count_fac > 0:
        total_ventas = facturas.aggregate(t=Sum("total_documento"))["t"] or zero
        pagos = Pago.objects.filter(factura__in=facturas)
        total_efectivo = pagos.filter(forma=FormaPago.EFECTIVO).aggregate(t=Sum("monto"))["t"] or zero
        total_transferencia = pagos.filter(forma=FormaPago.TRANSFERENCIA).aggregate(t=Sum("monto"))["t"] or zero
        total_notas = (
            NotaCredito.objects.filter(factura__in=facturas, estado=EstadoNota.VIGENTE).aggregate(t=Sum("total"))["t"]
            or zero
        )
        total_credito = max(zero, total_ventas - total_efectivo - total_transferencia - total_notas)
        return {
            "total_facturas": count_fac,
            "total_ventas": total_ventas,
            "total_efectivo": total_efectivo,
            "total_transferencia": total_transferencia,
            "total_credito": total_credito,
            "total_notas_credito": total_notas,
        }

    # Si es un mes histórico del libro importado (DocumentoVenta), consolidarlo también
    docs = DocumentoVenta.objects.filter(estado="VIGENTE", fecha__year=anio, fecha__month=mes)
    count_docs = docs.count()
    total_ventas = docs.aggregate(t=Sum("total"))["t"] or zero
    total_credito = docs.filter(condicion="CREDITO").aggregate(t=Sum("total"))["t"] or zero
    total_efectivo = docs.filter(forma_pago__icontains="EFECTIVO").aggregate(t=Sum("total"))["t"] or zero
    total_transferencia = docs.filter(forma_pago__icontains="TRANSF").aggregate(t=Sum("total"))["t"] or zero
    return {
        "total_facturas": count_docs,
        "total_ventas": total_ventas,
        "total_efectivo": total_efectivo,
        "total_transferencia": total_transferencia,
        "total_credito": total_credito,
        "total_notas_credito": zero,
    }


@transaction.atomic
def cerrar_periodo(anio, mes, usuario, notas=""):
    if not (2000 <= anio <= 2100) or not (1 <= mes <= 12):
        raise ValidationError({"detail": "Indica un año y mes válidos (1 a 12)."})

    totales = _calcular_totales_periodo(anio, mes)
    periodo, created = PeriodoContable.objects.select_for_update().get_or_create(
        anio=anio,
        mes=mes,
        defaults={"estado": EstadoPeriodo.ABIERTO},
    )
    estado_previo = periodo.estado
    periodo.estado = EstadoPeriodo.CERRADO
    periodo.total_facturas = totales["total_facturas"]
    periodo.total_ventas = totales["total_ventas"]
    periodo.total_efectivo = totales["total_efectivo"]
    periodo.total_transferencia = totales["total_transferencia"]
    periodo.total_credito = totales["total_credito"]
    periodo.total_notas_credito = totales["total_notas_credito"]
    periodo.notas = (notas or "").strip()
    periodo.cerrado_por = usuario
    periodo.cerrado_en = timezone.now()
    periodo.save()

    etiqueta = f"{MESES_NOMBRES[mes]} {anio}"
    registrar_trazabilidad(
        usuario=usuario,
        modulo="contabilidad",
        accion="cierre_periodo",
        referencia=f"{anio}-{mes:02d}",
        detalle=f"Cierre de período {etiqueta}: {totales['total_facturas']} documentos, ventas L {totales['total_ventas']:.2f}. {periodo.notas}".strip(),
        datos_anteriores={"estado": estado_previo, "nuevo": created},
        datos_nuevos={
            "estado": "cerrado",
            "total_facturas": totales["total_facturas"],
            "total_ventas": f"{totales['total_ventas']:.2f}",
        },
    )
    return periodo


@transaction.atomic
def abrir_periodo(anio, mes, usuario, notas=""):
    if not (2000 <= anio <= 2100) or not (1 <= mes <= 12):
        raise ValidationError({"detail": "Indica un año y mes válidos (1 a 12)."})
    periodo, created = PeriodoContable.objects.select_for_update().get_or_create(
        anio=anio,
        mes=mes,
        defaults={"estado": EstadoPeriodo.ABIERTO, "notas": (notas or "").strip()},
    )
    estado_previo = None if created else periodo.estado
    if not created and periodo.estado == EstadoPeriodo.CERRADO:
        periodo.estado = EstadoPeriodo.ABIERTO
        periodo.reabierto_por = usuario
        periodo.reabierto_en = timezone.now()
    if notas:
        periodo.notas = (notas or "").strip()
    periodo.save()

    etiqueta = f"{MESES_NOMBRES[mes]} {anio}"
    registrar_trazabilidad(
        usuario=usuario,
        modulo="contabilidad",
        accion="apertura_periodo",
        referencia=f"{anio}-{mes:02d}",
        detalle=f"Apertura de período contable {etiqueta}. {periodo.notas}".strip(),
        datos_anteriores={"estado": estado_previo or "inexistente"},
        datos_nuevos={"estado": periodo.estado, "notas": periodo.notas},
    )
    return periodo


@transaction.atomic
def reabrir_periodo(periodo_id, usuario, motivo):
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise ValidationError({"motivo": "Indica un motivo claro (mínimo 5 caracteres) para reabrir el período."})
    periodo = get_object_or_404(PeriodoContable.objects.select_for_update(), pk=periodo_id)
    estado_previo = periodo.estado
    periodo.estado = EstadoPeriodo.ABIERTO
    periodo.reabierto_por = usuario
    periodo.reabierto_en = timezone.now()
    periodo.notas = f"Reabierto: {motivo}"
    periodo.save(update_fields=["estado", "reabierto_por", "reabierto_en", "notas", "actualizado_en"])

    etiqueta = f"{MESES_NOMBRES[periodo.mes]} {periodo.anio}"
    registrar_trazabilidad(
        usuario=usuario,
        modulo="contabilidad",
        accion="reapertura_periodo",
        referencia=f"{periodo.anio}-{periodo.mes:02d}",
        detalle=f"Período {etiqueta} reabierto por Gerencia. Motivo: {motivo}",
        datos_anteriores={"estado": estado_previo},
        datos_nuevos={"estado": "abierto", "motivo": motivo},
    )
    return periodo


def _serialize_periodo(p):
    return {
        "id": p.id,
        "anio": p.anio,
        "mes": p.mes,
        "mes_nombre": MESES_NOMBRES[p.mes],
        "etiqueta": f"{MESES_NOMBRES[p.mes]} {p.anio}",
        "estado": p.estado,
        "estado_label": p.get_estado_display(),
        "total_facturas": p.total_facturas,
        "total_ventas": f"{p.total_ventas:.2f}",
        "total_efectivo": f"{p.total_efectivo:.2f}",
        "total_transferencia": f"{p.total_transferencia:.2f}",
        "total_credito": f"{p.total_credito:.2f}",
        "total_notas_credito": f"{p.total_notas_credito:.2f}",
        "notas": p.notas,
        "cerrado_por": (p.cerrado_por.get_full_name().strip() or p.cerrado_por.username) if p.cerrado_por_id else "",
        "cerrado_en": p.cerrado_en.isoformat() if p.cerrado_en else None,
        "reabierto_por": (p.reabierto_por.get_full_name().strip() or p.reabierto_por.username) if p.reabierto_por_id else "",
        "reabierto_en": p.reabierto_en.isoformat() if p.reabierto_en else None,
    }


class PeriodoContableListView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        periodos = PeriodoContable.objects.select_related("cerrado_por", "reabierto_por").all()
        hoy = timezone.localdate()
        return Response(
            {
                "periodo_actual": {"anio": hoy.year, "mes": hoy.month, "etiqueta": f"{MESES_NOMBRES[hoy.month]} {hoy.year}"},
                "puede_cerrar": request.user.has_access("cierre.contable", "operate"),
                "puede_reabrir": request.user.has_access("usuarios.gestionar", "full"),
                "periodos": [_serialize_periodo(p) for p in periodos],
            }
        )


class PeriodoContableCerrarView(APIView):
    permission_classes = [IsAuthenticated, require_access("cierre.contable", "operate")]

    def post(self, request):
        try:
            anio = int(request.data.get("anio"))
            mes = int(request.data.get("mes"))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"detail": "Indica año y mes numéricos."}) from exc
        notas = request.data.get("notas") or ""
        periodo = cerrar_periodo(anio, mes, request.user, notas=notas)
        return Response(_serialize_periodo(periodo), status=status.HTTP_201_CREATED)


class PeriodoContableAbrirView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not request.user.has_access("usuarios.gestionar", "full"):
            raise PermissionDenied("Solo Gerencia puede abrir o habilitar un período contable.")
        try:
            anio = int(request.data.get("anio"))
            mes = int(request.data.get("mes"))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"detail": "Indica año y mes numéricos."}) from exc
        notas = request.data.get("notas") or ""
        periodo = abrir_periodo(anio, mes, request.user, notas=notas)
        return Response(_serialize_periodo(periodo), status=status.HTTP_201_CREATED)


class PeriodoContableReabrirView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not request.user.has_access("usuarios.gestionar", "full"):
            raise PermissionDenied("Solo Gerencia puede reabrir un período contable cerrado.")
        periodo = reabrir_periodo(pk, request.user, request.data.get("motivo"))
        return Response(_serialize_periodo(periodo))


class BitacoraContableListView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        qs = BitacoraContable.objects.select_related("usuario").all()
        modulo = (request.query_params.get("modulo") or "").strip()
        accion = (request.query_params.get("accion") or "").strip()
        desde = (request.query_params.get("desde") or "").strip()
        hasta = (request.query_params.get("hasta") or "").strip()
        q = (request.query_params.get("q") or "").strip()
        if modulo:
            qs = qs.filter(modulo=modulo)
        if accion:
            qs = qs.filter(accion=accion)
        if desde:
            qs = qs.filter(fecha_hora__date__gte=desde)
        if hasta:
            qs = qs.filter(fecha_hora__date__lte=hasta)
        if q:
            qs = qs.filter(
                Q(referencia__icontains=q)
                | Q(detalle__icontains=q)
                | Q(accion__icontains=q)
                | Q(usuario__username__icontains=q)
            )
        items = [
            {
                "id": b.id,
                "fecha_hora": b.fecha_hora.isoformat(),
                "usuario": (b.usuario.get_full_name().strip() or b.usuario.username) if b.usuario_id else "Sistema",
                "modulo": b.modulo,
                "accion": b.accion,
                "referencia": b.referencia,
                "detalle": b.detalle,
                "datos_anteriores": b.datos_anteriores,
                "datos_nuevos": b.datos_nuevos,
            }
            for b in qs[:200]
        ]
        return Response({"count": qs.count(), "results": items})
