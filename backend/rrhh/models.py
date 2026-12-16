from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from .services import (
    calcular_antiguedad,
    calcular_cesantia_referencial,
    calcular_proximo_aniversario,
    dias_vacaciones_segun_antiguedad,
    rango_anio_servicio_actual,
)


class ConfiguracionRRHH(models.Model):
    tope_cesantia_meses = models.DecimalField(
        "tope de cesantía (meses/años)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("25.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="0 significa sin tope.",
    )
    dias_alerta_vacaciones_anticipada = models.PositiveSmallIntegerField(
        "días alerta anticipada de vacaciones",
        default=15,
    )
    dias_alerta_vacaciones_urgente = models.PositiveSmallIntegerField(
        "días alerta urgente de vacaciones",
        default=3,
    )
    dias_recordatorio_aniversario = models.PositiveSmallIntegerField(
        "días recordatorio de aniversario laboral",
        default=15,
    )
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "configuración de RRHH"
        verbose_name_plural = "configuración de RRHH"

    def __str__(self):
        return f"Configuración RRHH (tope cesantía: {self.tope_cesantia_meses} meses)"

    @classmethod
    def get_solo(cls) -> "ConfiguracionRRHH":
        obj = cls.objects.order_by("id").first()
        if obj is None:
            obj = cls.objects.create()
        return obj


class Empleado(models.Model):
    nombre_completo = models.CharField("nombre completo", max_length=160)
    identidad = models.CharField("identidad (DNI)", max_length=32, unique=True)
    puesto = models.CharField("puesto / cargo", max_length=100)
    telefono = models.CharField("teléfono", max_length=32, blank=True)
    sueldo_base = models.DecimalField(
        "sueldo base mensual",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    fecha_ingreso = models.DateField("fecha de ingreso")
    activo = models.BooleanField("activo", default=True)
    notas = models.TextField("notas", blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "empleado"
        verbose_name_plural = "empleados"
        ordering = ["nombre_completo"]

    def __str__(self):
        return f"{self.nombre_completo} ({self.identidad})"

    def get_antiguedad(self, fecha_referencia=None) -> dict:
        return calcular_antiguedad(self.fecha_ingreso, fecha_referencia)

    def get_resumen_vacaciones(self, fecha_referencia=None) -> dict:
        ref = fecha_referencia or timezone.localdate()
        ant = self.get_antiguedad(ref)
        correspondientes = dias_vacaciones_segun_antiguedad(ant["anios"])
        inicio_periodo, fin_periodo = rango_anio_servicio_actual(self.fecha_ingreso, ref)

        vacaciones_periodo = self.vacaciones.exclude(estado=EstadoVacacion.CANCELADA).filter(
            fecha_inicio__gte=inicio_periodo,
            fecha_inicio__lte=fin_periodo,
        )
        tomados = sum(v.dias_tomados for v in vacaciones_periodo)
        disponibles = max(0, correspondientes - tomados)

        en_vacaciones_hoy = self.vacaciones.exclude(estado=EstadoVacacion.CANCELADA).filter(
            fecha_inicio__lte=ref,
            fecha_fin__gte=ref,
        ).exists()

        return {
            "dias_correspondientes": correspondientes,
            "dias_tomados": tomados,
            "dias_disponibles": disponibles,
            "periodo_inicio": inicio_periodo,
            "periodo_fin": fin_periodo,
            "en_vacaciones_hoy": en_vacaciones_hoy,
        }

    def get_cesantia(self, tope_meses: Decimal | None = None, fecha_referencia=None) -> dict:
        if tope_meses is None:
            tope_meses = ConfiguracionRRHH.get_solo().tope_cesantia_meses
        return calcular_cesantia_referencial(
            sueldo_base=self.sueldo_base,
            fecha_ingreso=self.fecha_ingreso,
            tope_meses=tope_meses,
            fecha_referencia=fecha_referencia,
        )

    def get_proximo_aniversario(self, fecha_referencia=None) -> dict:
        return calcular_proximo_aniversario(self.fecha_ingreso, fecha_referencia)


class EstadoVacacion(models.TextChoices):
    PROGRAMADA = "programada", "Programada"
    EN_CURSO = "en_curso", "En curso"
    COMPLETADA = "completada", "Completada"
    CANCELADA = "cancelada", "Cancelada"


class Vacacion(models.Model):
    empleado = models.ForeignKey(
        Empleado,
        verbose_name="empleado",
        on_delete=models.CASCADE,
        related_name="vacaciones",
    )
    periodo_anio = models.PositiveSmallIntegerField("año del período")
    fecha_inicio = models.DateField("fecha de inicio")
    fecha_fin = models.DateField("fecha de fin")
    dias_tomados = models.PositiveSmallIntegerField(
        "días tomados",
        validators=[MinValueValidator(1)],
    )
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoVacacion.choices,
        default=EstadoVacacion.PROGRAMADA,
    )
    notas = models.TextField("notas", blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "vacación"
        verbose_name_plural = "vacaciones"
        ordering = ["-fecha_inicio", "empleado__nombre_completo"]

    def __str__(self):
        return f"{self.empleado.nombre_completo}: {self.fecha_inicio} a {self.fecha_fin} ({self.dias_tomados}d)"

    def clean(self):
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({"fecha_fin": "La fecha de fin no puede ser anterior a la fecha de inicio."})

    def save(self, *args, **kwargs):
        if not self.periodo_anio and self.fecha_inicio:
            self.periodo_anio = self.fecha_inicio.year
        if not self.dias_tomados and self.fecha_inicio and self.fecha_fin:
            self.dias_tomados = (self.fecha_fin - self.fecha_inicio).days + 1
        self.full_clean()
        super().save(*args, **kwargs)
