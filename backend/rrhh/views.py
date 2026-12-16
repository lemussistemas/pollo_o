from datetime import date
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsGerenciaOnly

from .models import ConfiguracionRRHH, Empleado, EstadoVacacion, Vacacion
from .serializers import (
    ConfiguracionRRHHSerializer,
    EmpleadoSerializer,
    VacacionSerializer,
)


def obtener_dashboard_rrhh(fecha_referencia: date | None = None) -> dict:
    """Genera el resumen ejecutivo, provisiones y alertas automáticas para Gerencia."""
    hoy = fecha_referencia or timezone.localdate()
    config = ConfiguracionRRHH.get_solo()

    empleados = list(Empleado.objects.prefetch_related("vacaciones").all())
    activos = [e for e in empleados if e.activo]
    inactivos_count = len(empleados) - len(activos)

    planilla_mensual = Decimal("0.00")
    provision_cesantia_total = Decimal("0.00")
    aniversarios_laborales = []

    for emp in activos:
        planilla_mensual += Decimal(emp.sueldo_base)
        cesantia = emp.get_cesantia(tope_meses=config.tope_cesantia_meses, fecha_referencia=hoy)
        provision_cesantia_total += cesantia["monto_estimado"]

        aniv = emp.get_proximo_aniversario(hoy)
        if aniv["dias_restantes"] <= config.dias_recordatorio_aniversario:
            aniversarios_laborales.append(
                {
                    "empleado_id": emp.id,
                    "nombre_completo": emp.nombre_completo,
                    "puesto": emp.puesto,
                    "fecha_ingreso": emp.fecha_ingreso.isoformat(),
                    "fecha_aniversario": aniv["fecha_aniversario"].isoformat(),
                    "dias_restantes": aniv["dias_restantes"],
                    "anios_que_cumple": aniv["anios_que_cumple"],
                    "es_hoy": aniv["es_hoy"],
                    "mensaje": (
                        f"Cumple {aniv['anios_que_cumple']} año(s) hoy — actualizar provisión de cesantía y vacaciones."
                        if aniv["es_hoy"]
                        else f"Cumple {aniv['anios_que_cumple']} año(s) en {aniv['dias_restantes']} día(s) — revisar provisión de cesantía y vacaciones."
                    ),
                }
            )

    aniversarios_laborales.sort(key=lambda item: (item["dias_restantes"], item["nombre_completo"]))

    vacaciones_activas = (
        Vacacion.objects.select_related("empleado")
        .filter(empleado__activo=True)
        .exclude(estado=EstadoVacacion.CANCELADA)
    )

    en_vacaciones_ahora = []
    proximas_vacaciones = []

    for vac in vacaciones_activas:
        if vac.fecha_inicio <= hoy <= vac.fecha_fin:
            dias_restantes_retorno = (vac.fecha_fin - hoy).days + 1
            en_vacaciones_ahora.append(
                {
                    "vacacion_id": vac.id,
                    "empleado_id": vac.empleado_id,
                    "nombre_completo": vac.empleado.nombre_completo,
                    "puesto": vac.empleado.puesto,
                    "fecha_inicio": vac.fecha_inicio.isoformat(),
                    "fecha_fin": vac.fecha_fin.isoformat(),
                    "dias_tomados": vac.dias_tomados,
                    "dias_para_retorno": dias_restantes_retorno,
                }
            )
        elif vac.fecha_inicio > hoy:
            dias_para_salir = (vac.fecha_inicio - hoy).days
            if dias_para_salir <= config.dias_alerta_vacaciones_anticipada:
                urgencia = (
                    "urgente_3_dias"
                    if dias_para_salir <= config.dias_alerta_vacaciones_urgente
                    else "anticipada_15_dias"
                )
                proximas_vacaciones.append(
                    {
                        "vacacion_id": vac.id,
                        "empleado_id": vac.empleado_id,
                        "nombre_completo": vac.empleado.nombre_completo,
                        "puesto": vac.empleado.puesto,
                        "fecha_inicio": vac.fecha_inicio.isoformat(),
                        "fecha_fin": vac.fecha_fin.isoformat(),
                        "dias_tomados": vac.dias_tomados,
                        "dias_para_salir": dias_para_salir,
                        "urgencia": urgencia,
                        "mensaje": (
                            f"Sale de vacaciones en {dias_para_salir} día(s) (alerta urgente)."
                            if urgencia == "urgente_3_dias"
                            else f"Sale de vacaciones en {dias_para_salir} días."
                        ),
                    }
                )

    proximas_vacaciones.sort(key=lambda item: (item["dias_para_salir"], item["nombre_completo"]))
    en_vacaciones_ahora.sort(key=lambda item: (item["fecha_fin"], item["nombre_completo"]))

    return {
        "fecha_referencia": hoy.isoformat(),
        "resumen": {
            "total_empleados": len(empleados),
            "empleados_activos": len(activos),
            "empleados_inactivos": inactivos_count,
            "planilla_mensual": str(planilla_mensual.quantize(Decimal("0.01"))),
            "provision_cesantia_total": str(provision_cesantia_total.quantize(Decimal("0.01"))),
            "provision_cesantia_etiqueta": "Cálculo referencial",
            "en_vacaciones_ahora_count": len(en_vacaciones_ahora),
            "proximos_vacaciones_count": len(proximas_vacaciones),
            "aniversarios_proximos_count": len(aniversarios_laborales),
        },
        "alertas": {
            "en_vacaciones_ahora": en_vacaciones_ahora,
            "proximas_vacaciones": proximas_vacaciones,
            "aniversarios_laborales": aniversarios_laborales,
        },
        "configuracion": ConfiguracionRRHHSerializer(config).data,
    }


class EmpleadoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = EmpleadoSerializer

    def get_queryset(self):
        qs = Empleado.objects.prefetch_related("vacaciones").all()
        activo = self.request.query_params.get("activo")
        if activo in ("true", "1"):
            qs = qs.filter(activo=True)
        elif activo in ("false", "0"):
            qs = qs.filter(activo=False)

        q = (self.request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(nombre_completo__icontains=q)
                | Q(identidad__icontains=q)
                | Q(puesto__icontains=q)
            )
        return qs

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["tope_cesantia_meses"] = ConfiguracionRRHH.get_solo().tope_cesantia_meses
        return ctx


class EmpleadoDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = EmpleadoSerializer
    queryset = Empleado.objects.prefetch_related("vacaciones").all()

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["tope_cesantia_meses"] = ConfiguracionRRHH.get_solo().tope_cesantia_meses
        return ctx


class VacacionListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = VacacionSerializer

    def get_queryset(self):
        qs = Vacacion.objects.select_related("empleado").all()
        empleado_id = self.request.query_params.get("empleado")
        if empleado_id:
            qs = qs.filter(empleado_id=empleado_id)
        estado = self.request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)
        anio = self.request.query_params.get("anio")
        if anio and anio.isdigit():
            qs = qs.filter(periodo_anio=int(anio))
        return qs


class VacacionDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = VacacionSerializer
    queryset = Vacacion.objects.select_related("empleado").all()


class DashboardRRHHView(APIView):
    permission_classes = [IsGerenciaOnly]

    def get(self, request):
        return Response(obtener_dashboard_rrhh())


class ConfiguracionRRHHView(APIView):
    permission_classes = [IsGerenciaOnly]

    def get(self, request):
        config = ConfiguracionRRHH.get_solo()
        return Response(ConfiguracionRRHHSerializer(config).data)

    def patch(self, request):
        config = ConfiguracionRRHH.get_solo()
        serializer = ConfiguracionRRHHSerializer(config, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
