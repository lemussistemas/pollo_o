from decimal import Decimal

from django.conf import settings
from django.db import models

from config.models_protection import TransactionalModelMixin


class CategoriaActivo(models.Model):
    nombre = models.CharField("nombre", max_length=120, unique=True)
    vida_util_meses = models.PositiveIntegerField("vida útil (meses)", default=60)
    valor_residual_porcentaje = models.DecimalField(
        "valor residual (%)", max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    cuenta_activo = models.ForeignKey(
        "libros.CuentaContable",
        on_delete=models.PROTECT,
        related_name="categorias_activo_fijo",
        verbose_name="cuenta de activo",
    )
    cuenta_depreciacion_acumulada = models.ForeignKey(
        "libros.CuentaContable",
        on_delete=models.PROTECT,
        related_name="categorias_dep_acumulada",
        verbose_name="cuenta de depreciación acumulada",
    )
    cuenta_gasto_depreciacion = models.ForeignKey(
        "libros.CuentaContable",
        on_delete=models.PROTECT,
        related_name="categorias_gasto_dep",
        verbose_name="cuenta de gasto por depreciación",
    )
    activo = models.BooleanField("activo", default=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "categoría de activo fijo"
        verbose_name_plural = "categorías de activos fijos"

    def __str__(self):
        return self.nombre


class EstadoActivoFijo(models.TextChoices):
    ACTIVO = "activo", "Activo"
    DADO_DE_BAJA = "dado_de_baja", "Dado de baja"
    VENDIDO = "vendido", "Vendido"


class ActivoFijo(TransactionalModelMixin):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    nombre = models.CharField("nombre", max_length=160)
    descripcion = models.TextField("descripción", blank=True, default="")
    categoria = models.ForeignKey(
        CategoriaActivo,
        on_delete=models.PROTECT,
        related_name="activos",
        verbose_name="categoría",
    )
    fecha_adquisicion = models.DateField("fecha de adquisición")
    costo_adquisicion = models.DecimalField("costo de adquisición", max_digits=14, decimal_places=2)
    valor_residual = models.DecimalField(
        "valor residual", max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    vida_util_meses = models.PositiveIntegerField("vida útil (meses)")
    depreciacion_acumulada = models.DecimalField(
        "depreciación acumulada", max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    valor_en_libros = models.DecimalField(
        "valor en libros", max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    ubicacion = models.CharField("ubicación", max_length=160, blank=True, default="")
    responsable = models.CharField("responsable", max_length=160, blank=True, default="")
    compra_origen = models.ForeignKey(
        "bodega.Compra",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="activos_fijos_generados",
        verbose_name="compra de origen",
    )
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoActivoFijo.choices,
        default=EstadoActivoFijo.ACTIVO,
        db_index=True,
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="activos_fijos_creados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-fecha_adquisicion", "-id"]
        verbose_name = "activo fijo"
        verbose_name_plural = "activos fijos"

    def save(self, *args, **kwargs):
        if (
            self.pk is None
            and self.estado == EstadoActivoFijo.ACTIVO
            and Decimal(str(self.valor_en_libros or 0)) == Decimal("0.00")
            and Decimal(str(self.costo_adquisicion or 0)) > Decimal("0.00")
        ):
            costo = Decimal(str(self.costo_adquisicion))
            dep = Decimal(str(self.depreciacion_acumulada or 0))
            self.valor_en_libros = max(Decimal("0.00"), costo - dep)

        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"AF-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo or self.pk} · {self.nombre}"


class DepreciacionMensual(TransactionalModelMixin):
    activo = models.ForeignKey(
        ActivoFijo,
        on_delete=models.PROTECT,
        related_name="depreciaciones",
        verbose_name="activo fijo",
    )
    anio = models.PositiveSmallIntegerField("año")
    mes = models.PositiveSmallIntegerField("mes")
    monto_depreciado = models.DecimalField("monto depreciado", max_digits=14, decimal_places=2)
    partida_contable = models.ForeignKey(
        "libros.PartidaContable",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="depreciaciones_activos",
        verbose_name="partida contable",
    )
    ejecutado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="depreciaciones_ejecutadas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-anio", "-mes", "activo__codigo"]
        constraints = [
            models.UniqueConstraint(
                fields=["activo", "anio", "mes"],
                name="depreciacion_mensual_activo_anio_mes_uniq",
            )
        ]
        verbose_name = "depreciación mensual"
        verbose_name_plural = "depreciaciones mensuales"

    def __str__(self):
        return f"{self.activo.codigo} · {self.mes:02d}/{self.anio} · {self.monto_depreciado}"


class EstadoBajaActivo(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente de aprobación"
    APROBADA = "aprobada", "Aprobada"
    RECHAZADA = "rechazada", "Rechazada"


class BajaActivoFijo(TransactionalModelMixin):
    activo = models.ForeignKey(
        ActivoFijo,
        on_delete=models.PROTECT,
        related_name="bajas",
        verbose_name="activo fijo",
    )
    fecha = models.DateField("fecha de baja")
    motivo = models.TextField("motivo")
    valor_venta = models.DecimalField(
        "valor de venta", max_digits=14, decimal_places=2, null=True, blank=True
    )
    ganancia_perdida = models.DecimalField(
        "ganancia o pérdida", max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoBajaActivo.choices,
        default=EstadoBajaActivo.PENDIENTE,
        db_index=True,
    )
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bajas_activos_solicitadas",
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bajas_activos_aprobadas",
    )
    aprobado_en = models.DateTimeField("aprobado en", null=True, blank=True)
    partida_contable = models.ForeignKey(
        "libros.PartidaContable",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="bajas_activos",
        verbose_name="partida contable",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "baja de activo fijo"
        verbose_name_plural = "bajas de activos fijos"

    def __str__(self):
        return f"Baja {self.activo.codigo} · {self.fecha} ({self.get_estado_display()})"
