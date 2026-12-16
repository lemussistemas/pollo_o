from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsGerenciaOnly, validar_no_auto_aprobacion
from libros.motor_contable import contabilizar_planilla

from .models import (
    ConfiguracionRRHH,
    Empleado,
    EstadoPlanilla,
    EstadoVacacion,
    NovedadPlanilla,
    Planilla,
    TipoPlanilla,
    Vacacion,
)
from .serializers import (
    ConfiguracionRRHHSerializer,
    EmpleadoSerializer,
    NovedadPlanillaSerializer,
    PlanillaDetailSerializer,
    PlanillaListSerializer,
    VacacionSerializer,
)
from .services import calcular_prestacion_anual, calcular_preview_planilla, generar_planilla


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


class NovedadPlanillaListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = NovedadPlanillaSerializer

    def get_queryset(self):
        qs = NovedadPlanilla.objects.select_related("empleado", "planilla").all()
        empleado_id = self.request.query_params.get("empleado")
        if empleado_id:
            qs = qs.filter(empleado_id=empleado_id)
        periodo = (self.request.query_params.get("periodo") or "").strip()
        if periodo:
            qs = qs.filter(periodo=periodo)
        tipo = (self.request.query_params.get("tipo") or "").strip()
        if tipo:
            qs = qs.filter(tipo=tipo)
        pendiente = self.request.query_params.get("pendiente")
        if pendiente in ("true", "1"):
            qs = qs.filter(planilla__isnull=True)
        elif pendiente in ("false", "0"):
            qs = qs.filter(planilla__isnull=False)
        return qs

    def perform_create(self, serializer):
        serializer.save(creado_por=self.request.user)


class NovedadPlanillaDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = NovedadPlanillaSerializer
    queryset = NovedadPlanilla.objects.select_related("empleado", "planilla").all()

    def _check_editable(self, instance: NovedadPlanilla):
        if instance.planilla_id is not None:
            raise ValidationError(
                {"detail": f"Esta novedad ya está aplicada en la planilla {instance.planilla.codigo} y no puede modificarse."}
            )

    def perform_update(self, serializer):
        self._check_editable(self.get_object())
        serializer.save()

    def perform_destroy(self, instance):
        self._check_editable(instance)
        instance.delete()


def _parse_planilla_params(data) -> tuple[str, date, date, list[int] | None]:
    tipo = (data.get("tipo") or TipoPlanilla.QUINCENAL).strip()
    if tipo not in TipoPlanilla.values:
        raise ValidationError({"tipo": "Tipo de planilla inválido."})
    try:
        fecha_inicio = date.fromisoformat(str(data.get("fecha_inicio")))
        fecha_fin = date.fromisoformat(str(data.get("fecha_fin")))
    except (TypeError, ValueError) as exc:
        raise ValidationError({"fecha_inicio": "Indica fechas válidas en formato YYYY-MM-DD."}) from exc
    if fecha_fin < fecha_inicio:
        raise ValidationError({"fecha_fin": "La fecha de fin no puede ser anterior a la fecha de inicio."})
    empleados_ids = data.get("empleados_ids") or None
    if isinstance(empleados_ids, list):
        empleados_ids = [int(x) for x in empleados_ids if str(x).isdigit()]
    else:
        empleados_ids = None
    return tipo, fecha_inicio, fecha_fin, empleados_ids


class PlanillaListView(generics.ListAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = PlanillaListSerializer

    def get_queryset(self):
        qs = Planilla.objects.select_related(
            "creado_por", "aprobado_por", "pagado_por", "partida_contable"
        ).prefetch_related("detalles")
        tipo = self.request.query_params.get("tipo")
        if tipo:
            qs = qs.filter(tipo=tipo)
        estado = self.request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)
        return qs


class PlanillaPreviewView(APIView):
    permission_classes = [IsGerenciaOnly]

    def post(self, request):
        tipo, fecha_inicio, fecha_fin, empleados_ids = _parse_planilla_params(request.data)
        preview = calcular_preview_planilla(tipo, fecha_inicio, fecha_fin, empleados_ids=empleados_ids)
        return Response(preview)


class PlanillaGenerarView(APIView):
    permission_classes = [IsGerenciaOnly]

    def post(self, request):
        tipo, fecha_inicio, fecha_fin, empleados_ids = _parse_planilla_params(request.data)
        descripcion = (request.data.get("descripcion") or "").strip()
        try:
            planilla = generar_planilla(
                tipo=tipo,
                fecha_inicio=fecha_inicio,
                fecha_fin=fecha_fin,
                usuario=request.user,
                descripcion=descripcion,
                empleados_ids=empleados_ids,
            )
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(PlanillaDetailSerializer(planilla).data, status=status.HTTP_201_CREATED)


