from django.conf import settings
from django.db import models


class EmpresaFiscal(models.Model):
    razon_social = models.CharField(max_length=200)
    nombre = models.CharField(max_length=200, blank=True)
    desde = models.DateField(null=True, blank=True)
    hasta = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "empresa fiscal"
        verbose_name_plural = "empresa fiscal"

    def __str__(self):
        return self.razon_social


class DocumentoVenta(models.Model):
    registro = models.PositiveIntegerField(unique=True)
    fecha = models.DateField(db_index=True)
    caja = models.CharField(max_length=40, db_index=True)
    tipo = models.CharField(max_length=40)
    serie = models.CharField(max_length=20)
    numero = models.CharField(max_length=20, db_index=True)
    cai = models.CharField(max_length=120, blank=True)
    fecha_limite = models.DateField(null=True, blank=True)
    rtn = models.CharField(max_length=20, blank=True, db_index=True)
    cliente = models.CharField(max_length=255, db_index=True)
    condicion = models.CharField(max_length=20, db_index=True)
    forma_pago = models.CharField(max_length=20)
    moneda = models.CharField(max_length=8, default="HNL")
    exenta = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    exonerada = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    gravada_15 = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    isv_15 = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    gravada_18 = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    isv_18 = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    descuento = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    estado = models.CharField(max_length=20, db_index=True)

    class Meta:
        ordering = ["-fecha", "-registro"]
        constraints = [
            models.UniqueConstraint(fields=["serie", "numero"], name="documento_serie_numero"),
        ]
        verbose_name = "documento de venta"
        verbose_name_plural = "documentos de venta"

    def __str__(self):
        return f"{self.serie}-{self.numero}"


class CondicionProveedor(models.TextChoices):
    CONTADO = "contado", "Contado"
    CREDITO = "credito", "Crédito"


class Proveedor(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    rtn = models.CharField("RTN", max_length=24, blank=True, default="")
    contacto = models.CharField("contacto", max_length=120, blank=True, default="")
    telefono = models.CharField("teléfono", max_length=40, blank=True, default="")
    email = models.EmailField("correo", blank=True, default="")
    direccion = models.CharField("dirección", max_length=255, blank=True, default="")
    condicion_pago = models.CharField(
        "condición de pago",
        max_length=16,
        choices=CondicionProveedor.choices,
        default=CondicionProveedor.CREDITO,
    )
    dias_credito = models.PositiveSmallIntegerField("días de crédito", default=15)
    activo = models.BooleanField("activo", default=True)
    notas = models.TextField("notas", blank=True, default="")

    class Meta:
        ordering = ["nombre"]
        verbose_name_plural = "proveedores"

    def __str__(self):
        return self.nombre


class CompraMensual(models.Model):
    proveedor = models.ForeignKey(Proveedor, related_name="compras", on_delete=models.CASCADE)
    anio = models.PositiveSmallIntegerField()
    mes = models.PositiveSmallIntegerField()
    monto = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proveedor", "anio", "mes"], name="compra_proveedor_mes"),
        ]
        ordering = ["proveedor__nombre", "anio", "mes"]


class VendedorReporte(models.Model):
    nombre = models.CharField(max_length=120, unique=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "vendedor del reporte"
        verbose_name_plural = "vendedores del reporte"

    def __str__(self):
        return self.nombre


class VentaMensual(models.Model):
    vendedor = models.ForeignKey(VendedorReporte, related_name="ventas", on_delete=models.CASCADE)
    anio = models.PositiveSmallIntegerField()
    mes = models.PositiveSmallIntegerField()
    monto = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["vendedor", "anio", "mes"], name="venta_vendedor_mes"),
        ]
        ordering = ["vendedor__nombre", "anio", "mes"]


class CierreDiario(models.Model):
    fecha = models.DateField(unique=True)
    numero = models.PositiveIntegerField(null=True, blank=True)
    factura_desde = models.CharField(max_length=20, blank=True)
    factura_hasta = models.CharField(max_length=20, blank=True)
    concepto = models.CharField(max_length=120)
    venta_libre = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    venta_gravada = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    impuesto = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    requiere_revision = models.BooleanField(default=False)
    motivo_revision = models.CharField(max_length=240, blank=True, default="")

    class Meta:
        ordering = ["fecha"]
        verbose_name = "cierre diario"
        verbose_name_plural = "cierres diarios"

    def __str__(self):
        return self.concepto


