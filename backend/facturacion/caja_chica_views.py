from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.contrib.auth import get_user_model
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
from libros.accounting import registrar_trazabilidad
from libros.models import CuentaContable, TipoCuenta
from libros.motor_contable import contabilizar_reposicion_caja_chica, seed_catalogo_y_reglas

from .models import (
    BancoHonduras,
    CategoriaGastoCajaChica,
    EgresoCajaChica,
    EstadoReposicionCajaChica,
    FondoCajaChica,
    ReposicionCajaChica,
)

User = get_user_model()
ZERO = Decimal("0.00")


def _d2(val) -> Decimal:
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Monto inválido: {val}"}) from exc


def _parse_fecha(raw) -> date:
    if not raw:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": "Formato de fecha inválido (use YYYY-MM-DD)."}) from exc


def _es_gerencia_o_contabilidad(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia", "contador"))


def _puede_ver_caja_chica(user) -> bool:
    return bool(user.has_access("caja.ver") or _es_gerencia_o_contabilidad(user))


def _puede_operar_fondo(user, fondo: FondoCajaChica) -> bool:
    return bool(
        user.has_access("caja.operar", "operate")
        or _es_gerencia_o_contabilidad(user)
        or fondo.responsable_id == user.id
    )


def _user_label(user) -> str:
    if not user:
        return "—"
    return user.get_full_name().strip() or user.username


def _serializar_fondo(fondo: FondoCajaChica) -> dict:
    pendientes_qs = fondo.egresos.filter(repuesto=False)
    pendientes_total = pendientes_qs.aggregate(total=Sum("monto"))["total"] or ZERO
    pendientes_count = pendientes_qs.count()
    tiene_rep_pendiente = fondo.reposiciones.filter(estado=EstadoReposicionCajaChica.PENDIENTE).exists()
    return {
        "id": fondo.id,
        "nombre": fondo.nombre,
        "responsable_id": fondo.responsable_id,
        "responsable_nombre": _user_label(fondo.responsable),
        "monto_fijo": f"{fondo.monto_fijo:.2f}",
        "saldo_actual": f"{fondo.saldo_actual:.2f}",
        "cuenta_contable_id": fondo.cuenta_contable_id,
        "cuenta_contable_codigo": fondo.cuenta_contable.codigo if fondo.cuenta_contable_id else "",
        "cuenta_contable_nombre": fondo.cuenta_contable.nombre if fondo.cuenta_contable_id else "",
        "activo": fondo.activo,
        "egresos_pendientes_count": pendientes_count,
        "egresos_pendientes_total": f"{pendientes_total:.2f}",
        "tiene_reposicion_pendiente": tiene_rep_pendiente,
        "creado_en": fondo.creado_en.isoformat(),
    }


def _serializar_egreso(egreso: EgresoCajaChica) -> dict:
    return {
        "id": egreso.id,
        "fondo_id": egreso.fondo_id,
        "fondo_nombre": egreso.fondo.nombre,
        "fecha": egreso.fecha.isoformat(),
        "concepto": egreso.concepto,
        "monto": f"{egreso.monto:.2f}",
        "comprobante_ref": egreso.comprobante_ref,
        "categoria_gasto": egreso.categoria_gasto,
        "categoria_gasto_label": egreso.get_categoria_gasto_display(),
        "registrado_por_id": egreso.registrado_por_id,
        "registrado_por_nombre": _user_label(egreso.registrado_por),
        "repuesto": egreso.repuesto,
        "reposicion_id": egreso.reposicion_id,
        "reposicion_codigo": egreso.reposicion.codigo if egreso.reposicion_id else None,
        "creado_en": egreso.creado_en.isoformat(),
    }


def _serializar_reposicion(rep: ReposicionCajaChica) -> dict:
    return {
        "id": rep.id,
        "codigo": rep.codigo,
        "fondo_id": rep.fondo_id,
        "fondo_nombre": rep.fondo.nombre,
        "fecha": rep.fecha.isoformat(),
        "monto_repuesto": f"{rep.monto_repuesto:.2f}",
        "banco_origen": rep.banco_origen,
        "banco_origen_label": rep.get_banco_origen_display() if rep.banco_origen else "Caja General (1101.01)",
        "estado": rep.estado,
        "estado_label": rep.get_estado_display(),
        "solicitado_por_id": rep.solicitado_por_id,
        "solicitado_por_nombre": _user_label(rep.solicitado_por),
        "aprobado_por_id": rep.aprobado_por_id,
        "aprobado_por_nombre": _user_label(rep.aprobado_por) if rep.aprobado_por_id else None,
        "aprobado_en": rep.aprobado_en.isoformat() if rep.aprobado_en else None,
        "partida_contable_id": rep.partida_contable_id,
        "partida_numero": rep.partida_contable.numero if rep.partida_contable_id else None,
        "egresos_count": rep.egresos_cubiertos.count() if rep.estado == EstadoReposicionCajaChica.APROBADA else rep.fondo.egresos.filter(repuesto=False).count(),
        "observacion": rep.observacion,
        "creado_en": rep.creado_en.isoformat(),
    }


class CajaChicaResumenView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_caja_chica(request.user):
            raise PermissionDenied("No tienes permiso para consultar Caja Chica.")

        seed_catalogo_y_reglas()
        fondos = list(
            FondoCajaChica.objects.select_related("responsable", "cuenta_contable")
            .prefetch_related("egresos", "reposiciones")
            .all()
        )
        egresos_qs = EgresoCajaChica.objects.select_related("fondo", "registrado_por", "reposicion").all()
        fondo_id = request.query_params.get("fondo_id")
        if fondo_id:
            egresos_qs = egresos_qs.filter(fondo_id=fondo_id)
        repuesto_param = request.query_params.get("repuesto")
        if repuesto_param in ("true", "1"):
            egresos_qs = egresos_qs.filter(repuesto=True)
        elif repuesto_param in ("false", "0"):
            egresos_qs = egresos_qs.filter(repuesto=False)

        reposiciones = list(
            ReposicionCajaChica.objects.select_related(
                "fondo", "solicitado_por", "aprobado_por", "partida_contable"
            ).all()[:50]
        )

        usuarios = [
            {
                "id": u.id,
                "username": u.username,
                "nombre": _user_label(u),
            }
            for u in User.objects.filter(is_active=True).order_by("first_name", "username")
        ]
        cuentas = [
            {
                "id": c.id,
                "codigo": c.codigo,
                "nombre": c.nombre,
            }
            for c in CuentaContable.objects.filter(
                activo=True, es_movimiento=True, tipo=TipoCuenta.ACTIVO
            ).order_by("codigo")
        ]

        return Response(
            {
                "fondos": [_serializar_fondo(f) for f in fondos],
                "egresos": [_serializar_egreso(e) for e in egresos_qs[:100]],
                "reposiciones": [_serializar_reposicion(r) for r in reposiciones],
                "categorias": [
                    {"code": c, "label": label} for c, label in CategoriaGastoCajaChica.choices
                ],
                "bancos": [{"code": c, "label": label} for c, label in BancoHonduras.choices],
                "usuarios": usuarios,
                "cuentas_contables": cuentas,
            }
        )


class FondoCajaChicaCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia, Administración o Contabilidad pueden crear fondos de caja chica.")

        nombre = (request.data.get("nombre") or "").strip()
        if not nombre:
            raise ValidationError({"nombre": "El nombre del fondo es obligatorio."})

        monto_fijo = _d2(request.data.get("monto_fijo", 0))
        if monto_fijo <= ZERO:
            raise ValidationError({"monto_fijo": "El monto fijo debe ser mayor a L 0.00."})

        responsable_id = request.data.get("responsable_id") or request.user.id
        responsable = get_object_or_404(User, pk=responsable_id, is_active=True)

        cuenta_id = request.data.get("cuenta_contable_id")
        if cuenta_id:
            cuenta_contable = get_object_or_404(CuentaContable, pk=cuenta_id, activo=True, es_movimiento=True)
        else:
            seed_catalogo_y_reglas()
            cuenta_contable = (
                CuentaContable.objects.filter(codigo="1101.03", activo=True, es_movimiento=True).first()
                or CuentaContable.objects.filter(codigo="1101.01", activo=True, es_movimiento=True).first()
            )

        fondo = FondoCajaChica.objects.create(
            nombre=nombre,
            responsable=responsable,
            monto_fijo=monto_fijo,
            saldo_actual=monto_fijo,
            cuenta_contable=cuenta_contable,
            activo=True,
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="CAJA_CHICA",
            accion="CREAR_FONDO",
            detalle=f"Fondo '{fondo.nombre}' creado con monto fijo L {fondo.monto_fijo:.2f}.",
            referencia=f"FCC-{fondo.pk}",
            origen="WEB",
        )
        return Response(_serializar_fondo(fondo), status=status.HTTP_201_CREATED)

    def patch(self, request, pk):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia, Administración o Contabilidad pueden modificar fondos de caja chica.")

        fondo = get_object_or_404(FondoCajaChica, pk=pk)
        if "nombre" in request.data:
            nombre = (request.data.get("nombre") or "").strip()
            if not nombre:
                raise ValidationError({"nombre": "El nombre no puede estar vacío."})
            fondo.nombre = nombre
        if "responsable_id" in request.data and request.data.get("responsable_id"):
            fondo.responsable = get_object_or_404(User, pk=request.data.get("responsable_id"), is_active=True)
        if "cuenta_contable_id" in request.data and request.data.get("cuenta_contable_id"):
            fondo.cuenta_contable = get_object_or_404(
                CuentaContable, pk=request.data.get("cuenta_contable_id"), activo=True, es_movimiento=True
            )
        if "activo" in request.data:
            fondo.activo = bool(request.data.get("activo"))
        if "monto_fijo" in request.data and request.data.get("monto_fijo") not in (None, ""):
            nuevo_fijo = _d2(request.data.get("monto_fijo"))
            if nuevo_fijo <= ZERO:
                raise ValidationError({"monto_fijo": "El monto fijo debe ser mayor a L 0.00."})
            if fondo.egresos.filter(repuesto=False).exists():
                raise ValidationError(
                    {"monto_fijo": "Reponga los egresos pendientes antes de cambiar el monto fijo del fondo."}
                )
            fondo.monto_fijo = nuevo_fijo
            fondo.saldo_actual = nuevo_fijo

        fondo.save()
        return Response(_serializar_fondo(fondo))


class EgresoCajaChicaCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        fondo_id = request.data.get("fondo_id")
        if not fondo_id:
            raise ValidationError({"fondo_id": "Debe seleccionar un fondo de caja chica."})

        monto = _d2(request.data.get("monto", 0))
        if monto <= ZERO:
            raise ValidationError({"monto": "El monto del egreso debe ser mayor a L 0.00."})

        concepto = (request.data.get("concepto") or "").strip()
        if not concepto:
            raise ValidationError({"concepto": "El concepto del gasto es obligatorio."})

        categoria_gasto = (request.data.get("categoria_gasto") or CategoriaGastoCajaChica.OTROS).strip()
        if categoria_gasto not in CategoriaGastoCajaChica.values:
            raise ValidationError({"categoria_gasto": "Categoría de gasto inválida."})

        comprobante_ref = (request.data.get("comprobante_ref") or "").strip()
        fecha = _parse_fecha(request.data.get("fecha"))

        with transaction.atomic():
            fondo = get_object_or_404(FondoCajaChica.objects.select_for_update(), pk=fondo_id)
            if not _puede_operar_fondo(request.user, fondo):
                raise PermissionDenied("No tienes permiso para registrar egresos en este fondo.")
            if not fondo.activo:
                raise ValidationError({"fondo_id": "Este fondo de caja chica está inactivo."})
            if monto > fondo.saldo_actual:
                raise ValidationError(
                    {
                        "monto": (
                            f"El egreso (L {monto:.2f}) excede el saldo actual del fondo "
                            f"(L {fondo.saldo_actual:.2f})."
                        )
                    }
                )

            egreso = EgresoCajaChica.objects.create(
                fondo=fondo,
                fecha=fecha,
                concepto=concepto[:200],
                monto=monto,
                comprobante_ref=comprobante_ref[:80],
                categoria_gasto=categoria_gasto,
                registrado_por=request.user,
                repuesto=False,
            )
            fondo.saldo_actual = (fondo.saldo_actual - monto).quantize(Decimal("0.01"))
            fondo.save(update_fields=["saldo_actual", "actualizado_en"])

            registrar_auditoria(
                usuario=request.user,
                modulo="CAJA_CHICA",
                accion="EGRESO_CAJA_CHICA",
                detalle=(
                    f"Egreso L {monto:.2f} en '{fondo.nombre}' ({egreso.get_categoria_gasto_display()}): "
                    f"{concepto[:120]}. Nuevo saldo: L {fondo.saldo_actual:.2f}."
                ),
                referencia=comprobante_ref or f"ECC-{egreso.pk}",
                origen="WEB",
            )

        return Response(
            {
                "egreso": _serializar_egreso(egreso),
                "fondo": _serializar_fondo(fondo),
            },
            status=status.HTTP_201_CREATED,
        )


class ReposicionCajaChicaCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        fondo_id = request.data.get("fondo_id")
        if not fondo_id:
            raise ValidationError({"fondo_id": "Debe seleccionar un fondo de caja chica."})

        banco_origen = (request.data.get("banco_origen") or "").strip()
        if banco_origen == "caja_general":
            banco_origen = ""
        if banco_origen and banco_origen not in BancoHonduras.values:
            raise ValidationError({"banco_origen": "Banco de origen inválido."})

        fecha = _parse_fecha(request.data.get("fecha"))
        observacion = (request.data.get("observacion") or "").strip()

        with transaction.atomic():
            fondo = get_object_or_404(FondoCajaChica.objects.select_for_update(), pk=fondo_id)
            if not _puede_operar_fondo(request.user, fondo):
                raise PermissionDenied("No tienes permiso para solicitar reposición de este fondo.")
            if fondo.reposiciones.filter(estado=EstadoReposicionCajaChica.PENDIENTE).exists():
                raise ValidationError({"detail": "Ya existe una reposición pendiente de aprobación para este fondo."})

            pendientes = list(fondo.egresos.select_for_update().filter(repuesto=False))
            if not pendientes:
                raise ValidationError({"detail": "No hay egresos pendientes de reposición en este fondo."})

            total_repuesto = sum((e.monto for e in pendientes), ZERO).quantize(Decimal("0.01"))
            if total_repuesto <= ZERO:
                raise ValidationError({"detail": "El monto total a reponer debe ser mayor a L 0.00."})

            rep = ReposicionCajaChica.objects.create(
                fondo=fondo,
                fecha=fecha,
                monto_repuesto=total_repuesto,
                banco_origen=banco_origen,
                estado=EstadoReposicionCajaChica.PENDIENTE,
                solicitado_por=request.user,
                observacion=observacion,
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="CAJA_CHICA",
                accion="SOLICITAR_REPOSICION",
                detalle=f"Solicitud {rep.codigo} por L {total_repuesto:.2f} para '{fondo.nombre}'.",
                referencia=rep.codigo,
                origen="WEB",
            )

        return Response(_serializar_reposicion(rep), status=status.HTTP_201_CREATED)


class ReposicionCajaChicaAprobarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia, Administración o Contabilidad pueden aprobar reposiciones.")

        with transaction.atomic():
            rep = get_object_or_404(ReposicionCajaChica.objects.select_for_update(), pk=pk)
            fondo = get_object_or_404(FondoCajaChica.objects.select_for_update(), pk=rep.fondo_id)

            if rep.estado != EstadoReposicionCajaChica.PENDIENTE:
                raise ValidationError({"detail": f"La reposición {rep.codigo} ya fue {rep.get_estado_display().lower()}."})

            solicitante_id = rep.solicitado_por_id or fondo.responsable_id
            validar_no_auto_aprobacion(
                solicitante_id,
                request.user,
                entidad="reposición de caja chica",
                emergencia_flag=bool(request.data.get("modo_emergencia")),
                motivo_emergencia=request.data.get("motivo_emergencia", ""),
            )

            if "banco_origen" in request.data:
                banco_raw = (request.data.get("banco_origen") or "").strip()
                if banco_raw == "caja_general":
                    banco_raw = ""
                if banco_raw and banco_raw not in BancoHonduras.values:
                    raise ValidationError({"banco_origen": "Banco de origen inválido."})
                rep.banco_origen = banco_raw

            egresos_pendientes = list(
                EgresoCajaChica.objects.select_for_update().filter(fondo=fondo, repuesto=False)
            )
            if not egresos_pendientes:
                raise ValidationError({"detail": "No hay egresos pendientes para cubrir en esta reposición."})

            total_cubierto = sum((e.monto for e in egresos_pendientes), ZERO).quantize(Decimal("0.01"))
            EgresoCajaChica.objects.filter(pk__in=[e.pk for e in egresos_pendientes]).update(
                repuesto=True,
                reposicion=rep,
            )

            fondo.saldo_actual = fondo.monto_fijo
            fondo.save(update_fields=["saldo_actual", "actualizado_en"])

            rep.monto_repuesto = total_cubierto
            rep.estado = EstadoReposicionCajaChica.APROBADA
            rep.aprobado_por = request.user
            rep.aprobado_en = timezone.now()
            if request.data.get("observacion"):
                rep.observacion = str(request.data.get("observacion")).strip()
            rep.save()

            partida = contabilizar_reposicion_caja_chica(rep, egresos_pendientes, usuario=request.user)
            if partida is not None:
                rep.partida_contable = partida
                rep.save(update_fields=["partida_contable"])

            registrar_auditoria(
                usuario=request.user,
                modulo="CAJA_CHICA",
                accion="APROBAR_REPOSICION",
                detalle=(
                    f"Reposición {rep.codigo} aprobada por L {total_cubierto:.2f}. "
                    f"Fondo '{fondo.nombre}' restaurado a L {fondo.saldo_actual:.2f}. "
                    f"Partida: {partida.numero if partida else 'N/A'}."
                ),
                referencia=rep.codigo,
                origen="WEB",
            )
            registrar_trazabilidad(
                modulo="facturacion",
                accion="REPOSICION_CAJA_CHICA",
                usuario=request.user,
                referencia=rep.codigo,
                detalle=f"Partida contable {partida.numero if partida else 'N/A'} por L {total_cubierto:.2f}",
            )

        return Response(
            {
                "reposicion": _serializar_reposicion(rep),
                "fondo": _serializar_fondo(fondo),
                "partida_contable_id": partida.id if partida else None,
                "partida_numero": partida.numero if partida else None,
                "total_debe": f"{partida.total_debe:.2f}" if partida else "0.00",
                "total_haber": f"{partida.total_haber:.2f}" if partida else "0.00",
            }
        )


class ReposicionCajaChicaRechazarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia, Administración o Contabilidad pueden rechazar reposiciones.")

        with transaction.atomic():
            rep = get_object_or_404(ReposicionCajaChica.objects.select_for_update(), pk=pk)
            if rep.estado != EstadoReposicionCajaChica.PENDIENTE:
                raise ValidationError({"detail": f"La reposición {rep.codigo} ya fue {rep.get_estado_display().lower()}."})

            motivo = (request.data.get("observacion") or request.data.get("motivo") or "").strip()
            rep.estado = EstadoReposicionCajaChica.RECHAZADA
            rep.aprobado_por = request.user
            rep.aprobado_en = timezone.now()
            if motivo:
                rep.observacion = motivo
            rep.save()

            registrar_auditoria(
                usuario=request.user,
                modulo="CAJA_CHICA",
                accion="RECHAZAR_REPOSICION",
                detalle=f"Reposición {rep.codigo} rechazada. {motivo}",
                referencia=rep.codigo,
                origen="WEB",
            )

        return Response(_serializar_reposicion(rep))
