from datetime import date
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
from bodega.models import Compra, EstadoCompra
from facturacion.models import Factura

from .accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
from .models import (
    CuentaContable,
    EstadoPartida,
    NaturalezaCuenta,
    PartidaContable,
    PartidaLinea,
    ReglaContable,
    TipoCuenta,
    TipoPartida,
)
from .motor_contable import ZERO, _d2, crear_partida_contable, seed_catalogo_y_reglas


def _es_gerencia_o_contabilidad(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia", "contador"))


def _require_finanzas(user):
    if not (_es_gerencia_o_contabilidad(user) or user.has_access("contabilidad.libros")):
        raise PermissionDenied("Solo Gerencia o Contabilidad pueden acceder a este módulo.")


def _parse_date(raw: str, default=None):
    cleaned = (raw or "").strip()
    if not cleaned:
        return default
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": f"Fecha inválida '{cleaned}'. Usa formato YYYY-MM-DD."}) from exc


def _fmt(val) -> str:
    return f"{_d2(val):.2f}"


def _serializar_cuenta(c: CuentaContable):
    return {
        "id": c.id,
        "codigo": c.codigo,
        "nombre": c.nombre,
        "tipo": c.tipo,
        "tipo_label": c.get_tipo_display(),
        "naturaleza": c.naturaleza,
        "naturaleza_label": c.get_naturaleza_display(),
        "es_movimiento": c.es_movimiento,
        "padre_id": c.padre_id,
        "padre_codigo": c.padre.codigo if c.padre_id else "",
        "nivel": c.nivel,
        "activo": c.activo,
        "notas": c.notas,
    }


def _serializar_partida(p: PartidaContable):
    return {
        "id": p.id,
        "numero": p.numero,
        "fecha": p.fecha.isoformat(),
        "tipo": p.tipo,
        "tipo_label": p.get_tipo_display(),
        "estado": p.estado,
        "estado_label": p.get_estado_display(),
        "concepto": p.concepto,
        "referencia": p.referencia,
        "origen_modulo": p.origen_modulo,
        "origen_evento": p.origen_evento,
        "clave_unica": p.clave_unica or "",
        "total_debe": _fmt(p.total_debe),
        "total_haber": _fmt(p.total_haber),
        "notas": p.notas,
        "creado_por": (p.creado_por.get_full_name().strip() or p.creado_por.username) if p.creado_por_id else "Sistema",
        "creado_en": p.creado_en.isoformat(),
        "lineas": [
            {
                "id": l.id,
                "cuenta_id": l.cuenta_id,
                "cuenta_codigo": l.cuenta.codigo,
                "cuenta_nombre": l.cuenta.nombre,
                "descripcion": l.descripcion,
                "debe": _fmt(l.debe),
                "haber": _fmt(l.haber),
            }
            for l in p.lineas.all()
        ],
    }


class CuentaContableListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        if not CuentaContable.objects.exists():
            seed_catalogo_y_reglas()
        qs = CuentaContable.objects.select_related("padre").order_by("codigo")
        if request.query_params.get("solo_movimiento") == "1":
            qs = qs.filter(es_movimiento=True)
        if request.query_params.get("solo_activas") == "1":
            qs = qs.filter(activo=True)
        return Response(
            {
                "cuentas": [_serializar_cuenta(c) for c in qs],
                "tipos": [{"code": k, "label": v} for k, v in TipoCuenta.choices],
                "naturalezas": [{"code": k, "label": v} for k, v in NaturalezaCuenta.choices],
                "puede_editar": _es_gerencia_o_contabilidad(request.user),
            }
        )

    def post(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden crear cuentas contables.")
        codigo = (request.data.get("codigo") or "").strip()
        nombre = (request.data.get("nombre") or "").strip()
        tipo = (request.data.get("tipo") or "").strip()
        naturaleza = (request.data.get("naturaleza") or "").strip()
        es_movimiento = bool(request.data.get("es_movimiento", True))
        padre_id = request.data.get("padre_id") or None
        notas = (request.data.get("notas") or "").strip()[:255]

        if not codigo or not nombre:
            raise ValidationError({"detail": "El código y nombre de la cuenta son obligatorios."})
        if tipo not in TipoCuenta.values:
            raise ValidationError({"tipo": "Tipo de cuenta inválido."})
        if naturaleza not in NaturalezaCuenta.values:
            raise ValidationError({"naturaleza": "Naturaleza inválida (deudora o acreedora)."})
        if CuentaContable.objects.filter(codigo=codigo).exists():
            raise ValidationError({"codigo": f"Ya existe una cuenta con el código {codigo}."})

        padre = get_object_or_404(CuentaContable, pk=padre_id) if padre_id else None
        if padre and padre.es_movimiento:
            raise ValidationError({"padre_id": "La cuenta padre debe ser una cuenta de agrupación, no de movimiento."})
        nivel = (padre.nivel + 1) if padre else 1

        cuenta = CuentaContable.objects.create(
            codigo=codigo,
            nombre=nombre,
            tipo=tipo,
            naturaleza=naturaleza,
            es_movimiento=es_movimiento,
            padre=padre,
            nivel=nivel,
            activo=True,
            notas=notas,
        )
        registrar_trazabilidad(
            usuario=request.user,
            modulo="contabilidad",
            accion="cuenta_creada",
            referencia=cuenta.codigo,
            detalle=f"Cuenta contable {cuenta.codigo} ({cuenta.nombre}) creada.",
            datos_nuevos=_serializar_cuenta(cuenta),
        )
        return Response(_serializar_cuenta(cuenta), status=status.HTTP_201_CREATED)


class CuentaContableDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def patch(self, request, pk):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden modificar el catálogo.")
        cuenta = get_object_or_404(CuentaContable, pk=pk)
        if "nombre" in request.data and (request.data["nombre"] or "").strip():
            cuenta.nombre = request.data["nombre"].strip()[:160]
        if "activo" in request.data:
            cuenta.activo = bool(request.data["activo"])
        if "es_movimiento" in request.data:
            nuevo_mov = bool(request.data["es_movimiento"])
            if not nuevo_mov and PartidaLinea.objects.filter(cuenta=cuenta).exists():
                raise ValidationError({"es_movimiento": "No se puede convertir en agrupación una cuenta que ya tiene movimientos."})
            cuenta.es_movimiento = nuevo_mov
        if "notas" in request.data:
            cuenta.notas = (request.data.get("notas") or "").strip()[:255]
        cuenta.save()
        return Response(_serializar_cuenta(cuenta))


class ReglaContableListView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        seed_catalogo_y_reglas()
        reglas = ReglaContable.objects.select_related("cuenta_debe", "cuenta_haber", "actualizado_por").all()
        cuentas_mov = CuentaContable.objects.filter(es_movimiento=True, activo=True).order_by("codigo")
        return Response(
            {
                "puede_editar": _es_gerencia_o_contabilidad(request.user),
                "reglas": [
                    {
                        "id": r.id,
                        "clave": r.clave,
                        "nombre": r.nombre,
                        "categoria": r.categoria,
                        "descripcion": r.descripcion,
                        "cuenta_debe_id": r.cuenta_debe_id,
                        "cuenta_debe_label": str(r.cuenta_debe) if r.cuenta_debe_id else "",
                        "cuenta_haber_id": r.cuenta_haber_id,
                        "cuenta_haber_label": str(r.cuenta_haber) if r.cuenta_haber_id else "",
                        "activo": r.activo,
                    }
                    for r in reglas
                ],
                "cuentas_movimiento": [_serializar_cuenta(c) for c in cuentas_mov],
            }
        )


class ReglaContableUpdateView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def patch(self, request, pk):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden editar reglas de contabilización.")
        regla = get_object_or_404(ReglaContable, pk=pk)
        antes = {"cuenta_debe_id": regla.cuenta_debe_id, "cuenta_haber_id": regla.cuenta_haber_id, "activo": regla.activo}

        if "cuenta_debe_id" in request.data:
            cid = request.data.get("cuenta_debe_id")
            if cid:
                c = get_object_or_404(CuentaContable, pk=cid)
                if not c.es_movimiento or not c.activo:
                    raise ValidationError({"cuenta_debe_id": "La cuenta Debe debe ser una cuenta de movimiento activa."})
                regla.cuenta_debe = c
            else:
                regla.cuenta_debe = None

        if "cuenta_haber_id" in request.data:
            cid = request.data.get("cuenta_haber_id")
            if cid:
                c = get_object_or_404(CuentaContable, pk=cid)
                if not c.es_movimiento or not c.activo:
                    raise ValidationError({"cuenta_haber_id": "La cuenta Haber debe ser una cuenta de movimiento activa."})
                regla.cuenta_haber = c
            else:
                regla.cuenta_haber = None

        if "activo" in request.data:
            regla.activo = bool(request.data["activo"])
        regla.actualizado_por = request.user
        regla.save()

        registrar_trazabilidad(
            usuario=request.user,
            modulo="contabilidad",
            accion="regla_contable_actualizada",
            referencia=regla.clave,
            detalle=f"Regla '{regla.nombre}' actualizada.",
            datos_anteriores=antes,
            datos_nuevos={"cuenta_debe_id": regla.cuenta_debe_id, "cuenta_haber_id": regla.cuenta_haber_id, "activo": regla.activo},
        )
        return Response(
            {
                "id": regla.id,
                "clave": regla.clave,
                "nombre": regla.nombre,
                "categoria": regla.categoria,
                "descripcion": regla.descripcion,
                "cuenta_debe_id": regla.cuenta_debe_id,
                "cuenta_debe_label": str(regla.cuenta_debe) if regla.cuenta_debe_id else "",
                "cuenta_haber_id": regla.cuenta_haber_id,
                "cuenta_haber_label": str(regla.cuenta_haber) if regla.cuenta_haber_id else "",
                "activo": regla.activo,
            }
        )


class PartidaContableListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        _require_finanzas(request.user)
        desde = _parse_date(request.query_params.get("desde") or "")
        hasta = _parse_date(request.query_params.get("hasta") or "")
        tipo = (request.query_params.get("tipo") or "").strip()
        estado = (request.query_params.get("estado") or "").strip()
        q = (request.query_params.get("q") or "").strip()

        qs = PartidaContable.objects.select_related("creado_por").prefetch_related("lineas__cuenta").order_by("fecha", "id")
        if desde:
            qs = qs.filter(fecha__gte=desde)
        if hasta:
            qs = qs.filter(fecha__lte=hasta)
        if tipo:
            qs = qs.filter(tipo=tipo)
        if estado:
            qs = qs.filter(estado=estado)
        if q:
            qs = qs.filter(
                Q(numero__icontains=q)
                | Q(concepto__icontains=q)
                | Q(referencia__icontains=q)
                | Q(lineas__cuenta__codigo__icontains=q)
                | Q(lineas__cuenta__nombre__icontains=q)
            ).distinct()

        items = list(qs[:500])
        tot_debe = sum((p.total_debe for p in items if p.estado == EstadoPartida.CONTABILIZADA), ZERO)
        tot_haber = sum((p.total_haber for p in items if p.estado == EstadoPartida.CONTABILIZADA), ZERO)

        return Response(
            {
                "count": qs.count(),
                "total_debe": _fmt(tot_debe),
                "total_haber": _fmt(tot_haber),
                "partidas": [_serializar_partida(p) for p in items],
            }
        )

    def post(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden registrar partidas manuales.")
        fecha = _parse_date(request.data.get("fecha") or "", default=timezone.localdate())
        tipo = (request.data.get("tipo") or TipoPartida.MANUAL).strip()
        if tipo not in (TipoPartida.MANUAL, TipoPartida.APERTURA, TipoPartida.AJUSTE, TipoPartida.DEPRECIACION, TipoPartida.CIERRE):
            raise ValidationError({"tipo": "Tipo de partida manual inválido."})
        concepto = (request.data.get("concepto") or "").strip()
        if len(concepto) < 4:
            raise ValidationError({"concepto": "Indica un concepto claro (mínimo 4 caracteres)."})
        referencia = (request.data.get("referencia") or "").strip()
        notas = (request.data.get("notas") or "").strip()
        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or len(raw_lineas) < 2:
            raise ValidationError({"lineas": "Una partida requiere al menos 2 líneas (Debe y Haber)."})

        lineas_prep = []
        for item in raw_lineas:
            cid = item.get("cuenta_id")
            if not cid:
                raise ValidationError({"lineas": "Todas las líneas deben seleccionar una cuenta contable."})
            lineas_prep.append(
                {
                    "cuenta": int(cid),
                    "descripcion": item.get("descripcion") or concepto[:120],
                    "debe": item.get("debe") or 0,
                    "haber": item.get("haber") or 0,
                }
            )

        try:
            with transaction.atomic():
                partida = crear_partida_contable(
                    fecha=fecha,
                    tipo=tipo,
                    concepto=concepto,
                    lineas=lineas_prep,
                    usuario=request.user,
                    referencia=referencia,
                    origen_modulo="contabilidad",
                    origen_evento=f"partida_{tipo}",
                    notas=notas,
                    validar_periodo=True,
                )
                registrar_trazabilidad(
                    usuario=request.user,
                    modulo="contabilidad",
                    accion="partida_manual_creada",
                    referencia=partida.numero,
                    detalle=f"Partida {partida.get_tipo_display()} {partida.numero} ({fecha.isoformat()}) por L {partida.total_debe:.2f}: {concepto}",
                    datos_nuevos={"partida_id": partida.id, "total": _fmt(partida.total_debe)},
                )
        except PeriodoCerradoError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        partida = PartidaContable.objects.select_related("creado_por").prefetch_related("lineas__cuenta").get(pk=partida.pk)
        return Response(_serializar_partida(partida), status=status.HTTP_201_CREATED)


class PartidaContableAnularView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def post(self, request, pk):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden anular partidas manuales.")
        with transaction.atomic():
            partida = get_object_or_404(PartidaContable.objects.select_for_update(), pk=pk)
            if partida.tipo == TipoPartida.AUTOMATICA:
                raise ValidationError({"detail": "Las partidas automáticas se revierten anulando el documento operativo de origen."})
            if partida.estado == EstadoPartida.ANULADA:
                raise ValidationError({"detail": "Esta partida ya está anulada."})
            try:
                verificar_periodo_abierto(partida.fecha, request.user, "contabilidad", partida.numero, "anular_partida")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc
            partida.estado = EstadoPartida.ANULADA
            partida.save(update_fields=["estado"])
            registrar_trazabilidad(
                usuario=request.user,
                modulo="contabilidad",
                accion="partida_manual_anulada",
                referencia=partida.numero,
                detalle=f"Partida {partida.numero} anulada.",
            )
        partida = PartidaContable.objects.select_related("creado_por").prefetch_related("lineas__cuenta").get(pk=pk)
        return Response(_serializar_partida(partida))


def _saldo_cuenta(cuenta: CuentaContable, debe: Decimal, haber: Decimal) -> Decimal:
    if cuenta.naturaleza == NaturalezaCuenta.DEUDORA:
        return debe - haber
    return haber - debe


class LibroMayorView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        _require_finanzas(request.user)
        desde = _parse_date(request.query_params.get("desde") or "")
        hasta = _parse_date(request.query_params.get("hasta") or "")
        cuenta_id = request.query_params.get("cuenta_id")

        cuentas = list(CuentaContable.objects.filter(es_movimiento=True, activo=True).order_by("codigo"))
        if not cuentas:
            seed_catalogo_y_reglas()
            cuentas = list(CuentaContable.objects.filter(es_movimiento=True, activo=True).order_by("codigo"))

        cuenta = None
        if cuenta_id and str(cuenta_id).isdigit():
            cuenta = next((c for c in cuentas if c.id == int(cuenta_id)), None)
        if cuenta is None and cuentas:
            cuenta = cuentas[0]
        if cuenta is None:
            return Response({"cuentas": [], "cuenta": None, "saldo_inicial": "0.00", "saldo_final": "0.00", "movimientos": []})

        base_qs = PartidaLinea.objects.filter(
            cuenta=cuenta,
            partida__estado=EstadoPartida.CONTABILIZADA,
        ).select_related("partida")

        saldo_inicial = ZERO
        if desde:
            prev_agg = base_qs.filter(partida__fecha__lt=desde).aggregate(
                d=Sum("debe"),
                h=Sum("haber"),
            )
            saldo_inicial = _saldo_cuenta(cuenta, _d2(prev_agg["d"]), _d2(prev_agg["h"]))

        mov_qs = base_qs.order_by("partida__fecha", "partida_id", "id")
        if desde:
            mov_qs = mov_qs.filter(partida__fecha__gte=desde)
        if hasta:
            mov_qs = mov_qs.filter(partida__fecha__lte=hasta)

        saldo_actual = saldo_inicial
        tot_debe = ZERO
        tot_haber = ZERO
        movimientos = []
        for l in mov_qs:
            debe = _d2(l.debe)
            haber = _d2(l.haber)
            tot_debe += debe
            tot_haber += haber
            if cuenta.naturaleza == NaturalezaCuenta.DEUDORA:
                saldo_actual += debe - haber
            else:
                saldo_actual += haber - debe
            movimientos.append(
                {
                    "id": l.id,
                    "fecha": l.partida.fecha.isoformat(),
                    "partida_numero": l.partida.numero,
                    "concepto": l.partida.concepto,
                    "referencia": l.partida.referencia,
                    "descripcion": l.descripcion,
                    "debe": _fmt(debe),
                    "haber": _fmt(haber),
                    "saldo": _fmt(saldo_actual),
                }
            )

        return Response(
            {
                "cuentas": [_serializar_cuenta(c) for c in cuentas],
                "cuenta": _serializar_cuenta(cuenta),
                "saldo_inicial": _fmt(saldo_inicial),
                "total_debe": _fmt(tot_debe),
                "total_haber": _fmt(tot_haber),
                "saldo_final": _fmt(saldo_actual),
                "movimientos": movimientos,
            }
        )


class BalanzaComprobacionView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        _require_finanzas(request.user)
        desde = _parse_date(request.query_params.get("desde") or "")
        hasta = _parse_date(request.query_params.get("hasta") or "")

        cuentas = list(CuentaContable.objects.filter(es_movimiento=True).order_by("codigo"))
        lineas_base = PartidaLinea.objects.filter(partida__estado=EstadoPartida.CONTABILIZADA)

        ini_map = {}
        if desde:
            for row in lineas_base.filter(partida__fecha__lt=desde).values("cuenta_id").annotate(d=Sum("debe"), h=Sum("haber")):
                ini_map[row["cuenta_id"]] = (_d2(row["d"]), _d2(row["h"]))

        per_qs = lineas_base
        if desde:
            per_qs = per_qs.filter(partida__fecha__gte=desde)
        if hasta:
            per_qs = per_qs.filter(partida__fecha__lte=hasta)
        per_map = {}
        for row in per_qs.values("cuenta_id").annotate(d=Sum("debe"), h=Sum("haber")):
            per_map[row["cuenta_id"]] = (_d2(row["d"]), _d2(row["h"]))

        filas = []
        tot_ini_d = tot_ini_a = tot_mov_d = tot_mov_a = tot_fin_d = tot_fin_a = ZERO

        for c in cuentas:
            ini_d_raw, ini_a_raw = ini_map.get(c.id, (ZERO, ZERO))
            mov_d, mov_a = per_map.get(c.id, (ZERO, ZERO))
            if ini_d_raw == ZERO and ini_a_raw == ZERO and mov_d == ZERO and mov_a == ZERO:
                continue

            neto_ini = ini_d_raw - ini_a_raw
            ini_deudor = neto_ini if neto_ini > ZERO else ZERO
            ini_acreedor = -neto_ini if neto_ini < ZERO else ZERO

            neto_fin = neto_ini + mov_d - mov_a
            fin_deudor = neto_fin if neto_fin > ZERO else ZERO
            fin_acreedor = -neto_fin if neto_fin < ZERO else ZERO

            tot_ini_d += ini_deudor
            tot_ini_a += ini_acreedor
            tot_mov_d += mov_d
            tot_mov_a += mov_a
            tot_fin_d += fin_deudor
            tot_fin_a += fin_acreedor

            filas.append(
                {
                    "cuenta_id": c.id,
                    "codigo": c.codigo,
                    "nombre": c.nombre,
                    "tipo": c.tipo,
                    "saldo_inicial_deudor": _fmt(ini_deudor),
                    "saldo_inicial_acreedor": _fmt(ini_acreedor),
                    "mov_debe": _fmt(mov_d),
                    "mov_haber": _fmt(mov_a),
                    "saldo_final_deudor": _fmt(fin_deudor),
                    "saldo_final_acreedor": _fmt(fin_acreedor),
                }
            )

        return Response(
            {
                "filas": filas,
                "totales": {
                    "saldo_inicial_deudor": _fmt(tot_ini_d),
                    "saldo_inicial_acreedor": _fmt(tot_ini_a),
                    "mov_debe": _fmt(tot_mov_d),
                    "mov_haber": _fmt(tot_mov_a),
                    "saldo_final_deudor": _fmt(tot_fin_d),
                    "saldo_final_acreedor": _fmt(tot_fin_a),
                    "cuadra_movimientos": tot_mov_d == tot_mov_a,
                    "cuadra_saldos": tot_fin_d == tot_fin_a,
                },
            }
        )


def _saldos_por_cuenta(desde=None, hasta=None):
    qs = PartidaLinea.objects.filter(partida__estado=EstadoPartida.CONTABILIZADA)
    if desde:
        qs = qs.filter(partida__fecha__gte=desde)
    if hasta:
        qs = qs.filter(partida__fecha__lte=hasta)
    agg = qs.values("cuenta_id").annotate(d=Sum("debe"), h=Sum("haber"))
    return {row["cuenta_id"]: (_d2(row["d"]), _d2(row["h"])) for row in agg}


class EstadoResultadosView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        _require_finanzas(request.user)
        desde = _parse_date(request.query_params.get("desde") or "")
        hasta = _parse_date(request.query_params.get("hasta") or "")
        saldos = _saldos_por_cuenta(desde=desde, hasta=hasta)

        cuentas = CuentaContable.objects.filter(
            es_movimiento=True,
            tipo__in=[TipoCuenta.INGRESOS, TipoCuenta.COSTOS, TipoCuenta.GASTOS],
        ).order_by("codigo")

        ingresos = []
        costos = []
        gastos = []
        tot_ingresos = ZERO
        tot_costos = ZERO
        tot_gastos = ZERO

        for c in cuentas:
            d, h = saldos.get(c.id, (ZERO, ZERO))
            if d == ZERO and h == ZERO:
                continue
            if c.tipo == TipoCuenta.INGRESOS:
                # Contra-ingresos (ej. Devoluciones sobre ventas, naturaleza deudora) restan de Ingresos
                monto = (h - d) if c.naturaleza == NaturalezaCuenta.ACREEDORA else -(d - h)
                tot_ingresos += monto
                ingresos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _fmt(monto)})
            elif c.tipo == TipoCuenta.COSTOS:
                monto = d - h
                tot_costos += monto
                costos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _fmt(monto)})
            else:
                monto = d - h
                tot_gastos += monto
                gastos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _fmt(monto)})

        utilidad_bruta = tot_ingresos - tot_costos
        utilidad_neta = utilidad_bruta - tot_gastos

        return Response(
            {
                "ingresos": ingresos,
                "costos": costos,
                "gastos": gastos,
                "total_ingresos": _fmt(tot_ingresos),
                "total_costos": _fmt(tot_costos),
                "utilidad_bruta": _fmt(utilidad_bruta),
                "total_gastos": _fmt(tot_gastos),
                "utilidad_neta": _fmt(utilidad_neta),
            }
        )


