from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from bodega.models import EstadoJornadaBodega, JornadaBodega
from clientes.models import PuntoVenta
from distribucion.models import Carga, EstadoCarga
from facturacion.models import EstadoTurnoCaja, TurnoCaja

from .models import AuditLog, RoleCode, User
from .permissions import IsGerenciaOrChequeoReadOnly


def _user_display_name(user):
    if user is None:
        return ""
    return (user.get_full_name() or "").strip() or user.username


class AuditoriaEnVivoView(APIView):
    permission_classes = [IsAuthenticated, IsGerenciaOrChequeoReadOnly]

    def get(self, request):
        after_id_raw = (request.query_params.get("after_id") or "").strip()
        modulo = (request.query_params.get("modulo") or "").strip()
        usuario = (request.query_params.get("usuario") or "").strip()

        qs = AuditLog.objects.select_related("usuario", "usuario__role")
        if modulo:
            qs = qs.filter(modulo__iexact=modulo)
        if usuario:
            if usuario.isdigit():
                qs = qs.filter(usuario_id=int(usuario))
            else:
                qs = qs.filter(
                    Q(usuario__username__icontains=usuario)
                    | Q(usuario__first_name__icontains=usuario)
                    | Q(usuario__last_name__icontains=usuario)
                )

        after_id = None
        if after_id_raw.isdigit():
            after_id = int(after_id_raw)
            logs = list(qs.filter(id__gt=after_id).order_by("id")[:50])
        else:
            logs = list(qs.order_by("-creado_en", "-id")[:50])

        return Response(
            {
                "results": [
                    {
                        "id": log.id,
                        "usuario_id": log.usuario_id,
                        "usuario_nombre": _user_display_name(log.usuario) or "Sistema",
                        "usuario_username": log.usuario.username if log.usuario_id else "",
                        "rol": log.rol,
                        "modulo": log.modulo,
                        "accion": log.accion,
                        "detalle": log.detalle,
                        "referencia": log.referencia,
                        "monto": f"{log.monto:.2f}" if log.monto is not None else None,
                        "origen": log.origen,
                        "creado_en": log.creado_en.isoformat(),
                    }
                    for log in logs
                ],
                "latest_id": max((log.id for log in logs), default=after_id or 0),
            }
        )


def _estado_ruta_vendedor(carga):
    if carga is None:
        return "Sin ruta"
    if carga.estado in (
        EstadoCarga.EN_RUTA,
        EstadoCarga.CONFIRMADA,
        EstadoCarga.APROBADA,
        EstadoCarga.PENDIENTE_CHEQUEO_SALIDA,
        EstadoCarga.SOLICITADA,
        EstadoCarga.PENDIENTE_APROBACION,
    ):
        return "En ruta"
    if carga.estado in (
        EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
        EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
    ):
        return "Pendiente de liquidar"
    if carga.estado == EstadoCarga.CERRADA:
        return "Liquidado correctamente"
    return "Sin ruta"


