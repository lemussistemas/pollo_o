from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .rentabilidad import calcular_rentabilidad_completa


def _role_code(user) -> str:
    return getattr(getattr(user, "role", None), "code", "") or ""


def _check_rentabilidad_permission(user):
    if (
        user.is_superuser
        or _role_code(user) in ("admin", "gerencia", "contador")
        or user.has_access("reportes.finanzas", "view")
        or user.has_access("contabilidad.libros", "view")
    ):
        return
    raise PermissionDenied("No tienes permiso para consultar el motor de rentabilidad.")


class RentabilidadResumenView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _check_rentabilidad_permission(request.user)
        return Response(calcular_rentabilidad_completa(request.query_params))


class RentabilidadPorProductoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _check_rentabilidad_permission(request.user)
        data = calcular_rentabilidad_completa(request.query_params)
        return Response(
            {
                "filtros_aplicados": data["filtros_aplicados"],
                "kpis": data["kpis"],
                "resultados": data["por_producto"],
            }
        )


class RentabilidadPorClienteView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _check_rentabilidad_permission(request.user)
        data = calcular_rentabilidad_completa(request.query_params)
        return Response(
            {
                "filtros_aplicados": data["filtros_aplicados"],
                "kpis": data["kpis"],
                "resultados": data["por_cliente"],
            }
        )


class RentabilidadPorRutaView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _check_rentabilidad_permission(request.user)
        data = calcular_rentabilidad_completa(request.query_params)
        return Response(
            {
                "filtros_aplicados": data["filtros_aplicados"],
                "kpis": data["kpis"],
                "resultados": data["por_ruta"],
                "gastos_directos_detalle": data["gastos_directos_detalle"],
            }
        )


class RentabilidadPorPuntoVentaView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _check_rentabilidad_permission(request.user)
        data = calcular_rentabilidad_completa(request.query_params)
        return Response(
            {
                "filtros_aplicados": data["filtros_aplicados"],
                "kpis": data["kpis"],
                "resultados": data["por_punto_venta"],
            }
        )


class RentabilidadImpactoMermasView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _check_rentabilidad_permission(request.user)
        data = calcular_rentabilidad_completa(request.query_params)
        return Response(
            {
                "filtros_aplicados": data["filtros_aplicados"],
                "kpis": data["kpis"],
                "impacto_mermas": data["impacto_mermas"],
            }
        )
