from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.db import models
from django.db.models import Q


class UnidadMedida(models.TextChoices):
    UNIDAD = "unidad", "Unidad"
    LIBRA = "libra", "Libra"


class TipoImpuesto(models.TextChoices):
    EXENTO = "exento", "Exento (0%)"
    ISV_15 = "isv_15", "Gravado ISV 15%"
    ISV_18 = "isv_18", "Gravado ISV 18%"


class Categoria(models.Model):
    nombre = models.CharField("nombre", max_length=100, unique=True)
    activa = models.BooleanField("activa", default=True)
    pendiente_revision = models.BooleanField("pendiente de revisión", default=False)
    notas = models.TextField("notas", blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "categoría"
        verbose_name_plural = "categorías"

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    codigo = models.CharField("código", max_length=32, blank=True, default="")
    codigo_barra = models.CharField("código de barra", max_length=64, blank=True, default="")
    nombre = models.CharField("nombre", max_length=160)
    categoria = models.ForeignKey(
        Categoria,
        verbose_name="categoría",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="productos",
    )
    categoria_sugerida = models.ForeignKey(
        Categoria,
        verbose_name="categoría sugerida",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="productos_sugeridos",
    )
    categoria_confirmada = models.BooleanField("categoría confirmada", default=False)
    unidad = models.CharField("unidad", max_length=16, choices=UnidadMedida.choices, default=UnidadMedida.UNIDAD)
    tipo_impuesto = models.CharField(
        "tratamiento fiscal",
        max_length=16,
        choices=TipoImpuesto.choices,
        default=TipoImpuesto.ISV_15,
    )
    costo_ultimo = models.DecimalField("último costo de compra", max_digits=12, decimal_places=4, default=0)
    costo_promedio = models.DecimalField("costo promedio ponderado", max_digits=12, decimal_places=4, default=0)
    precio_base = models.DecimalField("precio de venta", max_digits=12, decimal_places=2, default=0)
    precio_minimo = models.DecimalField(
        "precio mínimo de venta",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Precio piso para vendedores. Si es nulo o 0, el piso es el precio base.",
    )
    minima = models.DecimalField("cantidad mínima", max_digits=12, decimal_places=2, default=0)
    controla_lote = models.BooleanField("lleva lote y vencimiento", default=False)
    usa_decimales = models.BooleanField("usa decimales", default=True)
    es_servicio = models.BooleanField("es servicio", default=False)
    es_especial = models.BooleanField("es especial", default=False)
    departamento = models.CharField("departamento", max_length=80, blank=True)
    marca = models.CharField("marca", max_length=80, blank=True)
    requiere_revision = models.BooleanField("requiere revisión", default=False)
    motivo_revision = models.CharField("motivo de revisión", max_length=255, blank=True)
    activo = models.BooleanField("activo", default=True)
    notas = models.TextField("notas", blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["nombre"]
        constraints = [
            models.UniqueConstraint(
                fields=["codigo"],
                condition=~Q(codigo=""),
                name="producto_codigo_unico",
            ),
        ]
        verbose_name = "producto"
        verbose_name_plural = "productos"

    def __str__(self):
        return self.nombre

    @property
    def unidad_codigo(self):
        return "LB" if self.unidad == UnidadMedida.LIBRA else "UN"

    @property
    def tasa_impuesto(self):
        from decimal import Decimal

        if self.tipo_impuesto == TipoImpuesto.ISV_15:
            return Decimal("15.00")
        if self.tipo_impuesto == TipoImpuesto.ISV_18:
            return Decimal("18.00")
        return Decimal("0.00")

    @property
    def precio_piso(self):
        if self.precio_minimo is not None and self.precio_minimo > 0:
            return self.precio_minimo
        return self.precio_base

    @property
    def descuento_maximo_porcentaje(self):
        base = self.precio_base or Decimal("0.00")
        piso = self.precio_piso or Decimal("0.00")
        if base <= 0 or piso >= base:
            return Decimal("0.00")
        pct = ((base - piso) / base) * Decimal("100")
        return pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def save(self, *args, **kwargs):
        if self.codigo is None:
            self.codigo = ""
        else:
            self.codigo = self.codigo.strip()
        super().save(*args, **kwargs)

    def precio_para(self, cliente):
        especial = self.precios_especiales.filter(cliente=cliente, activo=True).first()
        if especial is not None:
            return especial.precio_especial
        acuerdo = self.precios.filter(cliente=cliente).first()
        if acuerdo is not None:
            return acuerdo.precio
        return self.precio_base


class PrecioEspecialCliente(models.Model):
    cliente = models.ForeignKey(
        "clientes.Cliente",
        verbose_name="cliente",
        related_name="precios_especiales",
        on_delete=models.CASCADE,
    )
    producto = models.ForeignKey(
        Producto,
        verbose_name="producto",
        related_name="precios_especiales",
        on_delete=models.CASCADE,
    )
    precio_especial = models.DecimalField("precio especial", max_digits=12, decimal_places=2)
    activo = models.BooleanField("activo", default=True)
    autorizado_bajo_minimo = models.BooleanField("autorizado bajo mínimo", default=False)
    motivo_autorizacion = models.CharField("motivo de autorización", max_length=255, blank=True, default="")
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="actualizado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="precios_especiales_actualizados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["cliente", "producto"],
                name="unique_precio_especial_cliente_producto",
            ),
        ]
        ordering = ["cliente__nombre", "producto__nombre"]
        verbose_name = "precio especial por cliente"
        verbose_name_plural = "precios especiales por cliente"

    def __str__(self):
        return f"{self.cliente} · {self.producto} (L {self.precio_especial})"


class PrecioCliente(models.Model):
    producto = models.ForeignKey(Producto, related_name="precios", on_delete=models.CASCADE)
    cliente = models.ForeignKey("clientes.Cliente", related_name="precios", on_delete=models.PROTECT)
    precio = models.DecimalField("precio", max_digits=12, decimal_places=2)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["producto", "cliente"], name="precio_producto_cliente"),
        ]
        ordering = ["cliente__nombre"]
        verbose_name = "precio por cliente"
        verbose_name_plural = "precios por cliente"

    def __str__(self):
        return f"{self.producto} · {self.cliente}"


class NivelPrecio(models.Model):
    nivel = models.PositiveSmallIntegerField("nivel", unique=True)
    nombre = models.CharField("nombre", max_length=80)
    descuento_porcentaje = models.DecimalField("descuento (%)", max_digits=5, decimal_places=2, default=0)
    notas = models.CharField("notas", max_length=160, blank=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["nivel"]
        verbose_name = "categoría de precio"
        verbose_name_plural = "categorías de precio (1 a 5)"

    def __str__(self):
        return f"Nivel {self.nivel} · {self.nombre} (-{self.descuento_porcentaje}%)"