class OperacionVivoView(APIView):
    permission_classes = [IsAuthenticated, IsGerenciaOrChequeoReadOnly]

    def get(self, request):
        from clientes.inactividad import asegurar_evaluacion_inactividad_al_dia
        from libros.cierre_automatico import asegurar_cierre_automatico_al_dia

        asegurar_cierre_automatico_al_dia(request.user)
        asegurar_evaluacion_inactividad_al_dia(request.user)
        now = timezone.now()
        cutoff = now - timedelta(minutes=3)
        today = timezone.localdate()

        active_users = list(
            User.objects.filter(is_active=True)
            .select_related("role", "vehiculo_asignado")
            .order_by("first_name", "last_name", "username")
        )

        # Turnos de caja abiertos
        open_turnos = {
            t.punto_id: t
            for t in TurnoCaja.objects.filter(estado=EstadoTurnoCaja.ABIERTA)
            .select_related("punto", "usuario_apertura")
            .order_by("-fecha_apertura", "-id")
        }
        facturacion_users = [
            u for u in active_users if u.role_id and u.role.code == RoleCode.FACTURACION
        ]
        any_facturacion_online = any(
            u.last_seen_at is not None and u.last_seen_at >= cutoff for u in facturacion_users
        )

        cajas = []
        for punto in PuntoVenta.objects.filter(activo=True).order_by("sort_order", "name"):
            turno = open_turnos.get(punto.id)
            if turno is not None:
                cajero = turno.usuario_apertura
                cajero_online = bool(
                    cajero.last_seen_at is not None and cajero.last_seen_at >= cutoff
                )
                cajas.append(
                    {
                        "punto_id": punto.id,
                        "punto_nombre": punto.name,
                        "conectado": cajero_online or any_facturacion_online,
                        "estado": "ABIERTA",
                        "abierta_desde": turno.fecha_apertura.isoformat(),
                        "turno_id": turno.id,
                        "usuario_nombre": _user_display_name(cajero),
                    }
                )
            else:
                cajas.append(
                    {
                        "punto_id": punto.id,
                        "punto_nombre": punto.name,
                        "conectado": any_facturacion_online,
                        "estado": "CERRADA",
                        "abierta_desde": None,
                        "turno_id": None,
                        "usuario_nombre": "",
                    }
                )

        # Bodega
        inventario_users = [
            u for u in active_users if u.role_id and u.role.code == RoleCode.INVENTARIO
        ]
        bodega_conectado = any(
            u.last_seen_at is not None and u.last_seen_at >= cutoff for u in inventario_users
        )
        jornada_abierta = (
            JornadaBodega.objects.filter(estado=EstadoJornadaBodega.ABIERTA)
            .select_related("abierta_por")
            .order_by("-abierta_en", "-id")
            .first()
        )
        jornada_hoy = (
            jornada_abierta
            or JornadaBodega.objects.filter(fecha=today)
            .select_related("abierta_por", "cerrada_por")
            .order_by("-id")
            .first()
        )
        bodega_info = {
            "conectado": bodega_conectado,
            "estado": EstadoJornadaBodega.ABIERTA if jornada_abierta else EstadoJornadaBodega.CERRADA,
            "jornada": (
                {
                    "id": jornada_hoy.id,
                    "fecha": jornada_hoy.fecha.isoformat(),
                    "estado": jornada_hoy.estado,
                    "abierta_por": _user_display_name(jornada_hoy.abierta_por),
                    "abierta_en": jornada_hoy.abierta_en.isoformat(),
                    "cerrada_por": _user_display_name(jornada_hoy.cerrada_por),
                    "cerrada_en": jornada_hoy.cerrada_en.isoformat() if jornada_hoy.cerrada_en else None,
                }
                if jornada_hoy
                else None
            ),
            "usuarios": [
                {
                    "id": u.id,
                    "username": u.username,
                    "nombre": _user_display_name(u),
                    "conectado": bool(u.last_seen_at is not None and u.last_seen_at >= cutoff),
                    "last_seen_at": u.last_seen_at.isoformat() if u.last_seen_at else None,
                }
                for u in inventario_users
            ],
        }

        # Vendedores
        vendedor_users = [
            u for u in active_users if u.role_id and u.role.code == RoleCode.VENDEDOR
        ]
        vehiculo_ids = [u.vehiculo_asignado_id for u in vendedor_users if u.vehiculo_asignado_id]
        cargas_por_vehiculo = {}
        if vehiculo_ids:
            # Preferir carga abierta o del día de hoy
            cargas_qs = (
                Carga.objects.filter(vehiculo_id__in=vehiculo_ids)
                .exclude(estado=EstadoCarga.CANCELADA)
                .filter(
                    Q(fecha=today)
                    | Q(
                        estado__in=[
                            EstadoCarga.EN_RUTA,
                            EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
                            EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE,
                            EstadoCarga.CONFIRMADA,
                        ]
                    )
                )
                .order_by("-fecha", "-id")
            )
            for c in cargas_qs:
                if c.vehiculo_id not in cargas_por_vehiculo:
                    cargas_por_vehiculo[c.vehiculo_id] = c

        vendedores = []
        for u in vendedor_users:
            carga = cargas_por_vehiculo.get(u.vehiculo_asignado_id) if u.vehiculo_asignado_id else None
            vendedores.append(
                {
                    "id": u.id,
                    "username": u.username,
                    "nombre": _user_display_name(u),
                    "conectado": bool(u.last_seen_at is not None and u.last_seen_at >= cutoff),
                    "ultima_sincronizacion": u.last_seen_at.isoformat() if u.last_seen_at else None,
                    "vehiculo": u.vehiculo_asignado.nombre if u.vehiculo_asignado_id else "",
                    "carga_id": carga.id if carga else None,
                    "estado_ruta": _estado_ruta_vendedor(carga),
                }
            )

        # Lista general de usuarios en línea (last_seen_at < 3 minutos)
        usuarios_en_linea = []
        for u in active_users:
            if u.last_seen_at is not None and u.last_seen_at >= cutoff:
                role_code = u.role.code if u.role_id else ""
                estado_op = "En línea"
                if role_code == RoleCode.FACTURACION:
                    abierta = any(
                        t.usuario_apertura_id == u.id for t in open_turnos.values()
                    )
                    estado_op = "Caja ABIERTA" if abierta else "Caja CERRADA"
                elif role_code == RoleCode.INVENTARIO:
                    estado_op = (
                        "Jornada ABIERTA" if jornada_abierta else "Jornada CERRADA"
                    )
                elif role_code == RoleCode.VENDEDOR:
                    carga = (
                        cargas_por_vehiculo.get(u.vehiculo_asignado_id)
                        if u.vehiculo_asignado_id
                        else None
                    )
                    estado_op = _estado_ruta_vendedor(carga)

                usuarios_en_linea.append(
                    {
                        "id": u.id,
                        "username": u.username,
                        "nombre": _user_display_name(u),
                        "rol_code": role_code,
                        "rol_nombre": u.role.name if u.role_id else "Gerencia",
                        "last_seen_at": u.last_seen_at.isoformat(),
                        "estado_operativo": estado_op,
                    }
                )

        # Alertas operativas en tiempo real para Gerencia y Administración
        from bodega.models import AlertaStockMinimo, Compra, EstadoCompra
        from clientes.models import ClienteHistorial, EstadoSolicitudCredito, SolicitudCredito, TipoHistorialCliente
        from distribucion.models import EstadoSolicitudCarga, SolicitudCarga, Vehiculo
        from distribucion.workflow import estado_unico_vehiculo

        alertas_operativas = []

        if jornada_abierta is None:
            alertas_operativas.append(
                {
                    "id": "bodega_cerrada",
                    "severidad": "critica",
                    "titulo": "Bodega cerrada",
                    "afecta": "Bloquea ingresos, recepción de compras, cargas a camiones, ajustes y retornos a bodega.",
                    "accion_label": "Abrir jornada de Bodega",
                    "accion_ruta": "/bodega",
                }
            )

        cajas_cerradas = [c["punto_nombre"] for c in cajas if c["estado"] != "ABIERTA"]
        if cajas_cerradas:
            alertas_operativas.append(
                {
                    "id": "cajas_cerradas",
                    "severidad": "critica" if len(cajas_cerradas) == len(cajas) else "advertencia",
                    "titulo": (
                        "Todas las cajas están cerradas"
                        if len(cajas_cerradas) == len(cajas)
                        else f"{len(cajas_cerradas)} caja(s) cerrada(s)"
                    ),
                    "afecta": f"Bloquea facturación en efectivo y cobros en: {', '.join(cajas_cerradas)}.",
                    "accion_label": "Ir a Caja y abrir turno",
                    "accion_ruta": "/caja",
                }
            )

        sol_aprobacion = SolicitudCarga.objects.filter(estado=EstadoSolicitudCarga.PENDIENTE_APROBACION).count()
        if sol_aprobacion > 0:
            alertas_operativas.append(
                {
                    "id": "solicitudes_carga",
                    "severidad": "advertencia",
                    "titulo": f"{sol_aprobacion} solicitud(es) de carga por aprobar",
                    "afecta": "Vendedores esperando autorización de Gerencia para cargar su camión y salir a ruta.",
                    "accion_label": "Aprobar en Despacho",
                    "accion_ruta": "/despacho",
                }
            )

        sol_por_cargar = SolicitudCarga.objects.filter(
            estado__in=[
                EstadoSolicitudCarga.APROBADA,
                EstadoSolicitudCarga.EN_PREPARACION,
                EstadoSolicitudCarga.PENDIENTE_CHEQUEO_BODEGA,
                EstadoSolicitudCarga.LISTA_PARA_SALIDA,
            ]
        ).count()
        if sol_por_cargar > 0:
            alertas_operativas.append(
                {
                    "id": "camiones_por_cargar",
                    "severidad": "advertencia",
                    "titulo": f"{sol_por_cargar} camión(es) aprobado(s) pendiente(s) de cargar en Bodega",
                    "afecta": "La carga fue aprobada por Gerencia pero Bodega aún no ha despachado la salida del camión.",
                    "accion_label": "Cargar / Despachar",
                    "accion_ruta": "/despacho",
                }
            )

        cargas_regreso = Carga.objects.filter(
            estado__in=[EstadoCarga.REGRESO_PENDIENTE_CHEQUEO, EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE]
        ).count()
        if cargas_regreso > 0:
            alertas_operativas.append(
                {
                    "id": "regresos_pendientes",
                    "severidad": "critica",
                    "titulo": f"{cargas_regreso} camión(es) pendiente(s) de chequeo de regreso",
                    "afecta": "El camión regresó de ruta y está bloqueado hasta que Bodega/Gerencia cierre su descarga y liquidación.",
                    "accion_label": "Chequear regreso",
                    "accion_ruta": "/regreso",
                }
            )

        compras_pendientes = Compra.objects.filter(estado=EstadoCompra.PENDIENTE_BODEGA).count()
        if compras_pendientes > 0:
            alertas_operativas.append(
                {
                    "id": "compras_pendientes_bodega",
                    "severidad": "advertencia",
                    "titulo": f"{compras_pendientes} compra(s) pendiente(s) de recepción física",
                    "afecta": "El inventario de estas facturas de proveedor aún no ingresa a Bodega ni al Kárdex.",
                    "accion_label": "Comprobar en Bodega",
                    "accion_ruta": "/bodega",
                }
            )

        creditos_pendientes = SolicitudCredito.objects.filter(estado=EstadoSolicitudCredito.PENDIENTE).count()
        if creditos_pendientes > 0:
            alertas_operativas.append(
                {
                    "id": "creditos_pendientes",
                    "severidad": "info",
                    "titulo": f"{creditos_pendientes} solicitud(es) de crédito pendiente(s)",
                    "afecta": "Clientes esperando autorización de crédito por Gerencia.",
                    "accion_label": "Revisar créditos",
                    "accion_ruta": "/clientes",
                }
            )

        inactividad_recientes = list(
            ClienteHistorial.objects.filter(
                tipo=TipoHistorialCliente.INACTIVIDAD,
                notificado_gerencia=True,
                creado_en__gte=now - timedelta(days=7),
            )
            .select_related("cliente")
            .order_by("-creado_en")[:10]
        )
        if inactividad_recientes:
            alertas_operativas.append(
                {
                    "id": "clientes_inactividad_1_mes",
                    "severidad": "advertencia",
                    "titulo": f"{len(inactividad_recientes)} cliente(s) regresaron a Cat 1 por inactividad (> 1 mes)",
                    "afecta": "Se desactivaron sus precios especiales y descuentos por superar 30 días sin compras.",
                    "accion_label": "Ver Panel de Clientes",
                    "accion_ruta": "/en-vivo",
                }
            )

        stock_criticos = list(
            AlertaStockMinimo.objects.filter(resuelta=False)
            .select_related("producto", "ubicacion")
            .order_by("-creado_en", "-id")[:50]
        )
        if stock_criticos:
            alertas_operativas.append(
                {
                    "id": "stock_minimo_critico",
                    "severidad": "critica",
                    "titulo": f"{len(stock_criticos)} producto(s) en stock mínimo crítico",
                    "afecta": "Existencia igual o menor al stock mínimo configurado por bodega.",
                    "accion_label": "Ver en Bodega",
                    "accion_ruta": "/bodega",
                }
            )

        hace_7_dias = now - timedelta(days=7)
        precios_bajo_min = list(
            AuditLog.objects.filter(
                accion="ALERTA_PRECIO_BAJO_MINIMO",
                creado_en__gte=hace_7_dias,
            )
            .select_related("usuario")
            .order_by("-creado_en", "-id")[:25]
        )
        precios_hoy_count = sum(1 for p in precios_bajo_min if timezone.localdate(p.creado_en) == today)
        if precios_hoy_count > 0:
            alertas_operativas.append(
                {
                    "id": "precios_bajo_minimo",
                    "severidad": "advertencia",
                    "titulo": f"{precios_hoy_count} alerta(s) hoy de precio bajo mínimo de ganancia",
                    "afecta": "Se detectaron precios por debajo del mínimo de ganancia en productos, precios especiales o facturación.",
                    "accion_label": "Revisar Productos",
                    "accion_ruta": "/productos",
                }
            )

        flota = []
        for veh in Vehiculo.objects.filter(activo=True).select_related("vendedor").order_by("codigo"):
            est = estado_unico_vehiculo(veh)
            flota.append(
                {
                    "id": veh.id,
                    "codigo": veh.codigo,
                    "nombre": veh.nombre,
                    "vendedor": _user_display_name(veh.vendedor) if veh.vendedor_id else "Sin asignar",
                    "estado_codigo": est["codigo"],
                    "estado_etiqueta": est["etiqueta"],
                    "estado_color": est["color"],
                    "ruta_autorizada": est["ruta_autorizada"],
                }
            )

        from libros.resumen_gerencia import (
            calcular_metricas_ganancia_dia,
            capturar_snapshot_inventario_diario,
            serializar_snapshot_inventario,
        )

        snapshot_hoy = capturar_snapshot_inventario_diario(today)
        metricas_hoy = calcular_metricas_ganancia_dia(today)

        from datetime import datetime, time as dt_time
        from decimal import Decimal
        from bodega.models import Existencia, Movimiento, TipoMovimiento
        from facturacion.caja_cxc_views import _totales_turno
        from facturacion.models import EstadoFactura, Factura, FormaPago
        from libros.models import InstantaneaAperturaDiaria
        from .novedades_gerencia import construir_novedades_gerencia

        tz = timezone.get_current_timezone()
        inicio_dt = timezone.make_aware(datetime.combine(today, dt_time.min), tz)
        fin_dt = timezone.make_aware(datetime.combine(today, dt_time.max), tz)

        turnos_hoy = list(
            TurnoCaja.objects.filter(fecha_apertura__range=(inicio_dt, fin_dt))
            .prefetch_related("movimientos__factura")
            .order_by("fecha_apertura", "id")
        )
        ids_turnos = {t.id for t in turnos_hoy}
        for t_open in open_turnos.values():
            if t_open.id not in ids_turnos:
                turnos_hoy.append(t_open)

        caja_inicial = sum((t.monto_inicial for t in turnos_hoy), Decimal("0.00"))
        caja_actual_esperado = Decimal("0.00")
        caja_ingresos_ef = Decimal("0.00")
        caja_egresos_ef = Decimal("0.00")
        caja_transferencias_cheques = Decimal("0.00")
        formas_no_efectivo = {
            FormaPago.TRANSFERENCIA,
            FormaPago.DEPOSITO,
            FormaPago.VOUCHER,
            FormaPago.CHEQUE,
        }
        for t in turnos_hoy:
            ing_ef, _ing_tr, egr_ef, esp_ef = _totales_turno(t)
            caja_ingresos_ef += ing_ef
            caja_egresos_ef += egr_ef
            caja_transferencias_cheques += sum(
                (
                    m.monto
                    for m in t.movimientos.all()
                    if m.tipo in ("ingreso_venta", "abono_cxc")
                    and m.forma in formas_no_efectivo
                    and (m.factura_id is None or m.factura.estado == EstadoFactura.VIGENTE)
                ),
                Decimal("0.00"),
            )
            if t.estado == EstadoTurnoCaja.ABIERTA:
                caja_actual_esperado += esp_ef
            elif t.efectivo_contado is not None:
                caja_actual_esperado += t.efectivo_contado
            else:
                caja_actual_esperado += t.efectivo_esperado

        facturas_hoy = list(Factura.objects.filter(fecha=today, estado=EstadoFactura.VIGENTE))
        ventas_contado_hoy = sum((f.total_documento for f in facturas_hoy if f.condicion == "contado"), Decimal("0.00"))
        ventas_credito_hoy = sum((f.total_documento for f in facturas_hoy if f.condicion == "credito"), Decimal("0.00"))

        inv_actual_cant = Decimal("0.000")
        inv_actual_val = Decimal("0.00")
        for ex in Existencia.objects.filter(cantidad__gt=0).select_related("producto"):
            qty = ex.cantidad or Decimal("0.000")
            cu = ex.costo_unitario or ex.producto.costo_ultimo or Decimal("0.00")
            inv_actual_cant += qty
            inv_actual_val += (qty * cu).quantize(Decimal("0.01"))

        snap_apertura = InstantaneaAperturaDiaria.objects.filter(fecha=today).first()
        if snap_apertura and isinstance(snap_apertura.inventario_global, dict):
            inv_ini_cant = Decimal(str(snap_apertura.inventario_global.get("cantidad_total", "0.000")))
            inv_ini_val = Decimal(str(snap_apertura.inventario_global.get("valor_total", "0.00")))
        else:
            inv_ini_cant = snapshot_hoy.total_unidades_iniciales
            inv_ini_val = snapshot_hoy.costo_total_inventario

        mermas_hoy_movs = list(
            Movimiento.objects.filter(tipo=TipoMovimiento.SALIDA_DANADO, creado_en__range=(inicio_dt, fin_dt))
        )
        mermas_hoy_cant = sum((abs(m.cantidad) for m in mermas_hoy_movs), Decimal("0.000"))
        mermas_hoy_val = sum((m.costo_total for m in mermas_hoy_movs), Decimal("0.00"))

        resumen_ejecutivo_hoy = {
            "fecha": today.isoformat(),
            "caja_inicial": f"{caja_inicial:.2f}",
            "caja_ingresos_efectivo": f"{caja_ingresos_ef:.2f}",
            "caja_egresos_efectivo": f"{caja_egresos_ef:.2f}",
            "caja_transferencias_cheques": f"{caja_transferencias_cheques:.2f}",
            "caja_final": f"{caja_actual_esperado:.2f}",
            "ventas_contado": f"{ventas_contado_hoy:.2f}",
            "ventas_credito": f"{ventas_credito_hoy:.2f}",
            "ventas_totales": f"{(ventas_contado_hoy + ventas_credito_hoy):.2f}",
            "facturas_hoy_count": len(facturas_hoy),
            "inventario_inicial_unidades": f"{inv_ini_cant:.3f}",
            "inventario_inicial_valor": f"{inv_ini_val:.2f}",
            "inventario_actual_unidades": f"{inv_actual_cant:.3f}",
            "inventario_actual_valor": f"{inv_actual_val:.2f}",
            "mermas_unidades": f"{mermas_hoy_cant:.3f}",
            "mermas_valor": f"{mermas_hoy_val:.2f}",
        }

        novedades_gerencia = construir_novedades_gerencia(
            today=today,
            cajas=cajas,
            jornada_abierta=jornada_abierta,
            sol_aprobacion=sol_aprobacion,
            sol_por_cargar=sol_por_cargar,
            cargas_regreso=cargas_regreso,
            compras_pendientes=compras_pendientes,
            creditos_pendientes=creditos_pendientes,
            stock_criticos=stock_criticos,
            inactividad_recientes=inactividad_recientes,
            precios_bajo_min=precios_bajo_min,
        )

        return Response(
            {
                "timestamp": now.isoformat(),
                "inicio_dia": serializar_snapshot_inventario(snapshot_hoy),
                "resumen_ejecutivo_hoy": resumen_ejecutivo_hoy,
                "novedades_gerencia": novedades_gerencia,
                "ganancia_bruta_acumulada": f"{metricas_hoy['ganancia_bruta']:.2f}",
                "resumen_dia": {
                    "fecha": today.isoformat(),
                    "ventas_totales_netas": f"{metricas_hoy['ventas_totales_netas']:.2f}",
                    "costo_de_lo_vendido": f"{metricas_hoy['costo_de_lo_vendido']:.2f}",
                    "ganancia_bruta": f"{metricas_hoy['ganancia_bruta']:.2f}",
                    "margen_bruto_porcentaje": f"{metricas_hoy['margen_bruto_porcentaje']:.2f}",
                    "total_descuentos_otorgados": f"{metricas_hoy['total_descuentos_otorgados']:.2f}",
                },
                "alertas_operativas": alertas_operativas,
                "clientes_inactividad_recientes": [
                    {
                        "id": h.id,
                        "cliente_id": h.cliente_id,
                        "cliente_codigo": h.cliente.codigo,
                        "cliente_nombre": h.cliente.nombre,
                        "motivo": h.motivo,
                        "detalle": h.detalle,
                        "categoria_anterior": h.categoria_anterior,
                        "categoria_nueva": h.categoria_nueva,
                        "descuentos_desactivados": h.descuentos_desactivados,
                        "creado_en": h.creado_en.isoformat(),
                    }
                    for h in inactividad_recientes
                ],
                "alertas_stock_minimo": [
                    {
                        "id": al.id,
                        "producto_id": al.producto_id,
                        "producto_nombre": al.producto.nombre,
                        "producto_codigo": al.producto.codigo,
                        "ubicacion_id": al.ubicacion_id,
                        "ubicacion_nombre": al.ubicacion.nombre,
                        "ubicacion_tipo": al.ubicacion.tipo,
                        "existencia_actual": f"{al.existencia_actual:.3f}",
                        "stock_minimo": f"{al.stock_minimo:.3f}",
                        "origen": al.origen,
                        "referencia": al.referencia,
                        "mensaje": al.mensaje,
                        "creado_en": al.creado_en.isoformat(),
                    }
                    for al in stock_criticos
                ],
                "alertas_precio_bajo_minimo": [
                    {
                        "id": log.id,
                        "usuario_nombre": _user_display_name(log.usuario) or "Sistema",
                        "modulo": log.modulo,
                        "detalle": log.detalle,
                        "referencia": log.referencia,
                        "monto": f"{log.monto:.2f}" if log.monto is not None else None,
                        "creado_en": log.creado_en.isoformat(),
                    }
                    for log in precios_bajo_min
                ],
                "flota": flota,
                "usuarios_en_linea": usuarios_en_linea,
                "cajas": cajas,
                "bodega": bodega_info,
                "vendedores": vendedores,
            }
        )
