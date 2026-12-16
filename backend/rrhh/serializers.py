from rest_framework import serializers

from .models import ConfiguracionRRHH, Empleado, EstadoVacacion, Vacacion


class ConfiguracionRRHHSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConfiguracionRRHH
        fields = [
            "id",
            "tope_cesantia_meses",
            "dias_alerta_vacaciones_anticipada",
            "dias_alerta_vacaciones_urgente",
            "dias_recordatorio_aniversario",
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
