from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from accounts.permissions import require_access, validar_no_auto_aprobacion
from bodega.models import SolicitudAjusteInventario
from bodega.services import StockError
from clientes.models import SolicitudCredito
from facturacion.models import CanalFactura, EstadoFactura, Factura, FormaPago, Pago

from .models import (
    Carga,
    EstadoCarga,
    EstadoSolicitudCarga,
    LiquidacionRuta,
    Retorno,
    SolicitudCarga,
)
from .services import regresar
from .workflow import registrar_transicion


def _d2(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Monto inválido: {val}"}) from exc


def _d3(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Cantidad inválida: {val}"}) from exc


def _resumen_monetario_carga(carga):
    facturas_ids = list(
        Factura.objects.filter(
            canal=CanalFactura.RUTA,
            estado=EstadoFactura.VIGENTE,
            lineas__carga_linea__carga=carga,
        )
        .values_list("id", flat=True)
        .distinct()
    )
    pagos = Pago.objects.filter(factura_id__in=facturas_ids)
    ef = sum((p.monto for p in pagos if p.forma == FormaPago.EFECTIVO), Decimal("0.00"))
    tr = sum((p.monto for p in pagos if p.forma == FormaPago.TRANSFERENCIA), Decimal("0.00"))
    return ef, tr, len(facturas_ids)


class CargaLiquidarView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.retorno", "operate")]

    def get(self, request, carga_id):
        carga = get_object_or_404(
            Carga.objects.select_related("vehiculo__vendedor", "retorno", "liquidacion").prefetch_related("lineas__producto"),
            pk=carga_id,
        )
        ef_esp, tr_esp, num_fac = _resumen_monetario_carga(carga)
        liq = getattr(carga, "liquidacion", None)
        gastos_qs = carga.gastos_directos.select_related("registrado_por").order_by("id")
        gastos_total = sum((g.monto for g in gastos_qs), Decimal("0.00"))
        gastos_list = [
            {
                "id": g.id,
                "fecha": g.fecha.isoformat(),
                "tipo": g.tipo,
                "tipo_label": g.get_tipo_display(),
                "monto": f"{g.monto:.2f}",
                "comprobante_ref": g.comprobante_ref,
                "observaciones": g.observaciones,
            }
            for g in gastos_qs
        ]
        return Response(
            {
                "carga_id": carga.id,
                "vehiculo_nombre": carga.vehiculo.nombre,
                "fecha": carga.fecha.isoformat(),
                "estado": carga.estado,
                "facturas_ruta_count": num_fac,
                "efectivo_esperado": f"{ef_esp:.2f}",
                "transferencias_esperadas": f"{tr_esp:.2f}",
                "total_esperado": f"{(ef_esp + tr_esp):.2f}",
                "gastos_directos_total": f"{gastos_total:.2f}",
                "gastos_directos": gastos_list,
                "liquidacion": (
                    {
                        "id": liq.id,
                        "estado": liq.estado,
                        "efectivo_entregado": f"{liq.efectivo_entregado:.2f}",
                        "transferencias_reportadas": f"{liq.transferencias_reportadas:.2f}",
                        "diferencia_monetaria": f"{liq.diferencia_monetaria:.2f}",
                        "tiene_diferencia_fisica": liq.tiene_diferencia_fisica,
                        "motivo_gerencia": liq.motivo_gerencia,
                    }
                    if liq
                    else None
                ),
            }
        )

    def post(self, request, carga_id):
        carga = get_object_or_404(
            Carga.objects.select_related("vehiculo__vendedor", "retorno").prefetch_related("lineas__producto"),
            pk=carga_id,
        )
        efectivo_entregado = _d2(request.data.get("efectivo_entregado") or "0.00")
        transferencias_reportadas = _d2(request.data.get("transferencias_reportadas") or "0.00")
        if efectivo_entregado < 0 or transferencias_reportadas < 0:
            raise ValidationError({"detail": "Los montos entregados no pueden ser negativos."})
        observaciones = (request.data.get("observaciones") or "").strip()

        raw_lineas = request.data.get("lineas")
        with transaction.atomic():
            carga = Carga.objects.select_for_update().get(pk=carga.pk)
            if carga.estado == EstadoCarga.CERRADA:
                raise ValidationError({"detail": "Esta carga ya está cerrada."})

            liq_existente = LiquidacionRuta.objects.select_for_update().filter(carga=carga).first()
            if liq_existente is not None and liq_existente.estado in ("pendiente_aprobacion", "aprobada"):
                return Response(
                    {
                        "code": "LIQUIDACION_DUPLICADA",
                        "detail": (
                            f"Esta carga ya tiene una liquidación en estado '{liq_existente.estado}'. "
                            "Solo se permite re-liquidar si la liquidación anterior fue rechazada."
                        ),
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            retorno = getattr(carga, "retorno", None)
            if retorno is None:
                if not isinstance(raw_lineas, list):
                    raise ValidationError({"lineas": "Debes ingresar el conteo físico de cada producto."})
                conteo = {}
                for item in raw_lineas:
                    conteo[int(item["linea_id"])] = _d3(item["regresado"])
                try:
                    retorno = regresar(carga, conteo, request.user, dejar_pendiente_gerencia=True)
                except StockError as exc:
                    raise ValidationError({"detail": exc.message}) from exc
            else:
                carga.estado = EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE
                carga.save(update_fields=["estado"])

            danados_det = []
            for rl in retorno.lineas.select_related("linea__producto").all():
                if rl.danado > 0:
                    danados_det.append(f"{rl.linea.producto.nombre}: {rl.danado} dañado")
            tiene_diff_fisica = len(danados_det) > 0

            ef_esp, tr_esp, _cnt = _resumen_monetario_carga(carga)
            diff_mon = (efectivo_entregado + transferencias_reportadas) - (ef_esp + tr_esp)

            liq, _created = LiquidacionRuta.objects.update_or_create(
                carga=carga,
                defaults={
                    "efectivo_esperado": ef_esp,
                    "transferencias_esperadas": tr_esp,
                    "efectivo_entregado": efectivo_entregado,
                    "transferencias_reportadas": transferencias_reportadas,
                    "diferencia_monetaria": diff_mon,
                    "tiene_diferencia_fisica": tiene_diff_fisica,
                    "detalle_diferencia_fisica": "; ".join(danados_det),
                    "observaciones": observaciones,
                    "estado": "pendiente_aprobacion",
                    "creado_por": request.user,
                },
            )
            registrar_transicion(
                entidad="carga",
                entidad_id=carga.id,
                estado_anterior=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
                estado_nuevo=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
                usuario=request.user,
                origen="web",
                observaciones=(
                    f"Liquidación enviada a Gerencia. Dif. monetaria: L {diff_mon:.2f}. "
                    f"{'Con diferencia física.' if tiene_diff_fisica else 'Sin diferencia física.'}"
                ),
            )

        return Response(
            {
                "status": "pendiente_autorizacion_cierre",
                "liquidacion_id": liq.id,
                "diferencia_monetaria": f"{liq.diferencia_monetaria:.2f}",
                "tiene_diferencia_fisica": liq.tiene_diferencia_fisica,
                "message": "Liquidación física y monetaria registrada. Pendiente autorización de Gerencia para liberar el vehículo.",
            },
            status=status.HTTP_201_CREATED,
        )


class LiquidacionDecidirView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.retorno", "full")]

    def post(self, request, pk):
        decision = (request.data.get("decision") or "").strip().lower()
        if decision not in {"aprobar", "rechazar"}:
            raise ValidationError({"decision": "La decisión debe ser 'aprobar' o 'rechazar'."})
        motivo = (request.data.get("motivo") or request.data.get("comentario") or "").strip()

        with transaction.atomic():
            liq = get_object_or_404(
                LiquidacionRuta.objects.select_for_update().select_related("carga__vehiculo"),
                pk=pk,
            )
            if liq.estado != "pendiente_aprobacion":
                raise ValidationError({"detail": "Esta liquidación ya fue procesada."})

            validar_no_auto_aprobacion(
                liq.creado_por_id,
                request.user,
                entidad="liquidación de ruta",
                emergencia_flag=request.data.get("modo_emergencia"),
                motivo_emergencia=motivo,
            )
            if liq.carga.vehiculo.vendedor_id and liq.carga.vehiculo.vendedor_id != liq.creado_por_id:
                validar_no_auto_aprobacion(
                    liq.carga.vehiculo.vendedor_id,
                    request.user,
                    entidad="liquidación de ruta",
                    emergencia_flag=request.data.get("modo_emergencia"),
                    motivo_emergencia=motivo,
                )

            carga = Carga.objects.select_for_update().get(pk=liq.carga_id)
            liq.autorizado_por = request.user
            liq.autorizado_en = timezone.now()
            liq.motivo_gerencia = motivo

            if decision == "aprobar":
                liq.estado = "aprobada"
                carga.estado = EstadoCarga.CERRADA
                carga.save(update_fields=["estado"])
                registrar_transicion(
                    entidad="carga",
                    entidad_id=carga.id,
                    estado_anterior=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
                    estado_nuevo=EstadoCarga.CERRADA,
                    usuario=request.user,
                    origen="web",
                    observaciones=f"Cierre de ruta autorizado por Gerencia. {motivo}".strip(),
                )
            else:
                liq.estado = "rechazada"
                carga.estado = EstadoCarga.REGRESO_PENDIENTE_CHEQUEO
                carga.save(update_fields=["estado"])
                registrar_transicion(
                    entidad="carga",
                    entidad_id=carga.id,
                    estado_anterior=EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
                    estado_nuevo=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
                    usuario=request.user,
                    origen="web",
                    observaciones=f"Liquidación rechazada por Gerencia: {motivo or 'Revisar diferencias'}",
                )
            liq.save(update_fields=["estado", "autorizado_por", "autorizado_en", "motivo_gerencia"])
            registrar_auditoria(
                usuario=request.user,
                modulo="DISTRIBUCION",
                accion="LIQUIDACION_APROBADA" if decision == "aprobar" else "LIQUIDACION_RECHAZADA",
                detalle=f"Liquidación de {carga.vehiculo.nombre} ({decision}). {motivo}".strip(),
                referencia=f"CARGA-{carga.id}",
                monto=liq.efectivo_entregado,
                origen="WEB",
            )

        return Response({"id": liq.id, "estado": liq.estado, "carga_estado": carga.estado})


class GerenciaPendientesView(APIView):
    """
    Endpoint global de polling para el Modal Bloqueante de Gerencia.
    Solo devuelve pendientes cuando el usuario autenticado tiene rol Gerencia (o superuser).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        role_code = getattr(getattr(user, "role", None), "code", "")
        if not (user.is_superuser or role_code == "gerencia"):
            return Response({"is_gerencia": False, "count": 0, "items": []})

        items = []

        # 1. Solicitudes de carga de ruta pendientes
        for sol in (
            SolicitudCarga.objects.filter(estado=EstadoSolicitudCarga.PENDIENTE_APROBACION)
            .select_related("vendedor", "vehiculo")
            .prefetch_related("lineas__producto")
            .order_by("creado_en")
        ):
            items.append(
                {
                    "tipo": "solicitud_carga",
                    "id": sol.id,
                    "solicitado_por_id": sol.vendedor_id,
                    "es_propia": bool(sol.vendedor_id and sol.vendedor_id == user.id),
                    "titulo": f"Solicitud de carga {sol.codigo} · {sol.vehiculo.nombre}",
                    "solicitante": sol.vendedor.get_full_name().strip() or sol.vendedor.username,
                    "fecha": sol.fecha_solicitada.isoformat(),
                    "creado_en": sol.creado_en.isoformat(),
                    "resumen": f"Ruta solicitada: {sol.get_ruta_solicitada_display()} · {sol.get_modalidad_jornada_display()}",
                    "observaciones": sol.observaciones,
                    "ruta_solicitada": sol.ruta_solicitada,
                    "lineas": [
                        {
                            "producto_id": l.producto_id,
                            "producto_nombre": l.producto.nombre,
                            "unidad": l.producto.unidad,
                            "cantidad_solicitada": f"{l.cantidad_solicitada:.3f}",
                        }
                        for l in sol.lineas.all()
                    ],
                }
            )

        # 2. Cierres / Liquidaciones de ruta pendientes de autorización
        from .views import _productos_danados_de_carga

        for liq in (
            LiquidacionRuta.objects.filter(estado="pendiente_aprobacion")
            .select_related("carga__vehiculo__vendedor", "creado_por")
            .order_by("creado_en")
        ):
            c = liq.carga
            vendedor = c.vehiculo.vendedor
            items.append(
                {
                    "tipo": "liquidacion_ruta",
                    "id": liq.id,
                    "solicitado_por_id": liq.creado_por_id or (vendedor.id if vendedor else None),
                    "es_propia": bool(
                        (liq.creado_por_id and liq.creado_por_id == user.id)
                        or (vendedor and vendedor.id == user.id)
                    ),
                    "carga_id": c.id,
                    "titulo": f"Autorizar cierre de ruta · {c.vehiculo.nombre} ({c.fecha.strftime('%d/%m/%Y')})",
                    "solicitante": (
                        (vendedor.get_full_name().strip() or vendedor.username)
                        if vendedor
                        else (liq.creado_por.get_full_name().strip() or liq.creado_por.username if liq.creado_por else "Bodega")
                    ),
                    "fecha": c.fecha.isoformat(),
                    "creado_en": liq.creado_en.isoformat(),
                    "resumen": (
                        f"Esperado: L {(liq.efectivo_esperado + liq.transferencias_esperadas):.2f} · "
                        f"Entregado: L {(liq.efectivo_entregado + liq.transferencias_reportadas):.2f} · "
                        f"Diferencia: L {liq.diferencia_monetaria:.2f}"
                    ),
                    "observaciones": liq.observaciones or liq.detalle_diferencia_fisica,
                    "efectivo_esperado": f"{liq.efectivo_esperado:.2f}",
                    "transferencias_esperadas": f"{liq.transferencias_esperadas:.2f}",
                    "efectivo_entregado": f"{liq.efectivo_entregado:.2f}",
                    "transferencias_reportadas": f"{liq.transferencias_reportadas:.2f}",
                    "diferencia_monetaria": f"{liq.diferencia_monetaria:.2f}",
                    "tiene_diferencia_fisica": liq.tiene_diferencia_fisica,
                    "detalle_diferencia_fisica": liq.detalle_diferencia_fisica,
                    "productos_danados": _productos_danados_de_carga(c),
                }
            )

        # 3. Solicitudes de ajuste de inventario pendientes
        for aj in (
            SolicitudAjusteInventario.objects.filter(estado="pendiente_aprobacion")
            .select_related("existencia__producto", "existencia__ubicacion", "solicitado_por")
            .order_by("creado_en")
        ):
            items.append(
                {
                    "tipo": "ajuste_inventario",
                    "id": aj.id,
                    "solicitado_por_id": aj.solicitado_por_id,
                    "es_propia": bool(aj.solicitado_por_id and aj.solicitado_por_id == user.id),
                    "titulo": f"Ajuste de inventario · {aj.existencia.producto.nombre}",
                    "solicitante": (
                        (aj.solicitado_por.get_full_name().strip() or aj.solicitado_por.username)
                        if aj.solicitado_por_id
                        else "Bodega"
                    ),
                    "fecha": aj.creado_en.date().isoformat(),
                    "creado_en": aj.creado_en.isoformat(),
                    "resumen": (
                        f"Ubicación: {aj.existencia.ubicacion.nombre if aj.existencia.ubicacion_id else 'Bodega'} · "
                        f"Actual: {aj.cantidad_actual} → Propuesto: {aj.cantidad_propuesta}"
                    ),
                    "observaciones": aj.motivo,
                    "cantidad_propuesta": f"{aj.cantidad_propuesta:.3f}",
                }
            )

        # 4. Solicitudes de crédito de clientes pendientes
        for cr in (
            SolicitudCredito.objects.filter(estado="pendiente")
            .select_related("cliente", "solicitado_por")
            .order_by("creado_en")
        ):
            items.append(
                {
                    "tipo": "solicitud_credito",
                    "id": cr.id,
                    "solicitado_por_id": cr.solicitado_por_id,
                    "es_propia": bool(cr.solicitado_por_id and cr.solicitado_por_id == user.id),
                    "titulo": f"Solicitud de crédito · {cr.cliente.nombre}",
                    "solicitante": (
                        (cr.solicitado_por.get_full_name().strip() or cr.solicitado_por.username)
                        if cr.solicitado_por_id
                        else "Vendedor"
                    ),
                    "fecha": cr.creado_en.date().isoformat(),
                    "creado_en": cr.creado_en.isoformat(),
                    "resumen": f"Monto solicitado: L {cr.monto_solicitado:.2f}",
                    "observaciones": cr.motivo,
                    "monto_solicitado": f"{cr.monto_solicitado:.2f}",
                }
            )

        # 5. Solicitudes de reabastecimiento de Puntos de Venta pendientes
        from bodega.models import EstadoSolicitudReabastecimiento, SolicitudReabastecimiento

        for reb in (
            SolicitudReabastecimiento.objects.filter(estado=EstadoSolicitudReabastecimiento.PENDIENTE)
            .select_related("punto", "solicitado_por")
            .prefetch_related("lineas__producto")
            .order_by("creado_en")
        ):
            lineas_reb = list(reb.lineas.all())
            items.append(
                {
                    "tipo": "reabastecimiento_pdv",
                    "id": reb.id,
                    "solicitado_por_id": reb.solicitado_por_id,
                    "es_propia": bool(reb.solicitado_por_id and reb.solicitado_por_id == user.id),
                    "titulo": f"Reabastecimiento {reb.codigo} · {reb.punto.name}",
                    "punto_nombre": reb.punto.name,
                    "solicitante": (
                        (reb.solicitado_por.get_full_name().strip() or reb.solicitado_por.username)
                        if reb.solicitado_por_id
                        else "Punto de venta"
                    ),
                    "fecha": reb.creado_en.date().isoformat(),
                    "creado_en": reb.creado_en.isoformat(),
                    "resumen": f"{reb.punto.name} solicita {len(lineas_reb)} producto(s) desde Bodega Principal",
                    "observaciones": reb.nota,
                    "lineas": [
                        {
                            "producto_id": l.producto_id,
                            "producto_nombre": l.producto.nombre,
                            "unidad": l.producto.unidad,
                            "cantidad_solicitada": f"{l.cantidad_solicitada:.3f}",
                        }
                        for l in lineas_reb
                    ],
                }
            )

        # 6. Cargas de camiones pendientes de aprobación de salida por Gerencia
        for carga in (
            Carga.objects.filter(estado=EstadoCarga.PENDIENTE_APROBACION)
            .select_related("vehiculo__vendedor", "creado_por")
            .prefetch_related("lineas__producto")
            .order_by("creado_en")
        ):
            vendedor = carga.vehiculo.vendedor
            lineas_carga = list(carga.lineas.all())
            items.append(
                {
                    "tipo": "carga_pendiente_salida",
                    "id": carga.id,
                    "solicitado_por_id": carga.creado_por_id or (vendedor.id if vendedor else None),
                    "es_propia": bool(
                        (carga.creado_por_id and carga.creado_por_id == user.id)
                        or (vendedor and vendedor.id == user.id)
                    ),
                    "vehiculo_id": carga.vehiculo_id,
                    "vehiculo_nombre": carga.vehiculo.nombre,
                    "titulo": f"Salida a ruta pendiente · {carga.vehiculo.nombre}",
                    "solicitante": (
                        (vendedor.get_full_name().strip() or vendedor.username)
                        if vendedor
                        else (
                            carga.creado_por.get_full_name().strip() or carga.creado_por.username
                            if carga.creado_por_id
                            else "Bodega"
                        )
                    ),
                    "fecha": carga.fecha.isoformat(),
                    "creado_en": carga.creado_en.isoformat(),
                    "resumen": f"Ruta asignada: {carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada} · {len(lineas_carga)} producto(s) cargados",
                    "observaciones": carga.nota,
                    "ruta_solicitada": carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada,
                    "lineas": [
                        {
                            "producto_id": l.producto_id,
                            "producto_nombre": l.producto.nombre,
                            "unidad": l.producto.unidad,
                            "cantidad_solicitada": f"{l.cantidad:.3f}",
                        }
                        for l in lineas_carga
                    ],
                }
            )

        # 7. Alertas prioritarias de vehículos detenidos (+24 horas) que NO están en mantenimiento
        from .models import Vehiculo
        from .workflow import estado_unico_vehiculo

        for v in Vehiculo.objects.filter(activo=True, en_mantenimiento=False).select_related("vendedor"):
            st = estado_unico_vehiculo(v)
            if st.get("alerta_24h"):
                vendedor = v.vendedor
                horas = st.get("horas_en_estado", 24.0)
                items.append(
                    {
                        "tipo": "vehiculo_detenido_24h",
                        "id": v.id,
                        "vehiculo_id": v.id,
                        "vehiculo_nombre": v.nombre,
                        "titulo": f"Alerta +24h · {v.nombre} detenido",
                        "solicitante": (vendedor.get_full_name().strip() or vendedor.username) if vendedor else "Sin asignar",
                        "fecha": (st.get("estado_desde") or "")[:10],
                        "creado_en": st.get("estado_desde") or timezone.now().isoformat(),
                        "resumen": f"Estado actual: {st['etiqueta']} · Tiempo transcurrido: {horas:.1f} horas (+24h)",
                        "observaciones": "Este vehículo lleva más de 24 horas en un estado intermedio o activo y no está marcado en mantenimiento.",
                        "estado_flota": st["codigo"],
                        "estado_flota_label": st["etiqueta"],
                        "horas_en_estado": horas,
                    }
                )

        # 8. Devoluciones de productos por clientes pendientes de decisión de Gerencia
        from facturacion.models import DevolucionCliente, EstadoDevolucionCliente

        for dev in (
            DevolucionCliente.objects.filter(estado=EstadoDevolucionCliente.PENDIENTE)
            .select_related("factura", "cliente", "solicitado_por")
            .prefetch_related("lineas__producto")
            .order_by("creado_en")
        ):
            lineas_dev = list(dev.lineas.all())
            items.append(
                {
                    "tipo": "devolucion_cliente",
                    "id": dev.id,
                    "solicitado_por_id": dev.solicitado_por_id,
                    "es_propia": False,
                    "titulo": f"Devolución de cliente {dev.codigo} · {dev.cliente.nombre}",
                    "solicitante": (
                        (dev.solicitado_por.get_full_name().strip() or dev.solicitado_por.username)
                        if dev.solicitado_por_id
                        else "Facturación"
                    ),
                    "fecha": dev.fecha_solicitud.isoformat(),
                    "creado_en": dev.creado_en.isoformat(),
                    "factura_codigo": dev.factura.codigo,
                    "factura_fecha": dev.factura.fecha.isoformat(),
                    "es_dia_diferente": dev.es_dia_diferente,
                    "cliente_nombre": dev.cliente.nombre,
                    "monto_devuelto": f"{dev.monto_devuelto:.2f}",
                    "resumen": (
                        f"Factura {dev.factura.codigo} ({dev.factura.fecha.strftime('%d/%m/%Y')}) · "
                        f"Monto L {dev.monto_devuelto:.2f}"
                        + (" · DÍA DIFERENTE (Nota de Crédito/Pérdida)" if dev.es_dia_diferente else "")
                    ),
                    "observaciones": dev.motivo,
                    "lineas": [
                        {
                            "producto_id": l.producto_id,
                            "producto_nombre": l.producto.nombre,
                            "unidad": l.producto.unidad,
                            "cantidad_solicitada": f"{l.cantidad:.3f}",
                        }
                        for l in lineas_dev
                    ],
                }
            )

        # 9. Alertas de mantenimiento preventivo de flota
        from .mantenimiento_views import evaluar_alerta_plan
        from .models import PlanMantenimientoPreventivo

        hoy = timezone.localdate()
        for plan in (
            PlanMantenimientoPreventivo.objects.filter(activo=True, vehiculo__activo=True)
            .select_related("vehiculo")
            .order_by("vehiculo__codigo", "nombre_servicio")
        ):
            alerta = evaluar_alerta_plan(plan, hoy=hoy)
            if alerta["estado_alerta"] in ("vencido", "proximo"):
                etiqueta = "VENCIDO" if alerta["estado_alerta"] == "vencido" else "PRÓXIMO"
                items.append(
                    {
                        "tipo": "mantenimiento_preventivo",
                        "id": plan.id,
                        "vehiculo_id": plan.vehiculo_id,
                        "vehiculo_codigo": plan.vehiculo.codigo,
                        "vehiculo_nombre": plan.vehiculo.nombre,
                        "estado_alerta": alerta["estado_alerta"],
                        "es_propia": False,
                        "titulo": f"Mantenimiento {etiqueta} · {plan.vehiculo.nombre} ({plan.nombre_servicio})",
                        "solicitante": "Flota y Mantenimiento",
                        "fecha": hoy.isoformat(),
                        "creado_en": plan.actualizado_en.isoformat(),
                        "resumen": alerta["motivo"],
                        "km_restantes": alerta["km_restantes"],
                        "dias_restantes": alerta["dias_restantes"],
                    }
                )

        return Response({"is_gerencia": True, "count": len(items), "items": items})
