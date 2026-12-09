from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from clientes.models import PuntoVenta

from .models import EstadoFactura, EstadoTurnoCaja, Factura, FormaPago, MovimientoCaja, TurnoCaja


def _d2(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Monto inválido: {val}"}) from exc


def _totales_turno(turno):
    movs = list(turno.movimientos.all())
    ing_efectivo = sum(
        (m.monto for m in movs if m.tipo in ("ingreso_venta", "abono_cxc") and m.forma == FormaPago.EFECTIVO),
        Decimal("0.00"),
    )
    ing_transfer = sum(
        (m.monto for m in movs if m.tipo in ("ingreso_venta", "abono_cxc") and m.forma == FormaPago.TRANSFERENCIA),
        Decimal("0.00"),
    )
    egresos_ef = sum((m.monto for m in movs if m.tipo == "egreso" and m.forma == FormaPago.EFECTIVO), Decimal("0.00"))
    esperado_ef = turno.monto_inicial + ing_efectivo - egresos_ef
    return ing_efectivo, ing_transfer, egresos_ef, esperado_ef


def _serializar_turno(turno):
    ing_ef, ing_tr, egr_ef, esp_ef = _totales_turno(turno)
    return {
        "id": turno.id,
        "punto_id": turno.punto_id,
        "punto_nombre": turno.punto.name,
        "estado": turno.estado,
        "estado_label": turno.get_estado_display(),
        "usuario_apertura": turno.usuario_apertura.get_full_name().strip() or turno.usuario_apertura.username,
        "fecha_apertura": turno.fecha_apertura.isoformat(),
        "monto_inicial": f"{turno.monto_inicial:.2f}",
        "ingresos_efectivo": f"{ing_ef:.2f}",
        "egresos_efectivo": f"{egr_ef:.2f}",
        "efectivo_esperado": f"{(turno.efectivo_esperado if turno.estado == EstadoTurnoCaja.CERRADA else esp_ef):.2f}",
        "efectivo_contado": f"{turno.efectivo_contado:.2f}" if turno.efectivo_contado is not None else None,
        "transferencias_verificadas": f"{(turno.transferencias_verificadas if turno.estado == EstadoTurnoCaja.CERRADA else ing_tr):.2f}",
        "diferencia_efectivo": f"{turno.diferencia_efectivo:.2f}",
        "usuario_cierre": (
            (turno.usuario_cierre.get_full_name().strip() or turno.usuario_cierre.username)
            if turno.usuario_cierre_id
            else ""
        ),
        "fecha_cierre": turno.fecha_cierre.isoformat() if turno.fecha_cierre else None,
        "notas_cierre": turno.notas_cierre,
        "movimientos": [
            {
                "id": m.id,
                "tipo": m.tipo,
                "tipo_label": m.get_tipo_display(),
                "forma": m.forma,
                "monto": f"{m.monto:.2f}",
                "referencia": m.referencia,
                "nota": m.nota,
                "creado_en": m.creado_en.isoformat(),
            }
            for m in turno.movimientos.all()[:30]
        ],
    }


class TurnoCajaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        turnos = (
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos")
            .order_by("-fecha_apertura", "-id")[:30]
        )
        puntos = [{"id": p.id, "code": p.code, "name": p.name} for p in PuntoVenta.objects.all()]
        return Response(
            {
                "puntos": puntos,
                "turnos": [_serializar_turno(t) for t in turnos],
            }
        )

    def post(self, request):
        if not (request.user.has_access("facturacion.pdv", "operate") or request.user.has_access("contabilidad.libros", "operate")):
            raise PermissionDenied("No tienes permiso para abrir caja.")
        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        monto_inicial = _d2(request.data.get("monto_inicial") or "0.00")
        if monto_inicial < 0:
            raise ValidationError({"monto_inicial": "El fondo inicial no puede ser negativo."})

        with transaction.atomic():
            if TurnoCaja.objects.select_for_update().filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA).exists():
                raise ValidationError({"detail": f"Ya existe una caja abierta en {punto.name}. Ciérrala antes de abrir un nuevo turno."})
            turno = TurnoCaja.objects.create(
                punto=punto,
                usuario_apertura=request.user,
                monto_inicial=monto_inicial,
                estado=EstadoTurnoCaja.ABIERTA,
            )
        turno = TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre").prefetch_related("movimientos").get(pk=turno.pk)
        return Response({"turno": _serializar_turno(turno)}, status=status.HTTP_201_CREATED)


class TurnoCajaEgresoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not (request.user.has_access("facturacion.pdv", "operate") or request.user.has_access("contabilidad.libros", "operate")):
            raise PermissionDenied("No tienes permiso para registrar egresos de caja.")
        monto = _d2(request.data.get("monto"))
        if monto <= 0:
            raise ValidationError({"monto": "El egreso debe ser mayor que cero."})
        nota = (request.data.get("nota") or "").strip()
        if len(nota) < 3:
            raise ValidationError({"nota": "Indica el motivo del egreso."})

        with transaction.atomic():
            turno = get_object_or_404(TurnoCaja.objects.select_for_update(), pk=pk)
            if turno.estado != EstadoTurnoCaja.ABIERTA:
                raise ValidationError({"detail": "Esta caja ya está cerrada."})
            MovimientoCaja.objects.create(
                turno=turno,
                tipo="egreso",
                forma=FormaPago.EFECTIVO,
                monto=monto,
                referencia=(request.data.get("referencia") or "").strip()[:80],
                nota=nota[:200],
                creado_por=request.user,
            )
        turno = TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre").prefetch_related("movimientos").get(pk=pk)
        return Response({"turno": _serializar_turno(turno)}, status=status.HTTP_201_CREATED)


class TurnoCajaCerrarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not (request.user.has_access("facturacion.pdv", "operate") or request.user.has_access("contabilidad.libros", "operate")):
            raise PermissionDenied("No tienes permiso para cerrar caja.")
        efectivo_contado = _d2(request.data.get("efectivo_contado"))
        if efectivo_contado < 0:
            raise ValidationError({"efectivo_contado": "El efectivo contado no puede ser negativo."})

        with transaction.atomic():
            turno = get_object_or_404(TurnoCaja.objects.select_for_update().prefetch_related("movimientos"), pk=pk)
            if turno.estado != EstadoTurnoCaja.ABIERTA:
                raise ValidationError({"detail": "Este turno de caja ya fue cerrado."})
            _ing_ef, ing_tr, _egr_ef, esp_ef = _totales_turno(turno)
            turno.efectivo_esperado = esp_ef
            turno.efectivo_contado = efectivo_contado
            turno.transferencias_verificadas = ing_tr
            turno.diferencia_efectivo = efectivo_contado - esp_ef
            turno.estado = EstadoTurnoCaja.CERRADA
            turno.usuario_cierre = request.user
            turno.fecha_cierre = timezone.now()
            turno.notas_cierre = (request.data.get("notas_cierre") or "").strip()
            turno.save(
                update_fields=[
                    "efectivo_esperado",
                    "efectivo_contado",
                    "transferencias_verificadas",
                    "diferencia_efectivo",
                    "estado",
                    "usuario_cierre",
                    "fecha_cierre",
                    "notas_cierre",
                ]
            )
        turno = TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre").prefetch_related("movimientos").get(pk=pk)
        return Response({"turno": _serializar_turno(turno)})


class CxCListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        facturas = (
            Factura.objects.filter(estado=EstadoFactura.VIGENTE)
            .select_related("cliente", "punto")
            .prefetch_related("lineas", "pagos", "notas")
            .order_by("fecha_vencimiento", "-fecha", "-id")
        )
        hoy = timezone.localdate()
        cartera = []
        total_cartera = Decimal("0.00")
        total_vencido = Decimal("0.00")
        for f in facturas:
            saldo = f.saldo()
            if saldo <= 0:
                continue
            vencida = bool(f.fecha_vencimiento and f.fecha_vencimiento < hoy)
            dias_mora = (hoy - f.fecha_vencimiento).days if vencida else 0
            total_cartera += saldo
            if vencida:
                total_vencido += saldo
            cartera.append(
                {
                    "factura_id": f.id,
                    "codigo": f.codigo,
                    "numero_fiscal": f"{f.serie}-{f.numero}" if f.numero else f.codigo,
                    "fecha": f.fecha.isoformat(),
                    "fecha_vencimiento": f.fecha_vencimiento.isoformat() if f.fecha_vencimiento else None,
                    "vencida": vencida,
                    "dias_mora": dias_mora,
                    "punto_nombre": f.punto.name,
                    "cliente_id": f.cliente_id,
                    "cliente_codigo": f.cliente.codigo,
                    "cliente_nombre": f.cliente.nombre,
                    "cliente_telefono": f.cliente.telefono,
                    "limite_credito": f"{(f.cliente.limite_credito or Decimal('0.00')):.2f}",
                    "total": f"{f.total():.2f}",
                    "pagado": f"{f.pagado():.2f}",
                    "saldo": f"{saldo:.2f}",
                }
            )
        return Response(
            {
                "total_cartera": f"{total_cartera:.2f}",
                "total_vencido": f"{total_vencido:.2f}",
                "cuentas": cartera,
            }
        )
