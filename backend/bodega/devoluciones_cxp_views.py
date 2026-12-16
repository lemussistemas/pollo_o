from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from accounts.permissions import validar_no_auto_aprobacion
from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
from libros.motor_contable import contabilizar_devolucion_compra, contabilizar_pago_cxp

from .kardex import _d2 as _k_d2, registrar_kardex_salida
from .models import (
    Compra,
    DevolucionCompra,
    DevolucionCompraLinea,
    EstadoCompra,
    EstadoDevolucionCompra,
    EstadoProgramacionPago,
    Existencia,
    Movimiento,
    PagoProveedor,
    ProgramacionPagoCxP,
    ProgramacionPagoCxPLinea,
    TipoKardex,
    TipoMovimiento,
    clave_de,
)
from .services import verificar_stock_minimo


def _d2(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Valor monetario inválido: {val}"}) from exc


def _d3(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Cantidad inválida: {val}"}) from exc


def _fecha(val):
    if not val:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": "Fecha inválida (YYYY-MM-DD)."}) from exc


def _serializar_devolucion_compra(d: DevolucionCompra):
    return {
        "id": d.id,
        "codigo": d.codigo,
        "compra_id": d.compra_id,
        "compra_codigo": d.compra.codigo,
        "numero_factura": d.compra.numero_factura,
        "proveedor_id": d.proveedor_id,
        "proveedor_nombre": d.proveedor.nombre,
        "ubicacion_id": d.ubicacion_id,
        "ubicacion_nombre": d.ubicacion.nombre,
        "fecha": d.fecha.isoformat(),
        "numero_nota_proveedor": d.numero_nota_proveedor,
        "motivo": d.motivo,
        "estado": d.estado,
        "estado_label": d.get_estado_display(),
        "subtotal": f"{d.subtotal:.2f}",
        "impuesto": f"{d.impuesto:.2f}",
        "total": f"{d.total:.2f}",
        "creado_por_nombre": (
            (d.creado_por.get_full_name().strip() or d.creado_por.username)
            if d.creado_por_id
            else ""
        ),
        "creado_en": d.creado_en.isoformat(),
        "lineas": [
            {
                "id": l.id,
                "compra_linea_id": l.compra_linea_id,
                "producto_id": l.producto_id,
                "producto_codigo": l.producto.codigo or "",
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "lote": l.lote,
                "cantidad": f"{l.cantidad:.3f}",
                "costo_unitario": f"{l.costo_unitario:.4f}",
                "tasa_impuesto": f"{l.tasa_impuesto:.2f}",
                "base_imponible": f"{l.base_imponible:.2f}",
                "impuesto_monto": f"{l.impuesto_monto:.2f}",
                "total_linea": f"{l.total_linea:.2f}",
            }
            for l in d.lineas.all()
        ],
    }


def _serializar_programacion_cxp(p: ProgramacionPagoCxP):
    return {
        "id": p.id,
        "codigo": p.codigo,
        "fecha_programada": p.fecha_programada.isoformat(),
        "forma_pago": p.forma_pago,
        "forma_pago_label": p.get_forma_pago_display(),
        "banco": p.banco,
        "estado": p.estado,
        "estado_label": p.get_estado_display(),
        "monto_total": f"{p.monto_total:.2f}",
        "nota": p.nota,
        "comentario_gerencia": p.comentario_gerencia,
        "referencia_ejecucion": p.referencia_ejecucion,
        "creado_por_id": p.creado_por_id,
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
        "ejecutado_por_nombre": (
            (p.ejecutado_por.get_full_name().strip() or p.ejecutado_por.username)
            if p.ejecutado_por_id
            else ""
        ),
        "aprobado_en": p.aprobado_en.isoformat() if p.aprobado_en else None,
        "ejecutado_en": p.ejecutado_en.isoformat() if p.ejecutado_en else None,
        "creado_en": p.creado_en.isoformat(),
        "lineas": [
            {
                "id": l.id,
                "compra_id": l.compra_id,
                "compra_codigo": l.compra.codigo,
                "numero_factura": l.compra.numero_factura,
                "proveedor_nombre": l.compra.proveedor.nombre,
                "saldo_actual": f"{l.compra.saldo_pendiente():.2f}",
                "monto_programado": f"{l.monto_programado:.2f}",
                "pago_generado_id": l.pago_generado_id,
            }
            for l in p.lineas.all()
        ],
    }


class DevolucionCompraListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_access("compras.ver"):
            raise PermissionDenied("No tienes permiso para consultar devoluciones a proveedores.")
        qs = (
            DevolucionCompra.objects.select_related("compra", "proveedor", "ubicacion", "creado_por")
            .prefetch_related("lineas__producto")
            .order_by("-fecha", "-id")
        )
        compra_id = request.query_params.get("compra_id")
        if compra_id:
            qs = qs.filter(compra_id=compra_id)
        return Response({"devoluciones": [_serializar_devolucion_compra(d) for d in qs[:50]]})


class DevolucionCompraCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, compra_id):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para registrar devoluciones a proveedores.")

        numero_nota = (request.data.get("numero_nota_proveedor") or "").strip()[:60]
        if not numero_nota:
            raise ValidationError({"numero_nota_proveedor": "El número de Nota de Crédito/Débito del proveedor es obligatorio."})
        motivo = (request.data.get("motivo") or "").strip()
        if len(motivo) < 4:
            raise ValidationError({"motivo": "Indica el motivo de la devolución al proveedor."})
        fecha_dev = _fecha(request.data.get("fecha"))
        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or not raw_lineas:
            raise ValidationError({"lineas": "Selecciona al menos un producto para devolver."})

        with transaction.atomic():
            compra = get_object_or_404(
                Compra.objects.select_for_update()
                .select_related("proveedor", "ubicacion_destino")
                .prefetch_related("lineas__producto", "devoluciones__lineas", "pagos"),
                pk=compra_id,
            )
            if compra.estado != EstadoCompra.CONFIRMADA:
                raise ValidationError({"detail": "Solo se pueden registrar devoluciones sobre compras confirmadas en bodega."})

            try:
                verificar_periodo_abierto(fecha_dev, request.user, "bodega", compra.codigo, "devolucion_compra")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc

            lineas_compra = {l.id: l for l in compra.lineas.all()}
            devuelto_por_linea = {}
            for row in (
                DevolucionCompraLinea.objects.filter(
                    devolucion__compra=compra,
                    devolucion__estado=EstadoDevolucionCompra.CONFIRMADA,
                )
                .values("compra_linea_id")
                .annotate(total=Sum("cantidad"))
            ):
                devuelto_por_linea[row["compra_linea_id"]] = row["total"] or Decimal("0.000")

            ub = compra.ubicacion_destino
            subtotal_dev = Decimal("0.00")
            impuesto_dev = Decimal("0.00")
            total_dev = Decimal("0.00")
            preparadas = []
            vistos = set()

            for item in raw_lineas:
                if not isinstance(item, dict):
                    raise ValidationError({"lineas": "Formato de línea inválido."})
                cl_id = int(item.get("compra_linea_id") or 0)
                if cl_id in vistos:
                    raise ValidationError({"lineas": "Hay líneas de compra repetidas en la devolución."})
                vistos.add(cl_id)
                cl = lineas_compra.get(cl_id)
                if cl is None:
                    raise ValidationError({"lineas": f"La línea {cl_id} no pertenece a esta compra."})

                qty = _d3(item.get("cantidad"))
                if qty <= 0:
                    continue

                recibida = cl.cantidad_recibida if cl.cantidad_recibida is not None else cl.cantidad
                ya_dev = devuelto_por_linea.get(cl.id, Decimal("0.000"))
                disponible_devolver = recibida - ya_dev
                if qty > disponible_devolver:
                    raise ValidationError(
                        {
                            "lineas": (
                                f"{cl.producto.nombre}: intentas devolver {qty}, pero el máximo disponible "
                                f"sobre lo recibido es {disponible_devolver}."
                            )
                        }
                    )

                lote_obj = (cl.lote_recibido or cl.lote or "").strip()
                vence_obj = cl.fecha_vencimiento_recibida or cl.fecha_vencimiento

                base = _k_d2(qty * cl.costo_unitario)
                tasa = Decimal(cl.tasa_impuesto or 0)
                isv = _k_d2(base * tasa / Decimal("100.00"))
                tot_l = _k_d2(base + isv)

                subtotal_dev += base
                impuesto_dev += isv
                total_dev += tot_l
                preparadas.append((cl, qty, lote_obj, vence_obj, base, tasa, isv, tot_l))

            if not preparadas:
                raise ValidationError({"lineas": "Debes ingresar una cantidad mayor que cero en al menos una línea."})

            devolucion = DevolucionCompra.objects.create(
                compra=compra,
                proveedor=compra.proveedor,
                ubicacion=ub,
                fecha=fecha_dev,
                numero_nota_proveedor=numero_nota,
                motivo=motivo,
                estado=EstadoDevolucionCompra.CONFIRMADA,
                subtotal=_d2(subtotal_dev),
                impuesto=_d2(impuesto_dev),
                total=_d2(total_dev),
                creado_por=request.user,
            )

            lineas_obj = []
            for cl, qty, lote_obj, vence_obj, base, tasa, isv, tot_l in preparadas:
                prev_global_qty = (
                    Existencia.objects.filter(producto=cl.producto).aggregate(t=Sum("cantidad"))["t"]
                    or Decimal("0.000")
                )
                prev_loc_qty = (
                    Existencia.objects.filter(producto=cl.producto, ubicacion=ub).aggregate(t=Sum("cantidad"))["t"]
                    or Decimal("0.000")
                )

                clave = clave_de(lote_obj, vence_obj, ub.id)
                ex_exact = (
                    Existencia.objects.select_for_update()
                    .filter(producto=cl.producto, ubicacion=ub, clave=clave, cantidad__gt=0)
                    .first()
                )
                lotes_rebajar = []
                restante = qty
                if ex_exact is not None:
                    tomar = min(ex_exact.cantidad, restante)
                    lotes_rebajar.append((ex_exact, tomar))
                    restante -= tomar

                if restante > 0:
                    otros = (
                        Existencia.objects.select_for_update()
                        .filter(producto=cl.producto, ubicacion=ub, cantidad__gt=0)
                        .exclude(pk=ex_exact.pk if ex_exact else None)
                        .order_by("fecha_vencimiento", "id")
                    )
                    for ex_alt in otros:
                        if restante <= 0:
                            break
                        tomar = min(ex_alt.cantidad, restante)
                        lotes_rebajar.append((ex_alt, tomar))
                        restante -= tomar

                if restante > 0:
                    raise ValidationError(
                        {
                            "detail": (
                                f"Stock insuficiente en {ub.nombre} para devolver {qty} de {cl.producto.nombre} "
                                f"(faltan {restante})."
                            )
                        }
                    )

                for ex_row, tomar in lotes_rebajar:
                    ex_row.cantidad -= tomar
                    ex_row.save(update_fields=["cantidad"])

                nota_mov = f"Devolución {devolucion.codigo} a {compra.proveedor.nombre} · NC {numero_nota}"[:200]
                Movimiento.objects.create(
                    ubicacion=ub,
                    tipo=TipoMovimiento.AJUSTE,
                    producto=cl.producto,
                    lote=lote_obj,
                    fecha_vencimiento=vence_obj,
                    cantidad=qty,
                    costo_unitario=cl.costo_unitario,
                    costo_total=base,
                    nota=nota_mov,
                    creado_por=request.user,
                )
                registrar_kardex_salida(
                    producto=cl.producto,
                    ubicacion=ub,
                    cantidad=qty,
                    tipo_movimiento=TipoKardex.DEVOLUCION_PROVEEDOR,
                    documento=f"{devolucion.codigo} · NC {numero_nota}",
                    lote=lote_obj,
                    nota=nota_mov,
                    usuario=request.user,
                    costo_unitario_override=cl.costo_unitario,
                    fallback_global_qty=prev_global_qty,
                    fallback_loc_qty=prev_loc_qty,
                )
                verificar_stock_minimo(
                    cl.producto,
                    ub,
                    origen="DEVOLUCION_COMPRA",
                    referencia=devolucion.codigo,
                    usuario=request.user,
                )
                lineas_obj.append(
                    DevolucionCompraLinea(
                        devolucion=devolucion,
                        compra_linea=cl,
                        producto=cl.producto,
                        lote=lote_obj,
                        fecha_vencimiento=vence_obj,
                        cantidad=qty,
                        costo_unitario=cl.costo_unitario,
                        tasa_impuesto=tasa,
                        base_imponible=base,
                        impuesto_monto=isv,
                        total_linea=tot_l,
                    )
                )

            DevolucionCompraLinea.objects.bulk_create(lineas_obj)
            contabilizar_devolucion_compra(devolucion, usuario=request.user)

            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="devolucion_compra_confirmada",
                referencia=devolucion.codigo,
                detalle=(
                    f"Devolución {devolucion.codigo} sobre compra {compra.codigo} ({compra.proveedor.nombre}) "
                    f"por L {devolucion.total:.2f} (NC {numero_nota}). Motivo: {motivo[:150]}"
                ),
                datos_nuevos={"compra_id": compra.id, "total": f"{devolucion.total:.2f}", "nota_proveedor": numero_nota},
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="COMPRAS",
                accion="DEVOLUCION_PROVEEDOR",
                detalle=f"Devolución {devolucion.codigo} a {compra.proveedor.nombre} (NC {numero_nota}).",
                referencia=devolucion.codigo,
                monto=devolucion.total,
                origen="WEB",
            )

        from .compras_views import _serializar_compra

        compra_ref = (
            Compra.objects.select_related("proveedor", "ubicacion_destino", "creado_por", "recibido_por")
            .prefetch_related("lineas__producto", "pagos", "devoluciones__lineas__producto")
            .get(pk=compra_id)
        )
        dev_ref = (
            DevolucionCompra.objects.select_related("compra", "proveedor", "ubicacion", "creado_por")
            .prefetch_related("lineas__producto")
            .get(pk=devolucion.pk)
        )
        return Response(
            {
                "devolucion": _serializar_devolucion_compra(dev_ref),
                "compra": _serializar_compra(compra_ref),
            },
            status=status.HTTP_201_CREATED,
        )


