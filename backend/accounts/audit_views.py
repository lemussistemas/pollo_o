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
        from libros.cierre_automatico import asegurar_cierre_automatico_al_dia

        asegurar_cierre_automatico_al_dia(request.user)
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

        return Response(
            {
                "timestamp": now.isoformat(),
                "usuarios_en_linea": usuarios_en_linea,
                "cajas": cajas,
                "bodega": bodega_info,
                "vendedores": vendedores,
            }
        )