class BalanceGeneralView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        _require_finanzas(request.user)
        fecha_corte = _parse_date(request.query_params.get("fecha_corte") or request.query_params.get("hasta") or "", default=timezone.localdate())
        saldos = _saldos_por_cuenta(hasta=fecha_corte)

        cuentas = CuentaContable.objects.filter(es_movimiento=True).order_by("codigo")
        activos = []
        pasivos = []
        patrimonio = []
        tot_activos = ZERO
        tot_pasivos = ZERO
        tot_patrimonio = ZERO
        resultado_periodo = ZERO

        for c in cuentas:
            d, h = saldos.get(c.id, (ZERO, ZERO))
            if d == ZERO and h == ZERO:
                continue
            if c.tipo == TipoCuenta.ACTIVO:
                monto = d - h
                tot_activos += monto
                activos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _fmt(monto)})
            elif c.tipo == TipoCuenta.PASIVO:
                monto = h - d
                tot_pasivos += monto
                pasivos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _fmt(monto)})
            elif c.tipo == TipoCuenta.PATRIMONIO:
                monto = h - d
                tot_patrimonio += monto
                patrimonio.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _fmt(monto)})
            elif c.tipo == TipoCuenta.INGRESOS:
                resultado_periodo += (h - d)
            elif c.tipo in (TipoCuenta.COSTOS, TipoCuenta.GASTOS):
                resultado_periodo -= (d - h)

        if resultado_periodo != ZERO:
            patrimonio.append(
                {
                    "codigo": "3999.99",
                    "nombre": "Resultado del Período (Utilidad / Pérdida)",
                    "monto": _fmt(resultado_periodo),
                }
            )
            tot_patrimonio += resultado_periodo

        pasivo_mas_patrimonio = tot_pasivos + tot_patrimonio

        return Response(
            {
                "fecha_corte": fecha_corte.isoformat(),
                "activos": activos,
                "pasivos": pasivos,
                "patrimonio": patrimonio,
                "total_activos": _fmt(tot_activos),
                "total_pasivos": _fmt(tot_pasivos),
                "total_patrimonio": _fmt(tot_patrimonio),
                "total_pasivo_patrimonio": _fmt(pasivo_mas_patrimonio),
                "cuadra": tot_activos == pasivo_mas_patrimonio,
            }
        )


