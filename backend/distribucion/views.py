from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import ProtectedError, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from accounts.permissions import require_access
from bodega.services import StockError, exigir_bodega_abierta
from clientes.models import PuntoVenta

from .models import Carga, EstadoCarga, Ruta, SolicitudCarga, TipoVehiculo, Vehiculo
from .serializers import (
    CargaSerializer,
    CargaWriteSerializer,
    LineaWriteSerializer,
    VehiculoAssignSerializer,
    VehiculoCreateSerializer,
    VehiculoSerializer,
    tipo_vehiculo_label,
    vehiculo_tiene_historial,
)
from .services import agregar_linea, despachar, regresar


def puede_operar(user):
    return user.has_access("distribucion.carga", "operate")


def _es_admin_o_gerencia(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in {"admin", "gerencia"})


def vehiculos_para(user):
    queryset = Vehiculo.objects.filter(activo=True).select_related("vendedor")
    level = user.access_map().get("distribucion.carga", "none")
    if level == "own" and not puede_operar(user):
        return queryset.filter(vendedor=user)
    if user.has_access("distribucion.carga"):
        return queryset
    return queryset.none()


def cargas_para(user):
    return (
        Carga.objects.filter(vehiculo__in=vehiculos_para(user))
        .select_related("vehiculo", "retorno")
        .prefetch_related("lineas__producto")
        .order_by("-fecha", "-id")
    )


class VehiculoListView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga")]

    def get(self, request):
        vehicles = VehiculoSerializer(vehiculos_para(request.user), many=True).data
        payload = {
            "vehiculos": vehicles,
            "tipos_vehiculo": [{"code": c, "name": l} for c, l in TipoVehiculo.choices],
        }
        if puede_operar(request.user):
            User = get_user_model()
            payload["vendedores"] = [
                {"id": seller.id, "full_name": seller.get_full_name().strip() or seller.username}
                for seller in User.objects.filter(role__code="vendedor", is_active=True).order_by("first_name", "username")
            ]
        return Response(payload)

    def post(self, request):
        if not _es_admin_o_gerencia(request.user):
            raise PermissionDenied("Solo administración o gerencia puede agregar vehículos a la flota.")
        write = VehiculoCreateSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        vehicle = write.save()
        registrar_auditoria(
            usuario=request.user,
            modulo="DISTRIBUCION",
            accion="VEHICULO_CREADO",
            detalle=f"Vehículo creado: {vehicle.nombre} ({tipo_vehiculo_label(vehicle.tipo)}).",
            referencia=f"VEHICULO-{vehicle.id}",
            origen="WEB",
        )
        return Response(VehiculoSerializer(vehicle).data, status=status.HTTP_201_CREATED)


class VehiculoDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga", "operate")]

    def patch(self, request, pk):
        vehicle = get_object_or_404(vehiculos_para(request.user), pk=pk)
        write = VehiculoAssignSerializer(vehicle, data=request.data, partial=True)
        write.is_valid(raise_exception=True)
        write.save()
        vehicle = vehiculos_para(request.user).get(pk=vehicle.pk)
        return Response(VehiculoSerializer(vehicle).data)

    def delete(self, request, pk):
        if not _es_admin_o_gerencia(request.user):
            raise PermissionDenied("Solo administración o gerencia puede quitar vehículos de la flota.")
        vehicle = get_object_or_404(Vehiculo.objects.all(), pk=pk)
        nombre = vehicle.nombre
        User = get_user_model()
        User.objects.filter(vehiculo_asignado=vehicle).update(vehiculo_asignado=None)

        def _baja_logica():
            vehicle.activo = False
            vehicle.vendedor = None
            vehicle.save(update_fields=["activo", "vendedor"])
            registrar_auditoria(
                usuario=request.user,
                modulo="DISTRIBUCION",
                accion="VEHICULO_BAJA_LOGICA",
                detalle=f"Baja lógica de vehículo con historial: {nombre}.",
                referencia=f"VEHICULO-{vehicle.id}",
                origen="WEB",
            )
            return Response(
                {
                    "id": vehicle.id,
                    "eliminado_fisicamente": False,
                    "activo": False,
                    "detail": f"{nombre} tiene historial operativo; se dio de baja lógica y quedó oculto de la flota activa.",
                },
                status=status.HTTP_200_OK,
            )

        if vehiculo_tiene_historial(vehicle):
            return _baja_logica()

        try:
            vehicle.delete()
        except ProtectedError:
            return _baja_logica()

        registrar_auditoria(
            usuario=request.user,
            modulo="DISTRIBUCION",
            accion="VEHICULO_ELIMINADO",
            detalle=f"Vehículo eliminado permanentemente: {nombre}.",
            referencia=f"VEHICULO-{pk}",
            origen="WEB",
        )
        return Response(
            {
                "id": pk,
                "eliminado_fisicamente": True,
                "activo": False,
                "detail": f"{nombre} fue eliminado permanentemente de la flota.",
            },
            status=status.HTTP_200_OK,
        )


class CargaListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga")]

    def get(self, request):
        queryset = cargas_para(request.user)
        if request.query_params.get("vehiculo"):
            queryset = queryset.filter(vehiculo_id=request.query_params["vehiculo"])
        if request.query_params.get("fecha"):
            queryset = queryset.filter(fecha=request.query_params["fecha"])
        return Response(CargaSerializer(queryset, many=True).data)

    def post(self, request):
        if not puede_operar(request.user):
            raise PermissionDenied("No tienes permiso para esta acción.")
        write = CargaWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        vehicle = get_object_or_404(vehiculos_para(request.user), pk=write.validated_data["vehiculo"].pk)
        if vehicle.en_mantenimiento:
            raise ValidationError({"vehiculo": "Este vehículo está en mantenimiento y no puede recibir cargas ni rutas."})
        fecha_carga = write.validated_data["fecha"]
        forzar_nueva = bool(request.data.get("nueva", False))
        carga_abierta = (
            Carga.objects.filter(vehiculo=vehicle, fecha=fecha_carga, retorno__isnull=True)
            .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
            .order_by("-id")
            .first()
        )
        if carga_abierta is not None and not forzar_nueva:
            carga = carga_abierta
            created = False
        else:
            carga = Carga.objects.create(
                vehiculo=vehicle,
                fecha=fecha_carga,
                nota=write.validated_data.get("nota", ""),
                creado_por=request.user,
            )
            created = True
        carga = cargas_para(request.user).get(pk=carga.pk)
        return Response(CargaSerializer(carga).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class CargaLineaCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga", "operate")]

    def post(self, request, carga_id):
        try:
            exigir_bodega_abierta("sacar producto de bodega hacia un camión")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        carga = get_object_or_404(cargas_para(request.user), pk=carga_id)
        write = LineaWriteSerializer(data=request.data)
        write.is_valid(raise_exception=True)
        try:
            agregar_linea(carga, write.validated_data["existencia_id"], write.validated_data["cantidad"], request.user)
        except StockError as exc:
            raise ValidationError({"cantidad": exc.message}) from exc
        carga = cargas_para(request.user).get(pk=carga.pk)
        return Response(CargaSerializer(carga).data, status=status.HTTP_201_CREATED)


def vehiculos_despacho(user):
    queryset = Vehiculo.objects.filter(activo=True).select_related("vendedor")
    level = user.access_map().get("distribucion.despacho", "none")
    if level == "own" and not user.has_access("distribucion.despacho", "operate"):
        return queryset.filter(vendedor=user)
    if user.has_access("distribucion.despacho"):
        return queryset
    return queryset.none()


def _linea_despacho(linea):
    usado = linea.repartos.aggregate(total=Sum("cantidad"))["total"] or Decimal("0")
    return {
        "id": linea.id,
        "producto_nombre": linea.producto.nombre,
        "unidad": linea.producto.unidad,
        "lote": linea.lote,
        "fecha_vencimiento": linea.fecha_vencimiento,
        "cantidad": linea.cantidad,
        "despachado": usado,
        "pendiente": linea.cantidad - usado,
    }


class DespachoListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.despacho")]

    def _dia(self, user, vehiculo_id, fecha):
        vehicles = vehiculos_despacho(user)
        payload = {
            "vehiculos": VehiculoSerializer(vehicles, many=True).data,
            "puntos": [
                {"id": point.id, "code": point.code, "name": point.name}
                for point in PuntoVenta.objects.all()
            ],
            "carga": None,
            "despachos": [],
        }
        if not vehiculo_id or not fecha:
            return payload
        vehicle = get_object_or_404(vehicles, pk=vehiculo_id)
        carga = (
            Carga.objects.filter(vehiculo=vehicle, fecha=fecha, retorno__isnull=True)
            .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
            .prefetch_related("lineas__producto", "lineas__repartos", "despachos__punto", "despachos__lineas__linea__producto")
            .order_by("-id")
            .first()
            or Carga.objects.filter(vehiculo=vehicle, fecha=fecha)
            .prefetch_related("lineas__producto", "lineas__repartos", "despachos__punto", "despachos__lineas__linea__producto")
            .order_by("-id")
            .first()
        )
        if carga is None:
            return payload
        payload["carga"] = {
            "id": carga.id,
            "vehiculo_nombre": carga.vehiculo.nombre,
            "fecha": carga.fecha,
            "lineas": [_linea_despacho(linea) for linea in carga.lineas.all()],
        }
        payload["despachos"] = [
            {
                "id": item.id,
                "punto": {"id": item.punto_id, "name": item.punto.name},
                "lineas": [
                    {
                        "id": line.id,
                        "producto_nombre": line.linea.producto.nombre,
                        "lote": line.linea.lote,
                        "unidad": line.linea.producto.unidad,
                        "cantidad": line.cantidad,
                    }
                    for line in item.lineas.all()
                ],
            }
            for item in carga.despachos.all()
        ]
        return payload

    def get(self, request):
        return Response(self._dia(request.user, request.query_params.get("vehiculo"), request.query_params.get("fecha")))

    def post(self, request):
        if not request.user.has_access("distribucion.despacho", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        carga = get_object_or_404(
            Carga.objects.filter(vehiculo__in=vehiculos_despacho(request.user)),
            pk=request.data.get("carga_id"),
        )
        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        try:
            cantidad = Decimal(str(request.data.get("cantidad")))
        except Exception as exc:
            raise ValidationError({"cantidad": "Indica una cantidad."}) from exc
        try:
            despachar(carga, punto, request.data.get("linea_id"), cantidad, request.user)
        except StockError as exc:
            raise ValidationError({"cantidad": exc.message}) from exc
        registrar_auditoria(
            usuario=request.user,
            modulo="DISTRIBUCION",
            accion="DESPACHO_PUNTO",
            detalle=f"Despacho de carga #{carga.id} hacia {punto.name} (cantidad {cantidad}).",
            referencia=f"CARGA-{carga.id}",
            origen="WEB",
        )
        return Response(
            self._dia(request.user, carga.vehiculo_id, carga.fecha.isoformat()),
            status=status.HTTP_201_CREATED,
        )


def vehiculos_retorno(user):
    queryset = Vehiculo.objects.filter(activo=True).select_related("vendedor")
    level = user.access_map().get("distribucion.retorno", "none")
    if level == "own" and not user.has_access("distribucion.retorno", "operate"):
        return queryset.filter(vendedor=user)
    if user.has_access("distribucion.retorno"):
        return queryset
    return queryset.none()


def _productos_danados_de_carga(carga, vendedor_nombre=None, ruta_nombre=None):
    from decimal import Decimal, InvalidOperation

    vendedor = carga.vehiculo.vendedor
    v_name = vendedor_nombre or ((vendedor.get_full_name().strip() or vendedor.username) if vendedor else "Sin asignar")
    ruta_eff = carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada
    ruta_label_map = {"olanchito": "Olanchito", "valle_arriba": "Valle Arriba"}
    r_name = ruta_nombre or ruta_label_map.get(ruta_eff, ruta_eff or "Sin ruta")
    fecha_str = carga.fecha.isoformat()

    items = []
    retorno = getattr(carga, "retorno", None)
    if retorno is not None:
        for rl in retorno.lineas.select_related("linea__producto").all():
            if rl.danado > 0:
                p = rl.linea.producto
                items.append(
                    {
                        "producto_id": p.id,
                        "codigo": p.codigo or "",
                        "producto": p.nombre,
                        "unidad": p.unidad,
                        "cantidad": f"{rl.danado:.3f}",
                        "vendedor": v_name,
                        "ruta": r_name,
                        "fecha": fecha_str,
                        "motivo": "Dañado / merma en retorno físico",
                    }
                )
    elif isinstance(carga.declaracion_regreso, dict):
        for d in carga.declaracion_regreso.get("danados") or []:
            if not isinstance(d, dict):
                continue
            try:
                qty = Decimal(str(d.get("cantidad") or 0))
            except (InvalidOperation, TypeError):
                qty = Decimal("0")
            if qty <= 0:
                continue
            items.append(
                {
                    "producto_id": d.get("producto_id"),
                    "codigo": d.get("codigo") or "",
                    "producto": d.get("producto") or d.get("nombre") or "Producto declarado",
                    "unidad": d.get("unidad") or "unidad",
                    "cantidad": f"{qty:.3f}",
                    "vendedor": v_name,
                    "ruta": r_name,
                    "fecha": fecha_str,
                    "motivo": (d.get("motivo") or "Declarado por vendedor al finalizar ruta").strip(),
                }
            )
    return items


def _linea_retorno(linea):
    from facturacion.services import en_camion

    despachado, vendido, pendiente = en_camion(linea)
    contado = getattr(linea, "retorno_linea", None)
    return {
        "id": linea.id,
        "producto_nombre": linea.producto.nombre,
        "unidad": linea.producto.unidad,
        "lote": linea.lote,
        "fecha_vencimiento": linea.fecha_vencimiento,
        "cantidad": linea.cantidad,
        "despachado": despachado,
        "vendido": vendido,
        "pendiente": pendiente,
        "regresado": None if contado is None else contado.regresado,
        "danado": None if contado is None else contado.danado,
    }


class RetornoListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.retorno")]

    def _dia(self, user, vehiculo_id, fecha):
        vehicles = vehiculos_retorno(user)
        payload = {
            "vehiculos": VehiculoSerializer(vehicles, many=True).data,
            "carga": None,
            "retorno": None,
        }
        if not vehiculo_id or not fecha:
            return payload
        vehicle = get_object_or_404(vehicles, pk=vehiculo_id)
        carga = (
            Carga.objects.filter(vehiculo=vehicle, fecha=fecha, retorno__isnull=True)
            .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
            .select_related("retorno")
            .prefetch_related("lineas__producto", "lineas__repartos", "lineas__retorno_linea")
            .order_by("-id")
            .first()
            or Carga.objects.filter(vehiculo=vehicle, fecha=fecha)
            .select_related("retorno")
            .prefetch_related("lineas__producto", "lineas__repartos", "lineas__retorno_linea")
            .order_by("-id")
            .first()
        )
        if carga is None:
            return payload
        payload["carga"] = {
            "id": carga.id,
            "vehiculo_nombre": carga.vehiculo.nombre,
            "fecha": carga.fecha,
            "estado": carga.estado,
            "ruta_autorizada": carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada,
            "modalidad_jornada": carga.modalidad_jornada,
            "regreso_declarado_en": carga.regreso_declarado_en.isoformat() if carga.regreso_declarado_en else None,
            "declaracion_regreso": carga.declaracion_regreso or None,
            "productos_danados": _productos_danados_de_carga(carga),
            "lineas": [_linea_retorno(linea) for linea in carga.lineas.all()],
        }
        retorno = getattr(carga, "retorno", None)
        if retorno is not None:
            payload["retorno"] = {"id": retorno.id, "nota": retorno.nota}
        return payload

    def get(self, request):
        return Response(self._dia(request.user, request.query_params.get("vehiculo"), request.query_params.get("fecha")))

    def post(self, request):
        if not request.user.has_access("distribucion.retorno", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        try:
            exigir_bodega_abierta("ingresar retornos de camiones a bodega")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        carga = get_object_or_404(
            Carga.objects.filter(vehiculo__in=vehiculos_retorno(request.user)),
            pk=request.data.get("carga_id"),
        )
        crudas = request.data.get("lineas")
        if not isinstance(crudas, list):
            raise ValidationError({"lineas": "Indica el conteo de cada línea."})
        conteo = {}
        for item in crudas:
            if not isinstance(item, dict):
                raise ValidationError({"lineas": "Indica el conteo de cada línea."})
            try:
                linea_id = int(item.get("linea_id"))
                conteo[linea_id] = Decimal(str(item.get("regresado")))
            except Exception as exc:
                raise ValidationError({"regresado": "Indica cuánto regresó en buen estado."}) from exc
        try:
            regresar(carga, conteo, request.user)
        except StockError as exc:
            raise ValidationError({"lineas": exc.message}) from exc
        return Response(
            self._dia(request.user, carga.vehiculo_id, carga.fecha.isoformat()),
            status=status.HTTP_201_CREATED,
        )


def _resumen_carga(carga):
    from facturacion.services import en_camion

    retorno = getattr(carga, "retorno", None)
    lineas_data = []
    total_cargado = Decimal("0")
    total_sobrante = Decimal("0")
    for l in carga.lineas.all():
        despachado, vendido, sobrante = en_camion(l)
        total_cargado += l.cantidad
        total_sobrante += sobrante
        lineas_data.append(
            {
                "id": l.id,
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "lote": l.lote,
                "cargado": f"{l.cantidad:.3f}",
                "despachado": f"{despachado:.3f}",
                "vendido": f"{vendido:.3f}",
                "sobrante": f"{sobrante:.3f}",
            }
        )
    if retorno is not None or carga.estado == "cerrada":
        estado_operativo = "completado"
        estado_label = "Descargado y cerrado"
    elif carga.estado == "pendiente_confirmacion_regreso":
        estado_operativo = "pendiente_confirmacion_regreso"
        estado_label = "Cierre automático · Pendiente confirmación de regreso y revisión de carga"
    elif carga.estado == "regreso_pendiente_chequeo":
        estado_operativo = "regreso_pendiente_chequeo"
        if isinstance(carga.declaracion_regreso, dict) and carga.declaracion_regreso.get("cerrado_por_gerencia"):
            estado_label = "Terminada por Gerencia · Pendiente chequeo recepción"
        else:
            estado_label = "Regreso declarado · Pendiente chequeo bodega"
    elif carga.chequeo_salida_aprobado or carga.estado == "en_ruta":
        estado_operativo = "en_ruta"
        estado_label = "En ruta"
    else:
        estado_operativo = "pendiente_salida"
        estado_label = "Pendiente chequeo antes de salir"

    vendedor = carga.vehiculo.vendedor
    ruta_eff = carga.ruta_autorizada or carga.vehiculo.ruta_predeterminada
    ruta_label_map = {"olanchito": "Olanchito", "valle_arriba": "Valle Arriba"}
    vendedor_nombre = (vendedor.get_full_name().strip() or vendedor.username) if vendedor else "Sin asignar"
    ruta_nombre = ruta_label_map.get(ruta_eff, ruta_eff or "Sin ruta")
    productos_danados = _productos_danados_de_carga(carga, vendedor_nombre=vendedor_nombre, ruta_nombre=ruta_nombre)
    regreso_por = getattr(carga, "regreso_declarado_por", None)
    return {
        "id": carga.id,
        "vehiculo_id": carga.vehiculo_id,
        "vehiculo_nombre": carga.vehiculo.nombre,
        "vehiculo_codigo": carga.vehiculo.codigo,
        "ruta": ruta_eff,
        "ruta_label": ruta_nombre,
        "modalidad_jornada": carga.modalidad_jornada,
        "modalidad_label": carga.get_modalidad_jornada_display(),
        "vendedor_nombre": vendedor_nombre,
        "fecha": carga.fecha.isoformat(),
        "nota": carga.nota,
        "estado": carga.estado,
        "estado_operativo": estado_operativo,
        "estado_label": estado_label,
        "chequeo_salida_aprobado": carga.chequeo_salida_aprobado,
        "chequeo_salida_en": carga.chequeo_salida_en.isoformat() if carga.chequeo_salida_en else None,
        "regreso_declarado_en": carga.regreso_declarado_en.isoformat() if carga.regreso_declarado_en else None,
        "regreso_declarado_por_nombre": (
            (regreso_por.get_full_name().strip() or regreso_por.username) if regreso_por else ""
        ),
        "declaracion_regreso": carga.declaracion_regreso or None,
        "productos_danados": productos_danados,
        "total_danado": f"{sum((Decimal(d['cantidad']) for d in productos_danados), Decimal('0.000')):.3f}",
        "tiene_retorno": retorno is not None,
        "retorno_en": retorno.creado_en.isoformat() if retorno is not None else None,
        "mantener_abierto_siguiente_dia": carga.mantener_abierto_siguiente_dia,
        "cierre_automatico": carga.cierre_automatico,
        "cierre_automatico_en": carga.cierre_automatico_en.isoformat() if carga.cierre_automatico_en else None,
        "lineas_count": len(lineas_data),
        "total_cargado": f"{total_cargado:.3f}",
        "total_sobrante": f"{total_sobrante:.3f}",
        "lineas": lineas_data,
        "creado_en": carga.creado_en.isoformat(),
    }


class ChequeosResumenView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .workflow import estado_unico_vehiculo

        user = request.user
        if not (
            user.has_access("distribucion.carga")
            or user.has_access("distribucion.despacho")
            or user.has_access("distribucion.retorno")
        ):
            raise PermissionDenied("No tienes permiso para ver chequeos de camiones.")

        from libros.cierre_automatico import asegurar_cierre_automatico_al_dia

        asegurar_cierre_automatico_al_dia(user)

        vehiculos = list(vehiculos_para(user))
        cargas_qs = (
            Carga.objects.filter(vehiculo__in=vehiculos)
            .select_related("vehiculo__vendedor", "retorno", "chequeo_salida_por", "regreso_declarado_por")
            .prefetch_related("lineas__producto", "lineas__repartos")
            .order_by("-fecha", "-id")
        )

        # Open loads (no retorno yet and not cerradas/canceladas)
        abiertas = [
            c
            for c in cargas_qs
            if getattr(c, "retorno", None) is None and c.estado not in {"cerrada", "cancelada"}
        ]
        pendiente_salida = [
            {**_resumen_carga(c), "origen_pendiente": "carga"}
            for c in abiertas
            if not c.chequeo_salida_aprobado
            and c.estado not in {"en_ruta", "regreso_pendiente_chequeo", "pendiente_confirmacion_regreso"}
        ]
        # Incluir solicitudes aprobadas por Gerencia pendientes de chequeo en Bodega (sin filtro de fecha)
        from .models import EstadoSolicitudCarga, SolicitudCarga

        cargas_en_pendiente = {item["id"] for item in pendiente_salida}
        solicitudes_pend_bodega = (
            SolicitudCarga.objects.filter(
                vehiculo__in=vehiculos,
                estado__in=[
                    EstadoSolicitudCarga.APROBADA,
                    EstadoSolicitudCarga.EN_PREPARACION,
                    EstadoSolicitudCarga.PENDIENTE_CHEQUEO_BODEGA,
                    EstadoSolicitudCarga.LISTA_PARA_SALIDA,
                ],
            )
            .select_related("vehiculo", "vendedor")
            .prefetch_related("lineas__producto")
            .order_by("-fecha_solicitada", "-id")
        )
        for sol in solicitudes_pend_bodega:
            if sol.carga_id and sol.carga_id in cargas_en_pendiente:
                continue
            lineas_sol = [
                {
                    "id": l.id,
                    "producto_nombre": l.producto.nombre,
                    "unidad": l.producto.unidad,
                    "lote": "",
                    "cantidad": f"{(l.cantidad_aprobada if l.cantidad_aprobada is not None else l.cantidad_solicitada):.3f}",
                    "despachado": "0.000",
                    "pendiente": f"{(l.cantidad_aprobada if l.cantidad_aprobada is not None else l.cantidad_solicitada):.3f}",
                }
                for l in sol.lineas.all()
            ]
            total_u = sum(
                (l.cantidad_aprobada if l.cantidad_aprobada is not None else l.cantidad_solicitada)
                for l in sol.lineas.all()
            )
            pendiente_salida.append(
                {
                    "id": sol.id,
                    "solicitud_id": sol.id,
                    "origen_pendiente": "solicitud",
                    "codigo": sol.codigo,
                    "vehiculo_id": sol.vehiculo_id,
                    "vehiculo_nombre": sol.vehiculo.nombre,
                    "vendedor_nombre": sol.vendedor.get_full_name().strip() or sol.vendedor.username,
                    "fecha": sol.fecha_solicitada.isoformat(),
                    "estado": sol.estado,
                    "estado_operativo": "pendiente_salida",
                    "estado_operativo_label": "Aprobada · Pendiente bodega",
                    "chequeo_salida_aprobado": False,
                    "total_unidades": f"{total_u:.3f}",
                    "lineas_count": len(lineas_sol),
                    "lineas": lineas_sol,
                    "ruta_autorizada": sol.ruta_aprobada or sol.ruta_solicitada,
                }
            )
        en_ruta = [
            _resumen_carga(c)
            for c in abiertas
            if c.estado not in {"regreso_pendiente_chequeo", "pendiente_confirmacion_regreso"}
            and (c.chequeo_salida_aprobado or c.estado == "en_ruta")
        ]
        # Regresos declarados por el vendedor o auto-cerrados pendientes de confirmación física de bodega
        pendiente_regreso = [
            _resumen_carga(c)
            for c in abiertas
            if c.estado in {"regreso_pendiente_chequeo", "pendiente_confirmacion_regreso"}
        ]
        pendiente_confirmacion_regreso = [
            item for item in pendiente_regreso if item["estado"] == "pendiente_confirmacion_regreso"
        ]

        ruta_label_map = {"olanchito": "Olanchito", "valle_arriba": "Valle Arriba"}
        ruta_db = {r.codigo: r.nombre for r in Ruta.objects.all()}
        ruta_label_map = {"olanchito": "Olanchito", "valle_arriba": "Valle Arriba", **ruta_db}
        flota = []
        alertas_detenidos = []
        for v in vehiculos:
            st = estado_unico_vehiculo(v)
            flota.append(
                {
                    "id": v.id,
                    "codigo": v.codigo,
                    "nombre": v.nombre,
                    "tipo": v.tipo,
                    "tipo_label": tipo_vehiculo_label(v.tipo),
                    "placa": v.placa,
                    "tiene_historial": vehiculo_tiene_historial(v),
                    "ruta_predeterminada": v.ruta_predeterminada,
                    "ruta_predeterminada_label": ruta_label_map.get(v.ruta_predeterminada, v.ruta_predeterminada or "Sin ruta"),
                    "ruta_autorizada": st["ruta_autorizada"],
                    "ruta_autorizada_label": ruta_label_map.get(st["ruta_autorizada"], st["ruta_autorizada"] or "Sin ruta"),
                    "modalidad_jornada": st["modalidad_jornada"],
                    "vendedor_id": v.vendedor_id,
                    "vendedor_nombre": (v.vendedor.get_full_name().strip() or v.vendedor.username) if v.vendedor else "Sin asignar",
                    "disponible": st["codigo"] == "disponible",
                    "en_mantenimiento": v.en_mantenimiento,
                    "motivo_mantenimiento": st.get("motivo_mantenimiento", ""),
                    "estado_flota": st["codigo"],
                    "estado_flota_label": st["etiqueta"],
                    "estado_color": st["color"],
                    "estado_desde": st.get("estado_desde"),
                    "horas_en_estado": st.get("horas_en_estado", 0.0),
                    "alerta_24h": st.get("alerta_24h", False),
                    "carga_activa_id": st["carga_id"],
                    "solicitud_activa_id": st["solicitud_id"],
                    "hora_salida": st["hora_salida"],
                    "hora_regreso": st["hora_regreso"],
                }
            )
            if st.get("alerta_24h") and not v.en_mantenimiento:
                alertas_detenidos.append(
                    {
                        "vehiculo_id": v.id,
                        "vehiculo_nombre": v.nombre,
                        "estado_flota": st["codigo"],
                        "estado_flota_label": st["etiqueta"],
                        "horas_en_estado": st.get("horas_en_estado", 0.0),
                        "estado_desde": st.get("estado_desde"),
                    }
                )

        # Filtered recent movements across ALL trucks & dates by default
        mov_qs = cargas_qs
        veh_filter = (request.query_params.get("vehiculo") or "").strip()
        desde = (request.query_params.get("desde") or "").strip()
        hasta = (request.query_params.get("hasta") or "").strip()
        estado_filter = (request.query_params.get("estado") or "").strip()
        if veh_filter.isdigit():
            mov_qs = mov_qs.filter(vehiculo_id=int(veh_filter))
        if desde:
            mov_qs = mov_qs.filter(fecha__gte=desde)
        if hasta:
            mov_qs = mov_qs.filter(fecha__lte=hasta)

        ultimos = [_resumen_carga(c) for c in mov_qs[:40]]
        if estado_filter:
            ultimos = [item for item in ultimos if item["estado_operativo"] == estado_filter]

        from django.contrib.auth import get_user_model

        User = get_user_model()
        vendedores_lista = [
            {"id": u.id, "nombre": u.get_full_name().strip() or u.username}
            for u in User.objects.filter(role__code="vendedor", is_active=True).order_by("first_name", "username")
        ]

        return Response(
            {
                "pendiente_salida": pendiente_salida,
                "en_ruta": en_ruta,
                "pendiente_regreso": pendiente_regreso,
                "pendiente_confirmacion_regreso": pendiente_confirmacion_regreso,
                "flota": flota,
                "alertas_vehiculos_detenidos": alertas_detenidos,
                "vendedores": vendedores_lista,
                "ultimos_movimientos": ultimos,
            }
        )


class AprobarChequeoSalidaView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga", "operate")]

    def post(self, request, carga_id):
        from django.db import transaction
        from django.utils import timezone
        from .models import EstadoCarga
        from .workflow import registrar_transicion

        with transaction.atomic():
            carga = get_object_or_404(
                Carga.objects.select_for_update()
                .filter(vehiculo__in=vehiculos_para(request.user))
                .select_related("vehiculo__vendedor", "retorno"),
                pk=carga_id,
            )
            if carga.vehiculo.en_mantenimiento:
                raise ValidationError({"detail": "Este vehículo está en mantenimiento y no puede salir a ruta."})
            if getattr(carga, "retorno", None) is not None:
                raise ValidationError({"detail": "Esta carga ya fue cerrada con retorno."})
            if not carga.lineas.exists():
                raise ValidationError({"detail": "No se puede aprobar salida de una carga sin productos."})

            estado_anterior = carga.estado
            carga.chequeo_salida_aprobado = True
            carga.chequeo_salida_por = request.user
            carga.chequeo_salida_en = timezone.now()
            carga.estado = EstadoCarga.EN_RUTA
            if not carga.ruta_autorizada:
                carga.ruta_autorizada = carga.vehiculo.ruta_predeterminada
            carga.save(
                update_fields=[
                    "chequeo_salida_aprobado",
                    "chequeo_salida_por",
                    "chequeo_salida_en",
                    "estado",
                    "ruta_autorizada",
                ]
            )
            registrar_transicion(
                entidad="carga",
                entidad_id=carga.id,
                estado_anterior=estado_anterior,
                estado_nuevo=EstadoCarga.EN_RUTA,
                usuario=request.user,
                origen="web",
                observaciones="Chequeo de salida aprobado por bodega.",
            )
        carga = Carga.objects.select_related("vehiculo__vendedor", "retorno", "regreso_declarado_por").prefetch_related("lineas__producto", "lineas__repartos").get(pk=carga.pk)
        return Response({"status": "aprobada", "carga": _resumen_carga(carga)})


class CargaDecidirSalidaView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, carga_id):
        from .workflow import WorkflowError, decidir_salida_carga

        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede aprobar o rechazar la salida de camiones.")
        carga = get_object_or_404(Carga.objects.select_related("vehiculo"), pk=carga_id)
        decision = (request.data.get("decision") or "").strip().lower()
        motivo = (request.data.get("motivo") or request.data.get("comentario") or "").strip()
        try:
            carga = decidir_salida_carga(
                carga=carga,
                decision=decision,
                usuario=request.user,
                motivo=motivo,
                modo_emergencia=bool(request.data.get("modo_emergencia")),
            )
        except WorkflowError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        return Response({"id": carga.id, "estado": carga.estado})


class VehiculoRestablecerView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from .workflow import estado_unico_vehiculo, restablecer_vehiculo_disponible

        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede restablecer un vehículo a Disponible.")
        vehiculo = get_object_or_404(Vehiculo, pk=pk)
        data = request.data if isinstance(request.data, dict) else {}
        motivo = (data.get("motivo") or "Cancelación operativa por Gerencia").strip()
        vehiculo = restablecer_vehiculo_disponible(vehiculo=vehiculo, usuario=request.user, motivo=motivo)
        return Response({"id": vehiculo.id, "estado": estado_unico_vehiculo(vehiculo)})


class VehiculoMantenimientoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from django.db import transaction
        from django.utils import timezone
        from .models import LiquidacionRuta, Retorno
        from .workflow import estado_unico_vehiculo, registrar_transicion

        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede cambiar el estado de mantenimiento de un vehículo.")
        data = request.data if isinstance(request.data, dict) else {}
        raw_mant = data.get("en_mantenimiento")
        if isinstance(raw_mant, bool):
            en_mant = raw_mant
        elif isinstance(raw_mant, str):
            en_mant = raw_mant.strip().lower() in {"1", "true", "si", "sí", "yes"}
        else:
            en_mant = bool(raw_mant)
        motivo = (data.get("motivo") or "").strip()[:240]
        with transaction.atomic():
            vehiculo = get_object_or_404(Vehiculo.objects.select_for_update(), pk=pk)
            vehiculo.en_mantenimiento = en_mant
            vehiculo.motivo_mantenimiento = motivo if en_mant else ""
            vehiculo.mantenimiento_desde = timezone.now() if en_mant else None
            vehiculo.save(update_fields=["en_mantenimiento", "motivo_mantenimiento", "mantenimiento_desde"])

            if not en_mant:
                # Si el camión ya fue descargado y chequeado (tiene Retorno), cerrar sus cargas abiertas
                # para que pase efectivamente a Disponible sin quedar trabado en estados intermedios.
                cargas_descargadas = list(
                    Carga.objects.select_for_update()
                    .filter(vehiculo=vehiculo, retorno__isnull=False)
                    .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
                )
                for carga in cargas_descargadas:
                    estado_ant = carga.estado or ""
                    carga.estado = EstadoCarga.CERRADA
                    carga.save(update_fields=["estado"])
                    LiquidacionRuta.objects.filter(carga=carga, estado="pendiente_aprobacion").update(
                        estado="aprobada",
                        autorizado_por=request.user,
                        autorizado_en=timezone.now(),
                        motivo_gerencia=motivo or "Liberado a Disponible por Gerencia",
                    )
                    registrar_transicion(
                        entidad="carga",
                        entidad_id=carga.id,
                        estado_anterior=estado_ant,
                        estado_nuevo=EstadoCarga.CERRADA,
                        usuario=request.user,
                        origen="web",
                        observaciones="Vehículo descargado y chequeado liberado a Disponible desde mantenimiento.",
                    )
        return Response(
            {
                "id": vehiculo.id,
                "en_mantenimiento": vehiculo.en_mantenimiento,
                "motivo_mantenimiento": vehiculo.motivo_mantenimiento,
                "estado": estado_unico_vehiculo(vehiculo),
            }
        )


def _es_gerencia(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia"))


def _serializar_ruta(ruta):
    vehiculos_asignados = list(
        Vehiculo.objects.filter(activo=True, ruta_predeterminada=ruta.codigo).values("id", "nombre")
    )
    tiene_historial = bool(
        vehiculos_asignados
        or Carga.objects.filter(ruta_autorizada=ruta.codigo).exists()
        or SolicitudCarga.objects.filter(Q(ruta_solicitada=ruta.codigo) | Q(ruta_aprobada=ruta.codigo)).exists()
    )
    return {
        "id": ruta.id,
        "codigo": ruta.codigo,
        "nombre": ruta.nombre,
        "descripcion": ruta.descripcion,
        "activa": ruta.activa,
        "vehiculos_asignados": vehiculos_asignados,
        "tiene_historial": tiene_historial,
    }


class RutaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        incluir_inactivas = request.query_params.get("incluir_inactivas") == "1"
        rutas = Ruta.objects.all() if incluir_inactivas else Ruta.objects.filter(activa=True)
        return Response([_serializar_ruta(r) for r in rutas.order_by("nombre")])

    def post(self, request):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede crear o administrar rutas.")
        nombre = (request.data.get("nombre") or "").strip()
        descripcion = (request.data.get("descripcion") or "").strip()[:200]
        if len(nombre) < 2:
            raise ValidationError({"nombre": "Indica el nombre de la ruta."})

        existente = Ruta.objects.filter(nombre__iexact=nombre).first()
        if existente:
            if existente.activa:
                raise ValidationError({"nombre": f"Ya existe una ruta activa llamada '{existente.nombre}'."})
            existente.activa = True
            if descripcion:
                existente.descripcion = descripcion
            existente.save(update_fields=["activa", "descripcion"])
            return Response(_serializar_ruta(existente), status=status.HTTP_201_CREATED)

        base_slug = slugify(nombre).replace("-", "_")[:28] or "ruta"
        codigo = base_slug
        idx = 2
        while Ruta.objects.filter(codigo=codigo).exists():
            codigo = f"{base_slug[:26]}_{idx}"
            idx += 1

        ruta = Ruta.objects.create(
            codigo=codigo,
            nombre=nombre[:80],
            descripcion=descripcion,
            activa=True,
        )
        return Response(_serializar_ruta(ruta), status=status.HTTP_201_CREATED)


class RutaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede editar rutas.")
        ruta = get_object_or_404(Ruta, pk=pk)
        if "nombre" in request.data:
            nombre = (request.data.get("nombre") or "").strip()[:80]
            if len(nombre) < 2:
                raise ValidationError({"nombre": "Indica el nombre de la ruta."})
            if Ruta.objects.filter(nombre__iexact=nombre).exclude(pk=ruta.pk).exists():
                raise ValidationError({"nombre": f"Ya existe otra ruta llamada '{nombre}'."})
            ruta.nombre = nombre
        if "descripcion" in request.data:
            ruta.descripcion = (request.data.get("descripcion") or "").strip()[:200]
        if "activa" in request.data:
            ruta.activa = bool(request.data.get("activa"))
        ruta.save()
        return Response(_serializar_ruta(ruta))

    def delete(self, request, pk):
        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede eliminar o desactivar rutas.")
        ruta = get_object_or_404(Ruta, pk=pk)
        info = _serializar_ruta(ruta)
        if info["tiene_historial"]:
            ruta.activa = False
            ruta.save(update_fields=["activa"])
            return Response(
                {
                    "action": "deactivated",
                    "detail": f"La ruta '{ruta.nombre}' tiene vehículos o historial asociado y fue desactivada.",
                }
            )
        nombre = ruta.nombre
        ruta.delete()
        return Response(
            {
                "action": "deleted",
                "detail": f"La ruta '{nombre}' fue eliminada definitivamente.",
            }
        )


class CargaMantenerAbiertoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, carga_id):
        if not (
            _es_gerencia(request.user)
            or request.user.has_access("distribucion.carga", "operate")
            or request.user.has_access("distribucion.retorno", "operate")
        ):
            raise PermissionDenied("No tienes permiso para configurar la excepción de cierre automático.")
        carga = get_object_or_404(cargas_para(request.user), pk=carga_id)
        if carga.estado in {"cerrada", "cancelada"}:
            raise ValidationError({"detail": "Esta carga ya está cerrada o cancelada."})
        mantener = bool(request.data.get("mantener_abierto_siguiente_dia", True))
        carga.mantener_abierto_siguiente_dia = mantener
        carga.save(update_fields=["mantener_abierto_siguiente_dia"])
        from .workflow import registrar_transicion
        from accounts.audit import registrar_auditoria

        obs = (
            "Excepción activada: mantener abierta al siguiente día (omitir cierre automático)."
            if mantener
            else "Excepción desactivada: sujeta a cierre automático de jornada."
        )
        registrar_transicion(
            entidad="carga",
            entidad_id=carga.id,
            estado_anterior=carga.estado,
            estado_nuevo=carga.estado,
            usuario=request.user,
            origen="web",
            observaciones=obs,
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="DISTRIBUCION",
            accion="CARGA_EXCEPCION_CIERRE_AUTO",
            detalle=f"{carga.vehiculo.nombre} ({carga.fecha:%Y-%m-%d}): {obs}",
            referencia=f"CARGA-{carga.id}",
            origen="WEB",
        )
        return Response(_resumen_carga(carga))


class MiRutaConfigView(APIView):
    permission_classes = [IsAuthenticated, require_access("facturacion.ruta")]

    def _target_user(self, request):
        raw_vid = request.query_params.get("vendedor_id") or (request.data.get("vendedor_id") if isinstance(request.data, dict) else None)
        if raw_vid and str(raw_vid).isdigit() and _es_gerencia(request.user):
            from django.contrib.auth import get_user_model
            return get_object_or_404(get_user_model(), pk=int(raw_vid))
        return request.user

    def _serialize(self, user):
        from .models import ConfiguracionRutaVendedor
        from .ruta_analytics import normalizar_dias_ventana, obtener_zonas_activas

        cfg = ConfiguracionRutaVendedor.objects.filter(vendedor=user).first()
        zonas = obtener_zonas_activas()
        rutas = [{"code": r.codigo, "name": r.nombre} for r in Ruta.objects.filter(activa=True).order_by("nombre")]
        return {
            "vendedor_id": user.id,
            "zona_codigo": cfg.zona_codigo if cfg else "",
            "ruta_codigo": cfg.ruta_codigo if cfg else "",
            "dias_ventana": normalizar_dias_ventana(cfg.dias_ventana if cfg else 45),
            "actualizado_en": cfg.actualizado_en.isoformat() if cfg else None,
            "zonas": zonas,
            "rutas": rutas,
        }

    def get(self, request):
        user = self._target_user(request)
        return Response(self._serialize(user))

    def put(self, request):
        return self._save(request)

    def patch(self, request):
        return self._save(request)

    def _save(self, request):
        from .models import ConfiguracionRutaVendedor
        from .ruta_analytics import normalizar_dias_ventana, obtener_zonas_activas

        user = self._target_user(request)
        zona_codigo = (request.data.get("zona_codigo") or "").strip()
        ruta_codigo = (request.data.get("ruta_codigo") or "").strip()
        dias_ventana = normalizar_dias_ventana(request.data.get("dias_ventana"), default=45)

        zonas_validas = {z["code"] for z in obtener_zonas_activas()}
        if zona_codigo and zona_codigo not in zonas_validas:
            raise ValidationError({"zona_codigo": "Zona no válida o inactiva."})

        cfg, _ = ConfiguracionRutaVendedor.objects.get_or_create(vendedor=user)
        cfg.zona_codigo = zona_codigo
        cfg.ruta_codigo = ruta_codigo
        cfg.dias_ventana = dias_ventana
        cfg.save()
        return Response(self._serialize(user))


class RutaAnalisisHistorialView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        access_map = request.user.access_map()
        has_global_report = (
            access_map.get("reportes.operacion") in ("view", "operate", "full")
            or access_map.get("reportes.finanzas") in ("view", "operate", "full")
        )
        if not (_es_gerencia(request.user) or has_global_report):
            raise PermissionDenied("No tienes permiso para ver el análisis de rutas.")

        from datetime import date as date_cls
        from django.contrib.auth import get_user_model
        from .ruta_analytics import analizar_historial_rutas, obtener_zonas_activas

        zona = (request.query_params.get("zona") or "").strip()
        raw_vend = (request.query_params.get("vendedor_id") or "").strip()
        vendedor_id = int(raw_vend) if raw_vend.isdigit() else None

        def _parse_date(val):
            if not val:
                return None
            try:
                return date_cls.fromisoformat(val.strip())
            except ValueError:
                return None

        fecha_desde = _parse_date(request.query_params.get("fecha_desde"))
        fecha_hasta = _parse_date(request.query_params.get("fecha_hasta"))
        try:
            limit = max(1, min(100, int(request.query_params.get("limit") or 30)))
        except ValueError:
            limit = 30

        jornadas = analizar_historial_rutas(
            zona=zona,
            vendedor_id=vendedor_id,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            limit=limit,
        )

        User = get_user_model()
        vendedores = [
            {
                "id": u.id,
                "nombre": u.get_full_name().strip() or u.username,
            }
            for u in User.objects.filter(role__code="vendedor", is_active=True).order_by("first_name", "username")
        ]

        total_jornadas = len(jornadas)
        con_desviaciones = sum(1 for j in jornadas if j["es_diferente"])
        total_hallazgos = sum(len(j["hallazgos"]) for j in jornadas)

        return Response(
            {
                "zonas": obtener_zonas_activas(),
                "vendedores": vendedores,
                "resumen_global": {
                    "total_jornadas": total_jornadas,
                    "jornadas_con_desviaciones": con_desviaciones,
                    "total_hallazgos": total_hallazgos,
                },
                "jornadas": jornadas,
            }
        )
