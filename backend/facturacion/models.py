from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q


class EstadoFactura(models.TextChoices):
    VIGENTE = "vigente", "Vigente"
    ANULADA = "anulada", "Anulada"


class FormaPago(models.TextChoices):
    EFECTIVO = "efectivo", "Efectivo"
    TRANSFERENCIA = "transferencia", "Transferencia"


class CanalFactura(models.TextChoices):
    PDV = "pdv", "Punto de venta"
    RUTA = "ruta", "Ruta"


class CondicionDocumento(models.TextChoices):
    CONTADO = "contado", "Contado"
    CREDITO = "credito", "Crédito"


class FormaDocumento(models.TextChoices):
    EFECTIVO = "efectivo", "Efectivo"
    TRANSFERENCIA = "transferencia", "Transferencia"
    MIXTO = "mixto", "Mixto"
    CREDITO = "credito", "Crédito"


class TipoFiscal(models.TextChoices):
    FACTURA = "FACTURA", "Factura"
    TALONARIO = "TALONARIO", "Talonario"


class EstadoNota(models.TextChoices):
    VIGENTE = "vigente", "Vigente"


class Factura(models.Model):
    codigo = models.CharField("código", max_length=20, unique=True, blank=True)
    punto = models.ForeignKey("clientes.PuntoVenta", related_name="facturas", on_delete=models.PROTECT)
    cliente = models.ForeignKey("clientes.Cliente", related_name="facturas", on_delete=models.PROTECT)
    canal = models.CharField("canal", max_length=8, choices=CanalFactura.choices, default=CanalFactura.PDV)
    fecha = models.DateField("fecha")
    estado = models.CharField(
        "estado",
        max_length=16,
        choices=EstadoFactura.choices,
        default=EstadoFactura.VIGENTE,
    )
    nota = models.CharField("nota", max_length=200, blank=True)
    rtn = models.CharField("RTN", max_length=20, blank=True)
    tipo_fiscal = models.CharField("tipo fiscal", max_length=20, blank=True)
    serie = models.CharField("serie", max_length=20, blank=True)
    numero = models.CharField("número", max_length=20, blank=True)
    cai = models.CharField("CAI", max_length=120, blank=True)
    fecha_limite = models.DateField("fecha límite de emisión", null=True, blank=True)
    condicion = models.CharField(
        "condición",
        max_length=20,
        choices=CondicionDocumento.choices,
        default=CondicionDocumento.CONTADO,
    )
    forma_pago = models.CharField(
        "forma de pago",
        max_length=20,
        choices=FormaDocumento.choices,
        default=FormaDocumento.CREDITO,
    )
    exenta = models.DecimalField("exenta", max_digits=14, decimal_places=2, default=0)
    descuento = models.DecimalField("descuento", max_digits=14, decimal_places=2, default=0)
    gravada_15 = models.DecimalField("gravada 15%", max_digits=14, decimal_places=2, default=0)
    isv_15 = models.DecimalField("ISV 15%", max_digits=14, decimal_places=2, default=0)
    gravada_18 = models.DecimalField("gravada 18%", max_digits=14, decimal_places=2, default=0)
    isv_18 = models.DecimalField("ISV 18%", max_digits=14, decimal_places=2, default=0)
    total_documento = models.DecimalField("total", max_digits=14, decimal_places=2, default=0)
    motivo_anulacion = models.CharField("motivo de anulación", max_length=200, blank=True)
    anulado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="facturas_anuladas",
    )
    anulado_en = models.DateTimeField("anulado en", null=True, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="facturas_emitidas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["serie", "numero"],
                condition=~models.Q(serie=""),
                name="factura_serie_numero",
            )
        ]
        verbose_name = "factura"
        verbose_name_plural = "facturas"

    def __str__(self):
        return self.codigo or f"Factura {self.pk}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"FAC-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def total_bruto(self):
        return sum((linea.importe for linea in self.lineas.all()), Decimal("0.00"))

    def notas_total(self):
        return sum((nota.total for nota in self.notas.all() if nota.estado == EstadoNota.VIGENTE), Decimal("0.00"))

    def total(self):
        return self.total_bruto() - self.notas_total()

    def pagado(self):
        return sum((pago.monto for pago in self.pagos.all()), Decimal("0.00"))

    def saldo(self):
        return self.total() - self.pagado()


class FacturaLinea(models.Model):
    factura = models.ForeignKey(Factura, related_name="lineas", on_delete=models.CASCADE)
    despacho_linea = models.ForeignKey(
        "distribucion.DespachoLinea",
        related_name="facturas",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    carga_linea = models.ForeignKey(
        "distribucion.CargaLinea",
        related_name="facturas_ruta",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    precio = models.DecimalField("precio", max_digits=12, decimal_places=2)
    importe = models.DecimalField("importe", max_digits=14, decimal_places=2)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(despacho_linea__isnull=False, carga_linea__isnull=True)
                    | Q(despacho_linea__isnull=True, carga_linea__isnull=False)
                ),
                name="factura_linea_un_origen",
            )
        ]
        verbose_name = "línea de factura"
        verbose_name_plural = "líneas de factura"


class Pago(models.Model):
    factura = models.ForeignKey(Factura, related_name="pagos", on_delete=models.CASCADE)
    forma = models.CharField("forma", max_length=20, choices=FormaPago.choices)
    monto = models.DecimalField("monto", max_digits=12, decimal_places=2)
    referencia = models.CharField("referencia", max_length=80, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="abonos_registrados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "pago"
        verbose_name_plural = "pagos"


class RangoFiscal(models.Model):
    punto = models.ForeignKey("clientes.PuntoVenta", related_name="rangos_fiscales", on_delete=models.PROTECT)
    tipo = models.CharField("tipo", max_length=20, choices=TipoFiscal.choices)
    serie = models.CharField("serie", max_length=20)
    cai = models.CharField("CAI", max_length=120)
    fecha_limite = models.DateField("fecha límite de emisión")
    desde = models.PositiveIntegerField("desde")
    hasta = models.PositiveIntegerField("hasta")
    siguiente = models.PositiveIntegerField("siguiente")
    activo = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ["-activo", "-id"]
        verbose_name = "rango fiscal"
        verbose_name_plural = "rangos fiscales"

    def __str__(self):
        return f"{self.serie} {self.punto}"


class NotaCredito(models.Model):
    factura = models.ForeignKey(Factura, related_name="notas", on_delete=models.PROTECT)
    codigo = models.CharField("código", max_length=20, unique=True, blank=True)
    fecha = models.DateField("fecha")
    motivo = models.CharField("motivo", max_length=200)
    estado = models.CharField("estado", max_length=16, choices=EstadoNota.choices, default=EstadoNota.VIGENTE)
    total = models.DecimalField("total", max_digits=14, decimal_places=2)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="notas_emitidas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "nota de crédito"
        verbose_name_plural = "notas de crédito"

    def __str__(self):
        return self.codigo or f"Nota {self.pk}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"NC-{self.pk:05d}"
            super().save(update_fields=["codigo"])


class NotaCreditoLinea(models.Model):
    nota = models.ForeignKey(NotaCredito, related_name="lineas", on_delete=models.CASCADE)
    factura_linea = models.ForeignKey(FacturaLinea, related_name="acreditaciones", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    importe = models.DecimalField("importe", max_digits=14, decimal_places=2)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de nota de crédito"
        verbose_name_plural = "líneas de nota de crédito"
