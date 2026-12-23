from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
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
    margen_minimo_porcentaje = models.DecimalField(
        "margen mínimo de ganancia (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("5.00"),
        help_text="Ganancia mínima garantizada sobre el costo incluso en Categoría 5 o descuentos de vendedores.",
    )
    precio_minimo = models.DecimalField(
        "precio mínimo de venta",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Precio piso manual para vendedores. Si es nulo o 0, se calcula automáticamente protegiendo el costo y margen mínimo.",
    )
    precio_minimo_ganancia = models.DecimalField(
        "precio mínimo de ganancia",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Precio mínimo de rentabilidad. Si es nulo o 0, se calcula con base en costo + margen mínimo.",
    )
    bodega_asignada = models.ForeignKey(
        "bodega.Ubicacion",
        verbose_name="bodega asignada",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="productos_asignados",
    )
    minima = models.DecimalField("cantidad mínima", max_digits=12, decimal_places=2, default=0)
    stock_minimo = models.DecimalField("stock mínimo", max_digits=12, decimal_places=2, default=Decimal("0.00"))
    stock_maximo = models.DecimalField("stock máximo", max_digits=12, decimal_places=2, null=True, blank=True)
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
    def costo_referencia(self):
        cp = self.costo_promedio or Decimal("0")
        cu = self.costo_ultimo or Decimal("0")
        val = cp if cp > 0 else cu
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def piso_rentabilidad(self):
        """Precio mínimo absoluto para garantizar al menos `margen_minimo_porcentaje` sobre el costo."""
        costo = self.costo_referencia
        base = (self.precio_base or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if costo <= 0:
            return Decimal("0.00")
        margen_pct = self.margen_minimo_porcentaje if self.margen_minimo_porcentaje is not None else Decimal("5.00")
        if margen_pct < 0:
            margen_pct = Decimal("0.00")
        piso = (costo * (Decimal("100.00") + margen_pct) / Decimal("100.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        # Garantizar ganancia estricta de al menos L 0.01 si el margen es > 0
        if margen_pct > 0 and piso <= costo:
            piso = costo + Decimal("0.01")
        if base > costo:
            return min(base, piso)
        return base

    @property
    def precio_minimo_ganancia_efectivo(self):
        """Precio mínimo de ganancia configurado o calculado con costo + margen mínimo."""
        if self.precio_minimo_ganancia is not None and self.precio_minimo_ganancia > 0:
            return self.precio_minimo_ganancia.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        costo = self.costo_referencia
        if costo > 0:
            margen_pct = self.margen_minimo_porcentaje if self.margen_minimo_porcentaje is not None else Decimal("5.00")
            if margen_pct < 0:
                margen_pct = Decimal("0.00")
            piso = (costo * (Decimal("100.00") + margen_pct) / Decimal("100.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if margen_pct > 0 and piso <= costo:
                piso = costo + Decimal("0.01")
            return piso
        if self.precio_minimo is not None and self.precio_minimo > 0:
            return self.precio_minimo.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return Decimal("0.00")

    def _max_descuento_catalogo(self, niveles=None):
        if niveles is None:
            niveles = list(NivelPrecio.objects.all().order_by("nivel"))
        if not niveles:
            return Decimal("18.00")
        return max((n.descuento_porcentaje or Decimal("0.00") for n in niveles), default=Decimal("18.00"))

    def calcular_precio_piso(self, niveles=None):
        """
        Estrategia híbrida protegida por costo:
        1. Si tiene precio_minimo manual > 0, usa max(precio_minimo, piso_rentabilidad)
           para impedir ventas en pérdida si el costo sube.
        2. Si no tiene precio_minimo manual pero sí tiene costo_referencia > 0 y precio_base > costo,
           habilita negociación automática hasta max(Cat. 5 teórico, piso_rentabilidad).
        3. Si no tiene precio_minimo manual ni costo registrado, mantiene precio_base como piso seguro.
        """
        base = (self.precio_base or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        piso_costo = self.piso_rentabilidad
        if self.precio_minimo is not None and self.precio_minimo > 0:
            manual = self.precio_minimo.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if piso_costo > 0:
                return min(base, max(manual, piso_costo)) if base > 0 else max(manual, piso_costo)
            return min(base, manual) if base > 0 else manual

        costo = self.costo_referencia
        if costo > 0 and base > costo:
            max_desc = self._max_descuento_catalogo(niveles)
            cat5_teorico = (base * (Decimal("100.00") - max_desc) / Decimal("100.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            return min(base, max(cat5_teorico, piso_costo))

        return base

    @property
    def precio_piso(self):
        return self.calcular_precio_piso()

    @property
    def ganancia_base(self):
        costo = self.costo_referencia
        base = (self.precio_base or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if costo <= 0:
            return None
        return (base - costo).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def margen_base_porcentaje(self):
        costo = self.costo_referencia
        base = (self.precio_base or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if costo <= 0:
            return None
        return (((base - costo) / costo) * Decimal("100.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def descuento_maximo_porcentaje(self):
        base = self.precio_base or Decimal("0.00")
        piso = self.precio_piso or Decimal("0.00")
        if base <= 0 or piso >= base:
            return Decimal("0.00")
        pct = ((base - piso) / base) * Decimal("100")
        return pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def calcular_niveles_protegidos(self, niveles=None):
        """
        Calcula la escala de 5 categorías garantizando que incluso Categoría 5
        nunca baje del `precio_piso` (piso protegido por costo + margen mínimo).
        Cuando el descuento teórico de Categoría 5 perfora el piso de rentabilidad,
        reescala proporcionalmente las 5 categorías dentro de [precio_piso, precio_base].
        """
        if niveles is None:
            niveles = list(NivelPrecio.objects.all().order_by("nivel"))
        base = (self.precio_base or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        costo = self.costo_referencia
        piso = self.calcular_precio_piso(niveles)
        max_desc_pct = self._max_descuento_catalogo(niveles)
        cat5_teorico = (
            (base * (Decimal("100.00") - max_desc_pct) / Decimal("100.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if base > 0
            else Decimal("0.00")
        )
        # Se activa compresión proporcional cuando existe costo/piso que restringe el descuento teórico
        comprimir = base > 0 and (piso > cat5_teorico) and (costo > 0 or (self.precio_minimo is not None and self.precio_minimo > 0))
        banda_segura = max(Decimal("0.00"), base - piso)

        resultado = []
        for n in niveles:
            pct_teorico = n.descuento_porcentaje or Decimal("0.00")
            if base <= 0:
                precio_n = Decimal("0.00")
            elif comprimir and max_desc_pct > 0:
                frac = pct_teorico / max_desc_pct
                precio_n = (base - (banda_segura * frac)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if precio_n < piso:
                    precio_n = piso
            else:
                factor = (Decimal("100.00") - pct_teorico) / Decimal("100.00")
                precio_n = (base * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if piso > 0 and costo > 0 and precio_n < piso:
                    precio_n = piso

            desc_real_pct = (
                (((base - precio_n) / base) * Decimal("100.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if base > 0 and precio_n < base
                else Decimal("0.00")
            )
            ganancia = (precio_n - costo).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if costo > 0 else None
            margen_costo_pct = (
                (((precio_n - costo) / costo) * Decimal("100.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if costo > 0
                else None
            )
            resultado.append(
                {
                    "nivel": n.nivel,
                    "nombre": n.nombre,
                    "descuento_teorico_porcentaje": f"{pct_teorico:.2f}",
                    "descuento_porcentaje": f"{desc_real_pct:.2f}",
                    "precio": f"{precio_n:.2f}",
                    "ganancia_unitaria": f"{ganancia:.2f}" if ganancia is not None else None,
                    "margen_sobre_costo_pct": f"{margen_costo_pct:.2f}" if margen_costo_pct is not None else None,
                    "protegido_por_costo": bool(comprimir and pct_teorico > 0),
                }
            )
        return resultado

    def clean(self):
        super().clean()
        if self.stock_minimo is not None and self.stock_minimo < 0:
            raise ValidationError({"stock_minimo": "El stock mínimo no puede ser negativo."})
        if self.stock_maximo is not None:
            if self.stock_maximo < 0:
                raise ValidationError({"stock_maximo": "El stock máximo no puede ser negativo."})
            minimo = self.stock_minimo if self.stock_minimo is not None else Decimal("0.00")
            if self.stock_maximo < minimo:
                raise ValidationError({"stock_maximo": "El stock máximo debe ser mayor o igual al stock mínimo."})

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


class TipoEmpaque(models.TextChoices):
    UNIDAD = "unidad", "Unidad"
    BOLSA = "bolsa", "Bolsa"
    PAQUETE = "paquete", "Paquete"
    CAJA = "caja", "Caja"
    FARDO = "fardo", "Fardo"
    BANDEJA = "bandeja", "Bandeja"


def sincronizar_codigo_barra_principal(producto_id: int) -> str:
    """Sincroniza `Producto.codigo_barra` con el código principal activo del producto."""
    principal = (
        ProductoCodigoBarra.objects.filter(producto_id=producto_id, activo=True)
        .order_by("-es_principal", "id")
        .first()
    )
    codigo = principal.codigo if principal is not None else ""
    Producto.objects.filter(pk=producto_id).update(codigo_barra=codigo)
    return codigo


class ProductoCodigoBarra(models.Model):
    producto = models.ForeignKey(
        Producto,
        verbose_name="producto",
        related_name="codigos_barra",
        on_delete=models.CASCADE,
    )
    codigo = models.CharField("código de barra", max_length=64, unique=True, db_index=True)
    tipo_empaque = models.CharField(
        "tipo de empaque",
        max_length=20,
        choices=TipoEmpaque.choices,
        default=TipoEmpaque.UNIDAD,
    )
    factor_conversion = models.DecimalField(
        "factor de conversión",
        max_digits=10,
        decimal_places=3,
        default=Decimal("1.000"),
    )
    es_principal = models.BooleanField("es principal", default=False)
    activo = models.BooleanField("activo", default=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-es_principal", "-activo", "id"]
        verbose_name = "código de barra de producto"
        verbose_name_plural = "códigos de barra de productos"

    def __str__(self):
        return f"{self.codigo} → {self.producto.nombre} ({self.get_tipo_empaque_display()})"

    def save(self, *args, **kwargs):
        self.codigo = (self.codigo or "").strip()
        super().save(*args, **kwargs)
        if self.es_principal:
            ProductoCodigoBarra.objects.filter(producto_id=self.producto_id, es_principal=True).exclude(
                pk=self.pk
            ).update(es_principal=False)
        sincronizar_codigo_barra_principal(self.producto_id)

    def delete(self, *args, **kwargs):
        producto_id = self.producto_id
        result = super().delete(*args, **kwargs)
        sincronizar_codigo_barra_principal(producto_id)
        return result


class ReglaCodigoPesoVariable(models.Model):
    producto = models.ForeignKey(
        Producto,
        verbose_name="producto",
        related_name="reglas_peso_variable",
        on_delete=models.CASCADE,
    )
    nombre = models.CharField("nombre", max_length=80, blank=True, default="")
    prefijo = models.CharField("prefijo", max_length=32, db_index=True)
    longitud_total = models.PositiveSmallIntegerField("longitud total", null=True, blank=True)
    peso_inicio = models.PositiveSmallIntegerField("inicio del peso (0-based)")
    peso_longitud = models.PositiveSmallIntegerField("longitud del peso")
    peso_decimales = models.PositiveSmallIntegerField("decimales del peso", default=2)
    activo = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ["producto__nombre", "prefijo", "id"]
        verbose_name = "regla de código con peso variable"
        verbose_name_plural = "reglas de códigos con peso variable"

    def __str__(self):
        return f"{self.nombre or self.prefijo} → {self.producto.nombre}"

    def save(self, *args, **kwargs):
        self.nombre = (self.nombre or "").strip()
        self.prefijo = (self.prefijo or "").strip()
        super().save(*args, **kwargs)
