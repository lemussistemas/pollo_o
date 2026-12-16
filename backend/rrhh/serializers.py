from rest_framework import serializers

from .models import (
    ConfiguracionRRHH,
    Empleado,
    EstadoVacacion,
    NovedadPlanilla,
    Planilla,
    PlanillaDetalle,
    Vacacion,
)


class ConfiguracionRRHHSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConfiguracionRRHH
        fields = [
            "id",
            "tope_cesantia_meses",
            "dias_alerta_vacaciones_anticipada",
            "dias_alerta_vacaciones_urgente",
            "dias_recordatorio_aniversario",
            "horas_mensuales_base",
            "recargo_hora_extra_diurna",
            "recargo_hora_extra_mixta",
            "recargo_hora_extra_nocturna",
            "ihss_techo_salarial",
            "ihss_tasa_laboral",
            "ihss_tasa_patronal",
            "rap_tasa_laboral",
            "rap_tasa_patronal",
            "rap_techo_salarial",
            "rap_aplicar_sobre_excedente_ihss",
            "infop_tasa_patronal",
            "isr_gastos_medicos_anual",
            "isr_tabla_progresiva",
            "actualizado_en",
        ]
        read_only_fields = ["id", "actualizado_en"]


class VacacionSerializer(serializers.ModelSerializer):
    empleado_nombre = serializers.CharField(source="empleado.nombre_completo", read_only=True)
    empleado_puesto = serializers.CharField(source="empleado.puesto", read_only=True)
    estado_label = serializers.CharField(source="get_estado_display", read_only=True)
    periodo_anio = serializers.IntegerField(required=False)
    dias_tomados = serializers.IntegerField(required=False, min_value=1)

    class Meta:
        model = Vacacion
        fields = [
            "id",
            "empleado",
            "empleado_nombre",
            "empleado_puesto",
            "periodo_anio",
            "fecha_inicio",
            "fecha_fin",
            "dias_tomados",
            "estado",
            "estado_label",
            "notas",
            "creado_en",
            "actualizado_en",
        ]
        read_only_fields = ["id", "creado_en", "actualizado_en"]

    def validate(self, attrs):
        fecha_inicio = attrs.get("fecha_inicio", getattr(self.instance, "fecha_inicio", None))
        fecha_fin = attrs.get("fecha_fin", getattr(self.instance, "fecha_fin", None))
        empleado = attrs.get("empleado", getattr(self.instance, "empleado", None))
        estado = attrs.get("estado", getattr(self.instance, "estado", EstadoVacacion.PROGRAMADA))

        if fecha_inicio and fecha_fin and fecha_fin < fecha_inicio:
            raise serializers.ValidationError(
                {"fecha_fin": "La fecha de fin no puede ser anterior a la fecha de inicio."}
            )

        if "dias_tomados" not in attrs and fecha_inicio and fecha_fin:
            attrs["dias_tomados"] = (fecha_fin - fecha_inicio).days + 1

        if "periodo_anio" not in attrs and fecha_inicio:
            attrs["periodo_anio"] = fecha_inicio.year

        if empleado and fecha_inicio and fecha_fin and estado != EstadoVacacion.CANCELADA:
            qs = Vacacion.objects.filter(
                empleado=empleado,
                fecha_inicio__lte=fecha_fin,
                fecha_fin__gte=fecha_inicio,
            ).exclude(estado=EstadoVacacion.CANCELADA)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {"fecha_inicio": "El empleado ya tiene vacaciones registradas que se traslapan con estas fechas."}
                )

        return attrs


class EmpleadoSerializer(serializers.ModelSerializer):
    antiguedad = serializers.SerializerMethodField()
    vacaciones_resumen = serializers.SerializerMethodField()
    cesantia = serializers.SerializerMethodField()
    proximo_aniversario = serializers.SerializerMethodField()

    class Meta:
        model = Empleado
        fields = [
            "id",
            "nombre_completo",
            "identidad",
            "puesto",
            "telefono",
            "sueldo_base",
            "fecha_ingreso",
            "activo",
            "notas",
            "antiguedad",
            "vacaciones_resumen",
            "cesantia",
            "proximo_aniversario",
            "creado_en",
            "actualizado_en",
        ]
        read_only_fields = ["id", "creado_en", "actualizado_en"]

    def _ref_date(self):
        return self.context.get("fecha_referencia")

    def _tope(self):
        if "tope_cesantia_meses" in self.context:
            return self.context["tope_cesantia_meses"]
        return ConfiguracionRRHH.get_solo().tope_cesantia_meses

    def get_antiguedad(self, obj: Empleado) -> dict:
        return obj.get_antiguedad(self._ref_date())

    def get_vacaciones_resumen(self, obj: Empleado) -> dict:
        return obj.get_resumen_vacaciones(self._ref_date())

    def get_cesantia(self, obj: Empleado) -> dict:
        return obj.get_cesantia(tope_meses=self._tope(), fecha_referencia=self._ref_date())

    def get_proximo_aniversario(self, obj: Empleado) -> dict:
        return obj.get_proximo_aniversario(self._ref_date())