def _puede_aprobar_pagos_cxp(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    if user.is_superuser or role_code in ("admin", "gerencia"):
        return True
    return user.has_access("compras.gestionar", "full")


class ProgramacionPagoCxPListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_access("compras.ver"):
            raise PermissionDenied("No tienes permiso para consultar programaciones de pago CxP.")
        qs = (
            ProgramacionPagoCxP.objects.select_related("creado_por", "aprobado_por", "ejecutado_por")
            .prefetch_related("lineas__compra__proveedor", "lineas__compra__pagos", "lineas__compra__devoluciones")
            .order_by("-fecha_programada", "-id")
        )
        estado = request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)
        return Response(
            {
                "puede_aprobar": _puede_aprobar_pagos_cxp(request.user),
                "programaciones": [_serializar_programacion_cxp(p) for p in qs[:40]],
            }
        )

    def post(self, request):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para programar pagos CxP.")

        fecha_prog = _fecha(request.data.get("fecha_programada"))
        forma_pago = (request.data.get("forma_pago") or "transferencia").strip()
        if forma_pago not in {"efectivo", "transferencia", "voucher", "deposito", "cheque"}:
            raise ValidationError({"forma_pago": "Forma de pago inválida."})
        banco = (request.data.get("banco") or "").strip()[:40]
        nota = (request.data.get("nota") or "").strip()[:255]
        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or not raw_lineas:
            raise ValidationError({"lineas": "Selecciona al menos una compra pendiente para programar el pago."})

        with transaction.atomic():
            compras_vistas = set()
            preparadas = []
            monto_total = Decimal("0.00")

            for item in raw_lineas:
                if not isinstance(item, dict):
                    raise ValidationError({"lineas": "Formato de línea inválido."})
                compra_id = int(item.get("compra_id") or 0)
                if compra_id in compras_vistas:
                    raise ValidationError({"lineas": "No repitas la misma compra en la programación."})
                compras_vistas.add(compra_id)

                compra = get_object_or_404(
                    Compra.objects.select_for_update()
                    .select_related("proveedor")
                    .prefetch_related("pagos", "devoluciones"),
                    pk=compra_id,
                )
                if compra.estado == EstadoCompra.ANULADA:
                    raise ValidationError({"lineas": f"La compra {compra.codigo} está anulada."})
                saldo = compra.saldo_pendiente()
                if saldo <= 0:
                    raise ValidationError({"lineas": f"La compra {compra.codigo} no tiene saldo pendiente."})

                monto = _d2(item.get("monto_programado")) if item.get("monto_programado") not in (None, "") else saldo
                if monto <= 0:
                    raise ValidationError({"lineas": f"El monto programado para {compra.codigo} debe ser mayor que cero."})
                if monto > saldo:
                    raise ValidationError(
                        {"lineas": f"El monto programado para {compra.codigo} (L {monto:.2f}) supera su saldo (L {saldo:.2f})."}
                    )
                preparadas.append((compra, monto))
                monto_total += monto

            prog = ProgramacionPagoCxP.objects.create(
                fecha_programada=fecha_prog,
                forma_pago=forma_pago,
                banco=banco,
                estado=EstadoProgramacionPago.PENDIENTE_APROBACION,
                monto_total=_d2(monto_total),
                nota=nota,
                creado_por=request.user,
            )
            ProgramacionPagoCxPLinea.objects.bulk_create(
                [
                    ProgramacionPagoCxPLinea(
                        programacion=prog,
                        compra=compra,
                        monto_programado=monto,
                    )
                    for compra, monto in preparadas
                ]
            )
            registrar_trazabilidad(
                usuario=request.user,
                modulo="cxp",
                accion="programacion_cxp_creada",
                referencia=prog.codigo,
                detalle=f"Programación {prog.codigo} creada con {len(preparadas)} compra(s) por L {prog.monto_total:.2f}.",
            )

        prog_ref = (
            ProgramacionPagoCxP.objects.select_related("creado_por", "aprobado_por", "ejecutado_por")
            .prefetch_related("lineas__compra__proveedor", "lineas__compra__pagos", "lineas__compra__devoluciones")
            .get(pk=prog.pk)
        )
        return Response({"programacion": _serializar_programacion_cxp(prog_ref)}, status=status.HTTP_201_CREATED)


