from decimal import Decimal

from django.conf import settings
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


def default_tabla_isr_honduras() -> list[dict]:
    """Tabla progresiva anual de referencia SAR Honduras (Lempiras)."""
    return [
        {"desde": "0.00", "hasta": "214577.62", "tasa": "0.00"},
        {"desde": "214577.62", "hasta": "327219.99", "tasa": "15.00"},
        {"desde": "327219.99", "hasta": "760976.72", "tasa": "20.00"},
        {"desde": "760976.72", "hasta": None, "tasa": "25.00"},
    ]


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
    # Parámetros de Horas Extra y Jornada (Honduras)
    horas_mensuales_base = models.PositiveSmallIntegerField(
        "horas mensuales base",
        default=240,
        validators=[MinValueValidator(1)],
    )
    recargo_hora_extra_diurna = models.DecimalField(
        "recargo hora extra diurna (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("25.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    recargo_hora_extra_mixta = models.DecimalField(
        "recargo hora extra mixta (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("50.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    recargo_hora_extra_nocturna = models.DecimalField(
        "recargo hora extra nocturna (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("75.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    # Parámetros IHSS
    ihss_techo_salarial = models.DecimalField(
        "techo salarial mensual IHSS (L)",
        max_digits=12,
        decimal_places=2,
        default=Decimal("11903.13"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    ihss_tasa_laboral = models.DecimalField(
        "tasa laboral IHSS (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    ihss_tasa_patronal = models.DecimalField(
        "tasa patronal IHSS (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("8.50"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    # Parámetros RAP
    rap_tasa_laboral = models.DecimalField(
        "tasa laboral RAP (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.50"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    rap_tasa_patronal = models.DecimalField(
        "tasa patronal RAP (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.50"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    rap_techo_salarial = models.DecimalField(
        "techo salarial mensual RAP (L)",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="0 significa sin techo.",
    )
    rap_aplicar_sobre_excedente_ihss = models.BooleanField(
        "aplicar RAP sobre excedente del techo IHSS",
        default=False,
    )
    # Parámetros INFOP
    infop_tasa_patronal = models.DecimalField(
        "tasa patronal INFOP (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    # Parámetros ISR
    isr_gastos_medicos_anual = models.DecimalField(
        "deducción gastos médicos anual ISR (L)",
        max_digits=12,
        decimal_places=2,
        default=Decimal("40000.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    isr_tabla_progresiva = models.JSONField(
        "tabla progresiva anual ISR",
        default=default_tabla_isr_honduras,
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


class TipoNovedad(models.TextChoices):
    HORAS_EXTRA_DIURNA = "horas_extra_diurna", "Horas Extra Diurna"
    HORAS_EXTRA_MIXTA = "horas_extra_mixta", "Horas Extra Mixta"
    HORAS_EXTRA_NOCTURNA = "horas_extra_nocturna", "Horas Extra Nocturna"
    COMISION = "comision", "Comisión"
    BONO = "bono", "Bono"
    DEDUCCION_PRESTAMO = "deduccion_prestamo", "Deducción Préstamo"
    AUSENCIA = "ausencia", "Ausencia"


class TipoPlanilla(models.TextChoices):
    QUINCENAL = "quincenal", "Quincenal"
    MENSUAL = "mensual", "Mensual"
    AGUINALDO = "aguinaldo", "Aguinaldo (13vo Mes)"
    DECIMOCUARTO = "decimocuarto", "Décimo Cuarto Mes (14vo)"


class EstadoPlanilla(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    APROBADA = "aprobada", "Aprobada y Contabilizada"
    PAGADA = "pagada", "Pagada"


class Planilla(models.Model):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    tipo = models.CharField(
        "tipo de planilla",
        max_length=20,
        choices=TipoPlanilla.choices,
        default=TipoPlanilla.QUINCENAL,
    )
    fecha_inicio = models.DateField("fecha de inicio")
    fecha_fin = models.DateField("fecha de fin")
    descripcion = models.CharField("descripción", max_length=200, blank=True, default="")
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoPlanilla.choices,
        default=EstadoPlanilla.BORRADOR,
    )

    total_sueldo_base = models.DecimalField("total sueldo base", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_horas_extra = models.DecimalField("total horas extra", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_bonos_comisiones = models.DecimalField("total bonos y comisiones", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_ingresos_brutos = models.DecimalField("total ingresos brutos", max_digits=14, decimal_places=2, default=Decimal("0.00"))

    total_ihss_laboral = models.DecimalField("total IHSS laboral", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_rap_laboral = models.DecimalField("total RAP laboral", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_isr = models.DecimalField("total ISR retenido", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_prestamos = models.DecimalField("total préstamos", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_ausencias = models.DecimalField("total ausencias", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_deducciones = models.DecimalField("total deducciones", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_neto_pagar = models.DecimalField("total neto a pagar", max_digits=14, decimal_places=2, default=Decimal("0.00"))

    total_ihss_patronal = models.DecimalField("total IHSS patronal", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_rap_patronal = models.DecimalField("total RAP patronal", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_infop_patronal = models.DecimalField("total INFOP patronal", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_aportes_patronales = models.DecimalField("total aportes patronales", max_digits=14, decimal_places=2, default=Decimal("0.00"))

    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="planillas_creadas",
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="planillas_aprobadas",
    )
    aprobado_en = models.DateTimeField("aprobado en", null=True, blank=True)
    pagado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="planillas_pagadas",
    )
    pagado_en = models.DateTimeField("pagado en", null=True, blank=True)
    partida_contable = models.ForeignKey(
        "libros.PartidaContable",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="planillas_rrhh",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "planilla"
        verbose_name_plural = "planillas"
        ordering = ["-fecha_fin", "-id"]

    def __str__(self):
        return f"{self.codigo or f'PLA-{self.pk or 0}'} ({self.get_tipo_display()} · {self.fecha_inicio} a {self.fecha_fin})"

    def clean(self):
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({"fecha_fin": "La fecha de fin no puede ser anterior a la fecha de inicio."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"PLA-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def delete(self, *args, **kwargs):
        if self.estado != EstadoPlanilla.BORRADOR:
            raise ValidationError("Solo se pueden eliminar planillas en estado Borrador.")
        return super().delete(*args, **kwargs)


class PlanillaDetalle(models.Model):
    planilla = models.ForeignKey(
        Planilla,
        verbose_name="planilla",
        on_delete=models.CASCADE,
        related_name="detalles",
    )
    empleado = models.ForeignKey(
        Empleado,
        verbose_name="empleado",
        on_delete=models.PROTECT,
        related_name="detalles_planilla",
    )
    dias_trabajados = models.PositiveSmallIntegerField("días trabajados", default=15)
    sueldo_base_mensual = models.DecimalField("sueldo base mensual", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    sueldo_periodo = models.DecimalField("sueldo del período", max_digits=12, decimal_places=2, default=Decimal("0.00"))

    horas_extra_diurna_horas = models.DecimalField("horas extra diurna (hrs)", max_digits=8, decimal_places=2, default=Decimal("0.00"))
    horas_extra_mixta_horas = models.DecimalField("horas extra mixta (hrs)", max_digits=8, decimal_places=2, default=Decimal("0.00"))
    horas_extra_nocturna_horas = models.DecimalField("horas extra nocturna (hrs)", max_digits=8, decimal_places=2, default=Decimal("0.00"))
    horas_extra_monto = models.DecimalField("monto horas extra", max_digits=12, decimal_places=2, default=Decimal("0.00"))

    comisiones = models.DecimalField("comisiones", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    bonos = models.DecimalField("bonos", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_ingresos = models.DecimalField("total ingresos", max_digits=12, decimal_places=2, default=Decimal("0.00"))

    ihss_laboral = models.DecimalField("IHSS laboral", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    rap_laboral = models.DecimalField("RAP laboral", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    isr_retenido = models.DecimalField("ISR retenido", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    deduccion_prestamos = models.DecimalField("deducción préstamos", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    deduccion_ausencias = models.DecimalField("deducción ausencias", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_deducciones = models.DecimalField("total deducciones", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    neto_pagar = models.DecimalField("neto a pagar", max_digits=12, decimal_places=2, default=Decimal("0.00"))

    ihss_patronal = models.DecimalField("IHSS patronal", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    rap_patronal = models.DecimalField("RAP patronal", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    infop_patronal = models.DecimalField("INFOP patronal", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_aportes_patronales = models.DecimalField("total aportes patronales", max_digits=12, decimal_places=2, default=Decimal("0.00"))

    notas = models.TextField("notas", blank=True, default="")

    class Meta:
        verbose_name = "detalle de planilla"
        verbose_name_plural = "detalles de planilla"
        ordering = ["empleado__nombre_completo"]
        constraints = [
            models.UniqueConstraint(fields=["planilla", "empleado"], name="planilla_detalle_unico_empleado"),
        ]

    def __str__(self):
        return f"{self.planilla.codigo} · {self.empleado.nombre_completo}: L {self.neto_pagar:.2f}"


class NovedadPlanilla(models.Model):
    empleado = models.ForeignKey(
        Empleado,
        verbose_name="empleado",
        on_delete=models.CASCADE,
        related_name="novedades_planilla",
    )
    periodo = models.CharField("período", max_length=20, blank=True, db_index=True)
    fecha = models.DateField("fecha", default=timezone.localdate, db_index=True)
    tipo = models.CharField(
        "tipo de novedad",
        max_length=24,
        choices=TipoNovedad.choices,
    )
    cantidad_horas = models.DecimalField(
        "cantidad de horas",
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    monto = models.DecimalField(
        "monto (L)",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    observaciones = models.TextField("observaciones", blank=True, default="")
    planilla = models.ForeignKey(
        Planilla,
        verbose_name="planilla aplicada",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="novedades",
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="novedades_rrhh_creadas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "novedad de planilla"
        verbose_name_plural = "novedades de planilla"
        ordering = ["-fecha", "-id"]

    def __str__(self):
        return f"{self.empleado.nombre_completo} · {self.get_tipo_display()} · L {self.monto:.2f}"

    def clean(self):
        es_hora_extra = self.tipo in (
            TipoNovedad.HORAS_EXTRA_DIURNA,
            TipoNovedad.HORAS_EXTRA_MIXTA,
            TipoNovedad.HORAS_EXTRA_NOCTURNA,
        )
        if es_hora_extra and (self.cantidad_horas or Decimal("0.00")) <= 0 and (self.monto or Decimal("0.00")) <= 0:
            raise ValidationError({"cantidad_horas": "Indica la cantidad de horas extra o un monto positivo."})
        if not es_hora_extra and self.tipo != TipoNovedad.AUSENCIA and (self.monto or Decimal("0.00")) <= 0:
            raise ValidationError({"monto": "El monto debe ser mayor que cero."})
        if self.tipo == TipoNovedad.AUSENCIA and (self.cantidad_horas or Decimal("0.00")) <= 0 and (self.monto or Decimal("0.00")) <= 0:
            raise ValidationError({"monto": "Indica las horas de ausencia o el monto a descontar."})

    def save(self, *args, **kwargs):
        if not self.periodo and self.fecha:
            self.periodo = self.fecha.strftime("%Y-%m")

        es_hora_extra = self.tipo in (
            TipoNovedad.HORAS_EXTRA_DIURNA,
            TipoNovedad.HORAS_EXTRA_MIXTA,
            TipoNovedad.HORAS_EXTRA_NOCTURNA,
        )
        if es_hora_extra and (self.cantidad_horas or Decimal("0.00")) > 0 and (self.monto or Decimal("0.00")) == 0:
            from .services import calcular_monto_horas_extra

            cfg = ConfiguracionRRHH.get_solo()
            self.monto = calcular_monto_horas_extra(
                self.empleado.sueldo_base,
                self.tipo,
                self.cantidad_horas,
                cfg,
            )
        elif self.tipo == TipoNovedad.AUSENCIA and (self.cantidad_horas or Decimal("0.00")) > 0 and (self.monto or Decimal("0.00")) == 0:
            from .services import calcular_monto_ausencia_horas

            cfg = ConfiguracionRRHH.get_solo()
            self.monto = calcular_monto_ausencia_horas(
                self.empleado.sueldo_base,
                self.cantidad_horas,
                cfg,
            )

        self.full_clean()
        super().save(*args, **kwargs)