def _user_display(user) -> str:
    if not user:
        return ""
    return user.get_full_name().strip() or user.username


class NovedadPlanillaSerializer(serializers.ModelSerializer):
    empleado_nombre = serializers.CharField(source="empleado.nombre_completo", read_only=True)
    empleado_puesto = serializers.CharField(source="empleado.puesto", read_only=True)
    tipo_label = serializers.CharField(source="get_tipo_display", read_only=True)
    planilla_codigo = serializers.CharField(source="planilla.codigo", read_only=True, default="")

    class Meta:
        model = NovedadPlanilla
        fields = [
            "id",
            "empleado",
            "empleado_nombre",
            "empleado_puesto",
            "periodo",
            "fecha",
            "tipo",
            "tipo_label",
            "cantidad_horas",
            "monto",
            "observaciones",
            "planilla",
            "planilla_codigo",
            "creado_en",
            "actualizado_en",
        ]
        read_only_fields = ["id", "planilla", "creado_en", "actualizado_en"]


class PlanillaDetalleSerializer(serializers.ModelSerializer):
    empleado_nombre = serializers.CharField(source="empleado.nombre_completo", read_only=True)
    empleado_identidad = serializers.CharField(source="empleado.identidad", read_only=True)
    empleado_puesto = serializers.CharField(source="empleado.puesto", read_only=True)

    class Meta:
        model = PlanillaDetalle
        fields = [
            "id",
            "empleado",
            "empleado_nombre",
            "empleado_identidad",
            "empleado_puesto",
            "dias_trabajados",
            "sueldo_base_mensual",
            "sueldo_periodo",
            "horas_extra_diurna_horas",
            "horas_extra_mixta_horas",
            "horas_extra_nocturna_horas",
            "horas_extra_monto",
            "comisiones",
            "bonos",
            "total_ingresos",
            "ihss_laboral",
            "rap_laboral",
            "isr_retenido",
            "deduccion_prestamos",
            "deduccion_ausencias",
            "total_deducciones",
            "neto_pagar",
            "ihss_patronal",
            "rap_patronal",
            "infop_patronal",
            "total_aportes_patronales",
            "notas",
        ]


class PlanillaListSerializer(serializers.ModelSerializer):
    tipo_label = serializers.CharField(source="get_tipo_display", read_only=True)
    estado_label = serializers.CharField(source="get_estado_display", read_only=True)
    creado_por_nombre = serializers.SerializerMethodField()
    aprobado_por_nombre = serializers.SerializerMethodField()
    pagado_por_nombre = serializers.SerializerMethodField()
    partida_contable_numero = serializers.CharField(source="partida_contable.numero", read_only=True, default="")
    detalles_count = serializers.IntegerField(source="detalles.count", read_only=True)

    class Meta:
        model = Planilla
        fields = [
            "id",
            "codigo",
            "tipo",
            "tipo_label",
            "fecha_inicio",
            "fecha_fin",
            "descripcion",
            "estado",
            "estado_label",
            "total_sueldo_base",
            "total_horas_extra",
            "total_bonos_comisiones",
            "total_ingresos_brutos",
            "total_ihss_laboral",
            "total_rap_laboral",
            "total_isr",
            "total_prestamos",
            "total_ausencias",
            "total_deducciones",
            "total_neto_pagar",
            "total_ihss_patronal",
            "total_rap_patronal",
            "total_infop_patronal",
            "total_aportes_patronales",
            "creado_por",
            "creado_por_nombre",
            "aprobado_por",
            "aprobado_por_nombre",
            "aprobado_en",
            "pagado_por",
            "pagado_por_nombre",
            "pagado_en",
            "partida_contable",
            "partida_contable_numero",
            "detalles_count",
            "creado_en",
        ]

    def get_creado_por_nombre(self, obj: Planilla) -> str:
        return _user_display(obj.creado_por)

    def get_aprobado_por_nombre(self, obj: Planilla) -> str:
        return _user_display(obj.aprobado_por)

    def get_pagado_por_nombre(self, obj: Planilla) -> str:
        return _user_display(obj.pagado_por)


class PlanillaDetailSerializer(PlanillaListSerializer):
    detalles = PlanillaDetalleSerializer(many=True, read_only=True)

    class Meta(PlanillaListSerializer.Meta):
        fields = PlanillaListSerializer.Meta.fields + ["detalles"]
