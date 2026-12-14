from decimal import Decimal

from django.db.models import Q, Sum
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

from .models import Carga, EstadoCarga, Ruta, SolicitudCarga, Vehiculo
from .serializers import CargaSerializer, CargaWriteSerializer, LineaWriteSerializer, VehiculoAssignSerializer, VehiculoSerializer
from .services import agregar_linea, despachar, regresar


def puede_operar(user):
    return user.has_access("distribucion.carga", "operate")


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
        payload = {"vehiculos": vehicles}
        if puede_operar(request.user):
            from django.contrib.auth import get_user_model

            User = get_user_model()
            payload["vendedores"] = [
                {"id": seller.id, "full_name": seller.get_full_name().strip() or seller.username}
                for seller in User.objects.filter(role__code="vendedor", is_active=True).order_by("first_name", "username")
            ]
        return Response(payload)


class VehiculoDetailView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga", "operate")]

    def patch(self, request, pk):
        vehicle = get_object_or_404(vehiculos_para(request.user), pk=pk)
        write = VehiculoAssignSerializer(vehicle, data=request.data, partial=True)
        write.is_valid(raise_exception=True)
        write.save()
        vehicle = vehiculos_para(request.user).get(pk=vehicle.pk)
        return Response(VehiculoSerializer(vehicle).data)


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
                    "tipo_label": v.get_tipo_display(),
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
            carga = decidir_salida_carga(carga=carga, decision=decision, usuario=request.user, motivo=motivo)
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
        motivo = (request.data.get("motivo") or "Cancelación operativa por Gerencia").strip()
        vehiculo = restablecer_vehiculo_disponible(vehiculo=vehiculo, usuario=request.user, motivo=motivo)
        return Response({"id": vehiculo.id, "estado": estado_unico_vehiculo(vehiculo)})


class VehiculoMantenimientoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from django.db import transaction
        from django.utils import timezone
        from .workflow import estado_unico_vehiculo

        if not _es_gerencia(request.user):
            raise PermissionDenied("Solo Gerencia puede cambiar el estado de mantenimiento de un vehículo.")
        en_mant = bool(request.data.get("en_mantenimiento"))
        motivo = (request.data.get("motivo") or "").strip()[:240]
        with transaction.atomic():
            vehiculo = get_object_or_404(Vehiculo.objects.select_for_update(), pk=pk)
            vehiculo.en_mantenimiento = en_mant
            vehiculo.motivo_mantenimiento = motivo if en_mant else ""
            vehiculo.mantenimiento_desde = timezone.now() if en_mant else None
            vehiculo.save(update_fields=["en_mantenimiento", "motivo_mantenimiento", "mantenimiento_desde"])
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