class EstadoPeriodo(models.TextChoices):
    ABIERTO = "abierto", "Abierto"
    CERRADO = "cerrado", "Cerrado"


class PeriodoContable(models.Model):
    anio = models.PositiveSmallIntegerField("año")
    mes = models.PositiveSmallIntegerField("mes")
    estado = models.CharField(
        "estado",
        max_length=16,
        choices=EstadoPeriodo.choices,
        default=EstadoPeriodo.ABIERTO,
    )
    total_facturas = models.PositiveIntegerField("total de facturas", default=0)
    total_ventas = models.DecimalField("total de ventas", max_digits=14, decimal_places=2, default=0)
    total_efectivo = models.DecimalField("total efectivo", max_digits=14, decimal_places=2, default=0)
    total_transferencia = models.DecimalField("total transferencia", max_digits=14, decimal_places=2, default=0)
    total_credito = models.DecimalField("total crédito", max_digits=14, decimal_places=2, default=0)
    total_notas_credito = models.DecimalField("total notas de crédito", max_digits=14, decimal_places=2, default=0)
    notas = models.TextField("notas", blank=True)
    cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="periodos_cerrados",
    )
    cerrado_en = models.DateTimeField("cerrado en", null=True, blank=True)
    reabierto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="periodos_reabiertos",
    )
    reabierto_en = models.DateTimeField("reabierto en", null=True, blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["anio", "mes"], name="periodo_contable_anio_mes"),
        ]
        ordering = ["-anio", "-mes"]
        verbose_name = "período contable"
        verbose_name_plural = "períodos contables"

    def __str__(self):
        return f"{self.mes:02d}/{self.anio} ({self.get_estado_display()})"


class BitacoraInmutableError(PermissionError):
    """Error lanzado al intentar modificar o eliminar un registro inmutable de auditoría."""


class BitacoraContableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise BitacoraInmutableError("La bitácora de auditoría es inmutable y no permite actualizaciones.")

    def delete(self):
        raise BitacoraInmutableError("La bitácora de auditoría es inmutable y no permite eliminaciones.")


class BitacoraContableManager(models.Manager.from_queryset(BitacoraContableQuerySet)):
    pass


class BitacoraContable(models.Model):
    fecha_hora = models.DateTimeField("fecha y hora", auto_now_add=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bitacora_contable",
    )
    modulo = models.CharField("módulo", max_length=32)
    accion = models.CharField("acción", max_length=40)
    referencia = models.CharField("referencia", max_length=80, blank=True)
    detalle = models.TextField("detalle")
    datos_anteriores = models.JSONField("datos anteriores", null=True, blank=True)
    datos_nuevos = models.JSONField("datos nuevos", null=True, blank=True)

    objects = BitacoraContableManager()

    class Meta:
        ordering = ["-fecha_hora", "-id"]
        verbose_name = "registro de bitácora contable"
        verbose_name_plural = "bitácora contable"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise BitacoraInmutableError("Los registros de la bitácora de auditoría son inmutables y no pueden modificarse.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BitacoraInmutableError("Los registros de la bitácora de auditoría son inmutables y no pueden eliminarse.")

    def __str__(self):
        return f"{self.fecha_hora:%Y-%m-%d %H:%M} · {self.modulo} · {self.accion}"


class InstantaneaAperturaDiaria(models.Model):
    fecha = models.DateField("fecha de jornada", unique=True, db_index=True)
    capturada_en = models.DateTimeField("capturada en", auto_now_add=True)
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="instantaneas_apertura",
    )
    inventario_global = models.JSONField("inventario al inicio del día", default=dict)
    cajas_iniciales = models.JSONField("cajas al inicio del día", default=list)
    flota_inicial = models.JSONField("flota al inicio del día", default=dict)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "instantánea de apertura diaria"
        verbose_name_plural = "instantáneas de apertura diaria"

    def __str__(self):
        return f"Apertura {self.fecha}"