class LibroVentasSarView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        _require_finanzas(request.user)
        desde = _parse_date(request.query_params.get("desde") or "")
        hasta = _parse_date(request.query_params.get("hasta") or "")
        tipo_doc = (request.query_params.get("tipo_doc") or "fiscal").strip().lower()
        estado = (request.query_params.get("estado") or "").strip().lower()
        q = (request.query_params.get("q") or "").strip()

        qs = Factura.objects.select_related("cliente", "punto").order_by("fecha", "id")
        if tipo_doc == "interno":
            qs = qs.filter(lleva_cai=False, es_documento_fiscal=False)
        else:
            qs = qs.filter(Q(lleva_cai=True) | Q(es_documento_fiscal=True))

        if desde:
            qs = qs.filter(fecha__gte=desde)
        if hasta:
            qs = qs.filter(fecha__lte=hasta)
        if estado in ("vigente", "anulada"):
            qs = qs.filter(estado=estado)
        if q:
            qs = qs.filter(
                Q(codigo__icontains=q)
                | Q(serie__icontains=q)
                | Q(numero__icontains=q)
                | Q(cai__icontains=q)
                | Q(rtn__icontains=q)
                | Q(cliente__nombre__icontains=q)
            )

        rows = []
        tot_exenta = tot_g15 = tot_isv15 = tot_g18 = tot_isv18 = tot_desc = tot_general = ZERO
        for f in qs[:1000]:
            correlativo = f"{f.serie}-{f.numero}" if f.serie and f.numero else f.codigo
            exenta = _d2(f.exenta)
            g15 = _d2(f.gravada_15)
            isv15 = _d2(f.isv_15)
            g18 = _d2(f.gravada_18)
            isv18 = _d2(f.isv_18)
            desc = _d2(f.descuento)
            total = _d2(f.total_documento)
            if f.estado == "vigente":
                tot_exenta += exenta
                tot_g15 += g15
                tot_isv15 += isv15
                tot_g18 += g18
                tot_isv18 += isv18
                tot_desc += desc
                tot_general += total
            rows.append(
                {
                    "id": f.id,
                    "codigo": f.codigo,
                    "fecha": f.fecha.isoformat(),
                    "correlativo_cai": correlativo,
                    "cai": f.cai or "",
                    "fecha_limite": f.fecha_limite.isoformat() if f.fecha_limite else "",
                    "cliente": f.cliente.nombre,
                    "rtn": f.rtn or f.cliente.rtn or "",
                    "punto": f.punto.name,
                    "condicion": f.get_condicion_display(),
                    "estado": f.estado,
                    "exenta": _fmt(exenta),
                    "gravada_15": _fmt(g15),
                    "isv_15": _fmt(isv15),
                    "gravada_18": _fmt(g18),
                    "isv_18": _fmt(isv18),
                    "descuento": _fmt(desc),
                    "total": _fmt(total),
                }
            )

        return Response(
            {
                "tipo_doc": tipo_doc,
                "count": qs.count(),
                "documentos": rows,
                "totales": {
                    "exenta": _fmt(tot_exenta),
                    "gravada_15": _fmt(tot_g15),
                    "isv_15": _fmt(tot_isv15),
                    "gravada_18": _fmt(tot_g18),
                    "isv_18": _fmt(tot_isv18),
                    "descuento": _fmt(tot_desc),
                    "total": _fmt(tot_general),
                },
            }
        )


