from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class EstadoPresupuesto(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    APROBADO = "aprobado", "Aprobado"
    CERRADO = "cerrado", "Cerrado"


class PresupuestoAnual(models.Model):
    anio = models.PositiveSmallIntegerField("año")
    nombre = models.CharField("nombre", max_length=160)
    version = models.PositiveSmallIntegerField("versión", default=1)
    estado = models.CharField(
        "estado",
        max_length=16,
        choices=EstadoPresupuesto.choices,
        default=EstadoPresupuesto.BORRADOR,
    )
    notas = models.TextField("notas", blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="presupuestos_creados",
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="aprobado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="presupuestos_aprobados",
    )
    aprobado_en = models.DateTimeField("aprobado en", null=True, blank=True)
    version_origen = models.ForeignKey(
        "self",
        verbose_name="versión de origen",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="clones",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-anio", "-version", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["anio", "nombre", "version"],
                name="uniq_presupuesto_anio_nombre_version",
            ),
        ]
        verbose_name = "presupuesto anual"
        verbose_name_plural = "presupuestos anuales"

    def __str__(self):
        return f"{self.anio} · {self.nombre} (v{self.version})"


class PresupuestoLinea(models.Model):
    presupuesto = models.ForeignKey(
        PresupuestoAnual,
        verbose_name="presupuesto",
        related_name="lineas",
        on_delete=models.CASCADE,
    )
    cuenta_contable = models.ForeignKey(
        "libros.CuentaContable",
        verbose_name="cuenta contable",
        related_name="lineas_presupuesto",
        on_delete=models.PROTECT,
    )
    mes = models.PositiveSmallIntegerField(
        "mes",
        validators=[MinValueValidator(1), MaxValueValidator(12)],
    )
    monto_presupuestado = models.DecimalField(
        "monto presupuestado",
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    notas = models.CharField("notas", max_length=240, blank=True, default="")

    class Meta:
        ordering = ["cuenta_contable__codigo", "mes"]
        constraints = [
            models.UniqueConstraint(
                fields=["presupuesto", "cuenta_contable", "mes"],
                name="uniq_presupuesto_cuenta_mes",
            ),
        ]
        verbose_name = "línea de presupuesto"
        verbose_name_plural = "líneas de presupuesto"

    def __str__(self):
        return f"{self.presupuesto} · {self.cuenta_contable.codigo} M{self.mes:02d}: {self.monto_presupuestado}"
