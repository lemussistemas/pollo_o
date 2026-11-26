from decimal import Decimal

from django.db.models import Sum
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access
from bodega.services import StockError
from clientes.models import PuntoVenta

from .models import Carga, Vehiculo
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
    return Carga.objects.filter(vehiculo__in=vehiculos_para(user)).select_related("vehiculo").prefetch_related("lineas__producto")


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
        carga, created = Carga.objects.get_or_create(
            vehiculo=vehicle,
            fecha=write.validated_data["fecha"],
            defaults={"nota": write.validated_data.get("nota", ""), "creado_por": request.user},
        )
        carga = cargas_para(request.user).get(pk=carga.pk)
        return Response(CargaSerializer(carga).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class CargaLineaCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("distribucion.carga", "operate")]

    def post(self, request, carga_id):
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
            Carga.objects.filter(vehiculo=vehicle, fecha=fecha)
            .prefetch_related("lineas__producto", "lineas__repartos", "despachos__punto", "despachos__lineas__linea__producto")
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
            Carga.objects.filter(vehiculo=vehicle, fecha=fecha)
            .select_related("retorno")
            .prefetch_related("lineas__producto", "lineas__repartos", "lineas__retorno_linea")
            .first()
        )
        if carga is None:
            return payload
        payload["carga"] = {
            "id": carga.id,
            "vehiculo_nombre": carga.vehiculo.nombre,
            "fecha": carga.fecha,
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