class LibroComprasSarView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        _require_finanzas(request.user)
        desde = _parse_date(request.query_params.get("desde") or "")
        hasta = _parse_date(request.query_params.get("hasta") or "")
        condicion = (request.query_params.get("condicion") or "").strip().lower()
        q = (request.query_params.get("q") or "").strip()

        qs = (
            Compra.objects.filter(estado=EstadoCompra.CONFIRMADA)
            .select_related("proveedor", "ubicacion_destino")
            .prefetch_related("lineas", "pagos")
            .order_by("fecha", "id")
        )
        if desde:
            qs = qs.filter(fecha__gte=desde)
        if hasta:
            qs = qs.filter(fecha__lte=hasta)
        if condicion in ("contado", "credito"):
            qs = qs.filter(condicion_pago=condicion)
        if q:
            qs = qs.filter(
                Q(codigo__icontains=q)
                | Q(numero_factura__icontains=q)
                | Q(proveedor__nombre__icontains=q)
                | Q(proveedor__rtn__icontains=q)
            )

        rows = []
        tot_exenta = tot_g15 = tot_g18 = tot_isv = tot_retencion = tot_neto = tot_general = ZERO
        for c in qs[:1000]:
            exenta = ZERO
            g15 = ZERO
            g18 = ZERO
            for l in c.lineas.all():
                tasa = Decimal(l.tasa_impuesto or 0)
                base = _d2(l.base_imponible)
                if tasa == Decimal("15.00"):
                    g15 += base
                elif tasa == Decimal("18.00"):
                    g18 += base
                else:
                    exenta += base
            isv = _d2(c.impuesto)
            total = _d2(c.total)
            ret_pagos = sum((_d2(p.monto_retencion) for p in c.pagos.all()), ZERO)
            retencion = _d2(c.monto_retencion) + ret_pagos
            neto_pagar = max(total - retencion, ZERO)
            tipo_ret = c.tipo_retencion
            pct_ret = _d2(c.porcentaje_retencion)
            comp_ret = c.numero_comprobante_retencion or ""
            if (not comp_ret or tipo_ret == "ninguna") and ret_pagos > ZERO:
                pago_con_ret = next((p for p in c.pagos.all() if _d2(p.monto_retencion) > ZERO), None)
                if pago_con_ret:
                    if tipo_ret == "ninguna":
                        tipo_ret = pago_con_ret.tipo_retencion
                        pct_ret = _d2(pago_con_ret.porcentaje_retencion)
                    if not comp_ret:
                        comp_ret = pago_con_ret.numero_comprobante_retencion or ""
            tot_exenta += exenta
            tot_g15 += g15
            tot_g18 += g18
            tot_isv += isv
            tot_retencion += retencion
            tot_neto += neto_pagar
            tot_general += total
            rows.append(
                {
                    "id": c.id,
                    "codigo": c.codigo,
                    "fecha": c.fecha.isoformat(),
                    "numero_factura": c.numero_factura,
                    "proveedor": c.proveedor.nombre,
                    "rtn": c.proveedor.rtn or "",
                    "ubicacion": c.ubicacion_destino.nombre,
                    "condicion": c.get_condicion_pago_display(),
                    "exenta": _fmt(exenta),
                    "gravada_15": _fmt(g15),
                    "gravada_18": _fmt(g18),
                    "isv_credito": _fmt(isv),
                    "tipo_retencion": tipo_ret,
                    "porcentaje_retencion": _fmt(pct_ret),
                    "monto_retencion": _fmt(retencion),
                    "numero_comprobante_retencion": comp_ret,
                    "neto_pagar": _fmt(neto_pagar),
                    "total": _fmt(total),
                }
            )

        return Response(
            {
                "count": qs.count(),
                "compras": rows,
                "totales": {
                    "exenta": _fmt(tot_exenta),
                    "gravada_15": _fmt(tot_g15),
                    "gravada_18": _fmt(tot_g18),
                    "isv_credito": _fmt(tot_isv),
                    "monto_retencion": _fmt(tot_retencion),
                    "neto_pagar": _fmt(tot_neto),
                    "total": _fmt(tot_general),
                },
            }
        )