class PlanillaDetailView(generics.RetrieveDestroyAPIView):
    permission_classes = [IsGerenciaOnly]
    serializer_class = PlanillaDetailSerializer
    queryset = Planilla.objects.select_related(
        "creado_por", "aprobado_por", "pagado_por", "partida_contable"
    ).prefetch_related("detalles__empleado")

    def perform_destroy(self, instance: Planilla):
        if instance.estado != EstadoPlanilla.BORRADOR:
            raise ValidationError({"detail": "Solo se pueden eliminar planillas en estado Borrador."})
        instance.delete()


class PlanillaAprobarView(APIView):
    permission_classes = [IsGerenciaOnly]

    def post(self, request, pk):
        planilla = get_object_or_404(Planilla.objects.select_related("creado_por", "partida_contable"), pk=pk)
        if planilla.estado != EstadoPlanilla.BORRADOR:
            raise ValidationError({"detail": "Solo se pueden aprobar planillas en estado Borrador."})

        validar_no_auto_aprobacion(
            planilla.creado_por_id,
            request.user,
            entidad="planilla",
            emergencia_flag=bool(request.data.get("emergencia")),
            motivo_emergencia=request.data.get("motivo_emergencia") or "",
        )

        with transaction.atomic():
            partida = contabilizar_planilla(planilla, usuario=request.user)
            planilla.estado = EstadoPlanilla.APROBADA
            planilla.aprobado_por = request.user
            planilla.aprobado_en = timezone.now()
            planilla.partida_contable = partida
            planilla.save(update_fields=["estado", "aprobado_por", "aprobado_en", "partida_contable", "actualizado_en"])

        return Response(PlanillaDetailSerializer(planilla).data)


class PlanillaPagarView(APIView):
    permission_classes = [IsGerenciaOnly]

    def post(self, request, pk):
        planilla = get_object_or_404(Planilla, pk=pk)
        if planilla.estado != EstadoPlanilla.APROBADA:
            raise ValidationError({"detail": "Solo se pueden marcar como pagadas planillas ya aprobadas."})
        planilla.estado = EstadoPlanilla.PAGADA
        planilla.pagado_por = request.user
        planilla.pagado_en = timezone.now()
        planilla.save(update_fields=["estado", "pagado_por", "pagado_en", "actualizado_en"])
        return Response(PlanillaDetailSerializer(planilla).data)


class PrestacionesAnualesPreviewView(APIView):
    permission_classes = [IsGerenciaOnly]

    def get(self, request):
        tipo = (request.query_params.get("tipo") or TipoPlanilla.AGUINALDO).strip()
        if tipo not in (TipoPlanilla.AGUINALDO, TipoPlanilla.DECIMOCUARTO):
            raise ValidationError({"tipo": "Usa 'aguinaldo' o 'decimocuarto'."})
        try:
            anio = int(request.query_params.get("anio") or timezone.localdate().year)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"anio": "Año inválido."}) from exc

        fecha_corte_raw = (request.query_params.get("fecha_corte") or "").strip()
        fecha_corte = None
        if fecha_corte_raw:
            try:
                fecha_corte = date.fromisoformat(fecha_corte_raw)
            except ValueError as exc:
                raise ValidationError({"fecha_corte": "Fecha de corte inválida (YYYY-MM-DD)."}) from exc

        empleados = Empleado.objects.filter(activo=True).order_by("nombre_completo")
        items = []
        total_monto = Decimal("0.00")
        periodo_inicio = None
        periodo_fin = None

        for emp in empleados:
            calc = calcular_prestacion_anual(
                sueldo_base=emp.sueldo_base,
                fecha_ingreso=emp.fecha_ingreso,
                tipo=tipo,
                anio=anio,
                fecha_corte=fecha_corte,
            )
            periodo_inicio = calc["periodo_inicio"]
            periodo_fin = calc["periodo_fin"]
            total_monto += calc["monto"]
            items.append(
                {
                    "empleado_id": emp.id,
                    "nombre_completo": emp.nombre_completo,
                    "identidad": emp.identidad,
                    "puesto": emp.puesto,
                    "fecha_ingreso": emp.fecha_ingreso.isoformat(),
                    "sueldo_base": str(emp.sueldo_base),
                    "dias_trabajados": calc["dias_trabajados"],
                    "completo": calc["completo"],
                    "monto": str(calc["monto"]),
                }
            )

        return Response(
            {
                "tipo": tipo,
                "anio": anio,
                "periodo_inicio": periodo_inicio.isoformat() if periodo_inicio else f"{anio}-01-01",
                "periodo_fin": periodo_fin.isoformat() if periodo_fin else f"{anio}-12-31",
                "fecha_corte": (fecha_corte or periodo_fin or timezone.localdate()).isoformat(),
                "total_monto": str(total_monto.quantize(Decimal("0.01"))),
                "empleados": items,
            }
        )
