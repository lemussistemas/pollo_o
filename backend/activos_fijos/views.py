from decimal import Decimal

from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsGerenciaOnly
from bodega.models import Compra
from libros.models import CuentaContable
from libros.motor_contable import ZERO, _d2, seed_catalogo_y_reglas

from .models import (
    ActivoFijo,
    BajaActivoFijo,
    CategoriaActivo,
    DepreciacionMensual,
    EstadoActivoFijo,
    EstadoBajaActivo,
)
from .serializers import (
    ActivoFijoSerializer,
    BajaActivoFijoSerializer,
    CategoriaActivoSerializer,
    DepreciacionMensualSerializer,
)
from .services import (
    aprobar_baja_activo,
    ejecutar_depreciacion_mensual,
    solicitar_baja_activo,
)


def _es_finanzas_o_gerencia(user) -> bool:
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.is_superuser:
        return True
    role_code = getattr(getattr(user, "role", None), "code", "")
    return role_code in ("admin", "gerencia", "contador") or user.has_access("contabilidad.libros")


class IsFinanzasOrGerencia(IsAuthenticated):
    message = "Solo Gerencia o Contabilidad pueden acceder al módulo de Activos Fijos."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and _es_finanzas_o_gerencia(request.user)


class ResumenActivosFijosView(APIView):
    permission_classes = [IsFinanzasOrGerencia]

    def get(self, request):
        seed_catalogo_y_reglas()
        activos_qs = ActivoFijo.objects.all()
        vigentes_qs = activos_qs.filter(estado=EstadoActivoFijo.ACTIVO)

        totales = vigentes_qs.aggregate(
            costo_total=Sum("costo_adquisicion"),
            dep_acum_total=Sum("depreciacion_acumulada"),
            valor_libros_total=Sum("valor_en_libros"),
        )

        cuentas = list(
            CuentaContable.objects.filter(activo=True, es_movimiento=True)
            .order_by("codigo")
            .values("id", "codigo", "nombre", "tipo", "naturaleza")
        )

        compras = list(
            Compra.objects.select_related("proveedor")
            .order_by("-fecha", "-id")[:50]
            .values("id", "codigo", "numero_factura", "fecha", "total", "proveedor__nombre")
        )

        return Response(
            {
                "kpis": {
                    "activos_vigentes": vigentes_qs.count(),
                    "activos_baja_o_vendidos": activos_qs.exclude(
                        estado=EstadoActivoFijo.ACTIVO
                    ).count(),
                    "categorias_activas": CategoriaActivo.objects.filter(activo=True).count(),
                    "bajas_pendientes": BajaActivoFijo.objects.filter(
                        estado=EstadoBajaActivo.PENDIENTE
                    ).count(),
                    "costo_total": f"{_d2(totales['costo_total'] or ZERO):.2f}",
                    "depreciacion_acumulada_total": f"{_d2(totales['dep_acum_total'] or ZERO):.2f}",
                    "valor_libros_total": f"{_d2(totales['valor_libros_total'] or ZERO):.2f}",
                },
                "cuentas_contables": cuentas,
                "compras_recientes": compras,
            }
        )


class CategoriaActivoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsFinanzasOrGerencia]
    serializer_class = CategoriaActivoSerializer
    queryset = CategoriaActivo.objects.select_related(
        "cuenta_activo", "cuenta_depreciacion_acumulada", "cuenta_gasto_depreciacion"
    ).all()


class CategoriaActivoDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsFinanzasOrGerencia]
    serializer_class = CategoriaActivoSerializer
    queryset = CategoriaActivo.objects.select_related(
        "cuenta_activo", "cuenta_depreciacion_acumulada", "cuenta_gasto_depreciacion"
    ).all()


class ActivoFijoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsFinanzasOrGerencia]
    serializer_class = ActivoFijoSerializer

    def get_queryset(self):
        qs = ActivoFijo.objects.select_related(
            "categoria", "compra_origen", "creado_por"
        ).all()
        estado = (self.request.query_params.get("estado") or "").strip()
        categoria = (self.request.query_params.get("categoria") or "").strip()
        q = (self.request.query_params.get("q") or "").strip()

        if estado:
            qs = qs.filter(estado=estado)
        if categoria:
            qs = qs.filter(categoria_id=categoria)
        if q:
            qs = qs.filter(
                Q(codigo__icontains=q)
                | Q(nombre__icontains=q)
                | Q(ubicacion__icontains=q)
                | Q(responsable__icontains=q)
            )
        return qs

    def perform_create(self, serializer):
        serializer.save(creado_por=self.request.user)


class ActivoFijoDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsFinanzasOrGerencia]
    serializer_class = ActivoFijoSerializer
    queryset = ActivoFijo.objects.select_related("categoria", "compra_origen", "creado_por").all()

    def retrieve(self, request, *args, **kwargs):
        activo = self.get_object()
        data = self.get_serializer(activo).data
        depreciaciones = DepreciacionMensualSerializer(
            activo.depreciaciones.select_related("partida_contable", "ejecutado_por").all(),
            many=True,
        ).data
        bajas = BajaActivoFijoSerializer(
            activo.bajas.select_related("partida_contable", "solicitado_por", "aprobado_por").all(),
            many=True,
        ).data
        data["historial_depreciaciones"] = depreciaciones
        data["bajas"] = bajas
        return Response(data)


class DepreciacionMensualListView(generics.ListAPIView):
    permission_classes = [IsFinanzasOrGerencia]
    serializer_class = DepreciacionMensualSerializer

    def get_queryset(self):
        qs = DepreciacionMensual.objects.select_related(
            "activo", "activo__categoria", "partida_contable", "ejecutado_por"
        ).all()
        anio = (self.request.query_params.get("anio") or "").strip()
        mes = (self.request.query_params.get("mes") or "").strip()
        activo_id = (self.request.query_params.get("activo") or "").strip()
        if anio:
            qs = qs.filter(anio=anio)
        if mes:
            qs = qs.filter(mes=mes)
        if activo_id:
            qs = qs.filter(activo_id=activo_id)
        return qs


class EjecutarDepreciacionMensualView(APIView):
    permission_classes = [IsFinanzasOrGerencia]

    def post(self, request):
        hoy = timezone.localdate()
        raw_anio = request.data.get("anio")
        raw_mes = request.data.get("mes")
        try:
            anio = int(raw_anio) if raw_anio not in (None, "") else hoy.year
            mes = int(raw_mes) if raw_mes not in (None, "") else hoy.month
        except (TypeError, ValueError) as exc:
            raise ValidationError({"periodo": "Año y mes deben ser numéricos."}) from exc

        resumen = ejecutar_depreciacion_mensual(anio=anio, mes=mes, usuario=request.user)
        return Response(resumen, status=status.HTTP_200_OK)


class BajaActivoFijoListCreateView(APIView):
    permission_classes = [IsFinanzasOrGerencia]

    def get(self, request):
        qs = BajaActivoFijo.objects.select_related(
            "activo", "partida_contable", "solicitado_por", "aprobado_por"
        ).all()
        estado = (request.query_params.get("estado") or "").strip()
        activo_id = (request.query_params.get("activo") or "").strip()
        if estado:
            qs = qs.filter(estado=estado)
        if activo_id:
            qs = qs.filter(activo_id=activo_id)
        return Response(BajaActivoFijoSerializer(qs, many=True).data)

    def post(self, request):
        activo_id = request.data.get("activo")
        if not activo_id:
            raise ValidationError({"activo": "Debe seleccionar un activo fijo."})
        activo = get_object_or_404(ActivoFijo, pk=activo_id)

        fecha_raw = request.data.get("fecha")
        if fecha_raw:
            from datetime import date

            try:
                fecha = date.fromisoformat(str(fecha_raw)[:10])
            except ValueError as exc:
                raise ValidationError({"fecha": "Fecha inválida. Use formato YYYY-MM-DD."}) from exc
        else:
            fecha = timezone.localdate()

        baja = solicitar_baja_activo(
            activo=activo,
            fecha=fecha,
            motivo=request.data.get("motivo", ""),
            valor_venta=request.data.get("valor_venta"),
            usuario=request.user,
        )
        return Response(BajaActivoFijoSerializer(baja).data, status=status.HTTP_201_CREATED)


class BajaActivoAprobarView(APIView):
    permission_classes = [IsGerenciaOnly]

    def post(self, request, pk):
        baja = get_object_or_404(BajaActivoFijo, pk=pk)
        baja_aprobada = aprobar_baja_activo(
            baja=baja,
            usuario=request.user,
            modo_emergencia=bool(request.data.get("modo_emergencia", False)),
            motivo_emergencia=str(request.data.get("motivo_emergencia", "") or ""),
        )
        return Response(BajaActivoFijoSerializer(baja_aprobada).data, status=status.HTTP_200_OK)


class BajaActivoRechazarView(APIView):
    permission_classes = [IsGerenciaOnly]

    def post(self, request, pk):
        baja = get_object_or_404(BajaActivoFijo, pk=pk)
        if baja.estado != EstadoBajaActivo.PENDIENTE:
            raise ValidationError({"estado": "Solo se pueden rechazar bajas pendientes."})
        baja.estado = EstadoBajaActivo.RECHAZADA
        baja.aprobado_por = request.user
        baja.aprobado_en = timezone.now()
        baja.save(update_fields=["estado", "aprobado_por", "aprobado_en", "actualizado_en"])
        return Response(BajaActivoFijoSerializer(baja).data, status=status.HTTP_200_OK)