class ProgramacionPagoCxPDecidirView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_aprobar_pagos_cxp(request.user):
            raise PermissionDenied("Solo Gerencia o Administración puede aprobar o rechazar programaciones de pago.")

        decision = (request.data.get("decision") or "").strip().lower()
        if decision not in ("aprobar", "rechazar"):
            raise ValidationError({"decision": "La decisión debe ser 'aprobar' o 'rechazar'."})
        comentario = (request.data.get("comentario") or "").strip()[:500]

        with transaction.atomic():
            prog = get_object_or_404(ProgramacionPagoCxP.objects.select_for_update(), pk=pk)
            if prog.estado != EstadoProgramacionPago.PENDIENTE_APROBACION:
                raise ValidationError({"detail": f"Esta programación ya fue resuelta ({prog.get_estado_display()})."})

            validar_no_auto_aprobacion(
                prog.creado_por_id,
                request.user,
                entidad="programación de pagos CxP",
                emergencia_flag=request.data.get("modo_emergencia"),
                motivo_emergencia=comentario,
            )

            prog.aprobado_por = request.user
            prog.aprobado_en = timezone.now()
            prog.comentario_gerencia = comentario
            prog.estado = (
                EstadoProgramacionPago.APROBADO if decision == "aprobar" else EstadoProgramacionPago.RECHAZADO
            )
            prog.save(update_fields=["estado", "aprobado_por", "aprobado_en", "comentario_gerencia"])

            registrar_trazabilidad(
                usuario=request.user,
                modulo="cxp",
                accion=f"programacion_cxp_{prog.estado}",
                referencia=prog.codigo,
                detalle=f"Programación {prog.codigo} {prog.get_estado_display()} por Gerencia. {comentario}".strip(),
            )

        prog_ref = (
            ProgramacionPagoCxP.objects.select_related("creado_por", "aprobado_por", "ejecutado_por")
            .prefetch_related("lineas__compra__proveedor", "lineas__compra__pagos", "lineas__compra__devoluciones")
            .get(pk=pk)
        )
        return Response({"programacion": _serializar_programacion_cxp(prog_ref)})


class ProgramacionPagoCxPEjecutarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para ejecutar pagos CxP.")

        referencia = (request.data.get("referencia") or "").strip()[:80]
        fecha_pago = _fecha(request.data.get("fecha"))

        with transaction.atomic():
            prog = get_object_or_404(
                ProgramacionPagoCxP.objects.select_for_update()
                .prefetch_related("lineas__compra__proveedor", "lineas__compra__pagos", "lineas__compra__devoluciones"),
                pk=pk,
            )
            if prog.estado != EstadoProgramacionPago.APROBADO:
                raise ValidationError(
                    {"detail": f"La programación debe estar aprobada por Gerencia antes de ejecutar (estado actual: {prog.get_estado_display()})."}
                )

            try:
                verificar_periodo_abierto(fecha_pago, request.user, "cxp", prog.codigo, "ejecutar_programacion_cxp")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc

            for linea in prog.lineas.all():
                compra = Compra.objects.select_for_update().get(pk=linea.compra_id)
                saldo = compra.saldo_pendiente()
                if linea.monto_programado > saldo:
                    raise ValidationError(
                        {
                            "detail": (
                                f"La compra {compra.codigo} ahora tiene saldo L {saldo:.2f}, menor al programado "
                                f"(L {linea.monto_programado:.2f})."
                            )
                        }
                    )
                pago = PagoProveedor.objects.create(
                    compra=compra,
                    fecha=fecha_pago,
                    forma_pago=prog.forma_pago,
                    banco=prog.banco,
                    monto=linea.monto_programado,
                    referencia=referencia or prog.codigo,
                    nota=f"Ejecución programación {prog.codigo}"[:200],
                    creado_por=request.user,
                )
                linea.pago_generado = pago
                linea.save(update_fields=["pago_generado"])
                contabilizar_pago_cxp(pago, usuario=request.user)

            prog.estado = EstadoProgramacionPago.EJECUTADO
            prog.ejecutado_por = request.user
            prog.ejecutado_en = timezone.now()
            prog.referencia_ejecucion = referencia or prog.codigo
            prog.save(update_fields=["estado", "ejecutado_por", "ejecutado_en", "referencia_ejecucion"])

            registrar_trazabilidad(
                usuario=request.user,
                modulo="cxp",
                accion="programacion_cxp_ejecutada",
                referencia=prog.codigo,
                detalle=f"Desembolso ejecutado para programación {prog.codigo} por L {prog.monto_total:.2f}.",
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="CXP",
                accion="PROGRAMACION_PAGO_EJECUTADA",
                detalle=f"Ejecución de programación de pagos {prog.codigo}.",
                referencia=prog.codigo,
                monto=prog.monto_total,
                origen="WEB",
            )

        prog_ref = (
            ProgramacionPagoCxP.objects.select_related("creado_por", "aprobado_por", "ejecutado_por")
            .prefetch_related("lineas__compra__proveedor", "lineas__compra__pagos", "lineas__compra__devoluciones")
            .get(pk=pk)
        )
        return Response({"programacion": _serializar_programacion_cxp(prog_ref)})
