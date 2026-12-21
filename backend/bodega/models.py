from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from config.models_protection import TransactionalModelMixin


class TipoUbicacion(models.TextChoices):
    BODEGA_PRINCIPAL = "bodega_principal", "Bodega Normal"
    CUARTO_FRIO = "cuarto_frio", "Cuarto Frío"
    BODEGA_SECA = "bodega_seca", "Bodega Seca"
    PUNTO_VENTA = "punto_venta", "Punto de Venta (POS)"
    VEHICULO = "vehiculo", "Vehículo"


class Ubicacion(models.Model):
    codigo = models.CharField("código", max_length=32, unique=True)
    nombre = models.CharField("nombre", max_length=100)
    tipo = models.CharField("tipo", max_length=24, choices=TipoUbicacion.choices, default=TipoUbicacion.BODEGA_PRINCIPAL)
    punto_venta = models.ForeignKey(
        "clientes.PuntoVenta",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ubicaciones",
    )
    vehiculo = models.ForeignKey(
        "distribucion.Vehiculo",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ubicaciones",
    )
    activa = models.BooleanField("activa", default=True)

    class Meta:
        ordering = ["tipo", "nombre"]
        verbose_name = "ubicación"
        verbose_name_plural = "ubicaciones"

    def __str__(self):
        return self.nombre


class TipoMovimiento(models.TextChoices):
    INGRESO = "ingreso", "Ingreso"
    SALIDA_DANADO = "salida_danado", "Salida por dañado"
    CARGA = "carga", "Carga a vehículo"
    RETORNO = "retorno", "Regreso a bodega"
    AJUSTE = "ajuste", "Ajuste / Corrección"
    TRASLADO = "traslado", "Traslado entre ubicaciones"


class EstadoTemperatura(models.TextChoices):
    CONGELADO = "CONGELADO", "Congelado"
    DESCONGELADO = "DESCONGELADO", "Descongelado"
    FRESCO = "FRESCO", "Fresco"


def clave_de(lote, fecha, ubicacion_id=None):
    limpio = (lote or "").strip()
    dia = fecha.isoformat() if fecha else ""
    if ubicacion_id:
        return f"U{ubicacion_id}|{limpio}|{dia}"
    return f"{limpio}|{dia}"


class Existencia(models.Model):
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="ubicación",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="existencias",
    )
    producto = models.ForeignKey("productos.Producto", related_name="existencias", on_delete=models.PROTECT)
    lote = models.CharField("lote", max_length=40, blank=True)
    fecha_vencimiento = models.DateField("vencimiento", null=True, blank=True)
    codigo_barra = models.CharField("código de barra", max_length=64, blank=True, default="")
    clave = models.CharField(max_length=100)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3, default=0)
    costo_unitario = models.DecimalField("costo unitario", max_digits=12, decimal_places=4, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["producto", "clave"], name="existencia_producto_lote"),
        ]
        ordering = ["producto__nombre", "fecha_vencimiento", "lote"]
        verbose_name = "existencia"
        verbose_name_plural = "existencias"

    def __str__(self):
        return f"{self.producto} {self.cantidad}"

    def save(self, *args, **kwargs):
        self.lote = (self.lote or "").strip()
        self.clave = clave_de(self.lote, self.fecha_vencimiento, self.ubicacion_id)
        super().save(*args, **kwargs)


class Movimiento(TransactionalModelMixin):
    client_uuid = models.UUIDField("UUID cliente", null=True, blank=True, unique=True, db_index=True)
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="ubicación",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="movimientos",
    )
    tipo = models.CharField("tipo", max_length=20, choices=TipoMovimiento.choices)
    producto = models.ForeignKey("productos.Producto", related_name="movimientos", on_delete=models.PROTECT)
    lote = models.CharField("lote", max_length=40, blank=True)
    fecha_vencimiento = models.DateField("vencimiento", null=True, blank=True)
    codigo_barra = models.CharField("código de barra", max_length=64, blank=True, default="")
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    peso_etiqueta = models.DecimalField("peso en etiqueta", max_digits=14, decimal_places=3, null=True, blank=True)
    peso_real = models.DecimalField("peso real", max_digits=14, decimal_places=3, null=True, blank=True)
    estado_temperatura = models.CharField(
        "estado térmico",
        max_length=20,
        choices=EstadoTemperatura.choices,
        null=True,
        blank=True,
        default=None,
    )
    costo_unitario = models.DecimalField("costo unitario", max_digits=12, decimal_places=4, default=0)
    costo_total = models.DecimalField("costo total", max_digits=14, decimal_places=2, default=0)
    nota = models.CharField("nota", max_length=200, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="movimientos_bodega",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "movimiento"
        verbose_name_plural = "movimientos"

    def __str__(self):
        return f"{self.get_tipo_display()} {self.producto}"

    @property
    def diferencia_peso(self):
        if self.peso_real is not None and self.peso_etiqueta is not None:
            return self.peso_real - self.peso_etiqueta
        return None

    def save(self, *args, **kwargs):
        self.lote = (self.lote or "").strip()
        super().save(*args, **kwargs)


class AlertaStockOffline(models.Model):
    mensaje = models.CharField("mensaje", max_length=255)
    producto = models.ForeignKey("productos.Producto", related_name="alertas_stock_offline", on_delete=models.CASCADE)
    factura = models.ForeignKey("facturacion.Factura", related_name="alertas_stock_offline", on_delete=models.CASCADE)
    diferencia = models.DecimalField("diferencia", max_digits=14, decimal_places=3)
    resuelta = models.BooleanField("resuelta", default=False)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "alerta de stock offline"
        verbose_name_plural = "alertas de stock offline"

    def __str__(self):
        return self.mensaje


class EstadoCompra(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    PENDIENTE_BODEGA = "pendiente_bodega", "Pendiente de comprobación en Bodega"
    CONFIRMADA = "confirmada", "Confirmada"
    ANULADA = "anulada", "Anulada"


class CondicionCompra(models.TextChoices):
    CONTADO = "contado", "Contado"
    CREDITO = "credito", "Crédito"


class TipoRetencionFiscal(models.TextChoices):
    NINGUNA = "ninguna", "Sin retención"
    ISR_12_5 = "isr_12_5", "ISR 12.5% (Honorarios / Servicios)"
    ISR_1 = "isr_1", "ISR 1% (Compras / Servicios)"
    ISR_OTRO = "isr_otro", "ISR Otro %"
    ISV_RETENIDO = "isv_retenido", "ISV Retenido"


class Compra(TransactionalModelMixin):
    codigo = models.CharField("código interno", max_length=24, unique=True, blank=True)
    proveedor = models.ForeignKey("libros.Proveedor", related_name="compras_facturas", on_delete=models.PROTECT)
    numero_factura = models.CharField("número de factura proveedor", max_length=60)
    fecha = models.DateField("fecha de factura")
    fecha_vencimiento = models.DateField("fecha de vencimiento", null=True, blank=True)
    condicion_pago = models.CharField(
        "condición de pago",
        max_length=16,
        choices=CondicionCompra.choices,
        default=CondicionCompra.CREDITO,
    )
    ubicacion_destino = models.ForeignKey(
        Ubicacion,
        verbose_name="ubicación de recepción",
        on_delete=models.PROTECT,
        related_name="compras_recibidas",
    )
    estado = models.CharField(
        "estado",
        max_length=24,
        choices=EstadoCompra.choices,
        default=EstadoCompra.PENDIENTE_BODEGA,
    )
    subtotal = models.DecimalField("subtotal", max_digits=14, decimal_places=2, default=0)
    impuesto = models.DecimalField("ISV", max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField("total", max_digits=14, decimal_places=2, default=0)
    tipo_retencion = models.CharField(
        "tipo de retención",
        max_length=24,
        choices=TipoRetencionFiscal.choices,
        default=TipoRetencionFiscal.NINGUNA,
    )
    porcentaje_retencion = models.DecimalField("porcentaje de retención (%)", max_digits=5, decimal_places=2, default=0)
    monto_retencion = models.DecimalField("monto retenido", max_digits=14, decimal_places=2, default=0)
    numero_comprobante_retencion = models.CharField("comprobante de retención SAR", max_length=60, blank=True, default="")
    total_factura_declarado = models.DecimalField(
        "total declarado en factura",
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )
    cestas_facturadas = models.PositiveIntegerField("cestas facturadas", default=0)
    cestas_recibidas = models.PositiveIntegerField("cestas recibidas", null=True, blank=True)
    anomalias_detectadas = models.JSONField("anomalías detectadas", default=list, blank=True)
    aprobada_con_anomalias = models.BooleanField(
        "guardada con anomalías bajo responsabilidad",
        default=False,
    )
    recibido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="compras_comprobadas_bodega",
    )
    recibido_en = models.DateTimeField("comprobada en bodega", null=True, blank=True)
    nota_recepcion = models.TextField("observaciones de recepción física", blank=True, default="")
    tiene_discrepancias = models.BooleanField("tiene discrepancias en recepción", default=False)
    nota = models.CharField("nota", max_length=255, blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="compras_registradas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["proveedor", "numero_factura"],
                name="compra_proveedor_factura_unica",
            )
        ]
        verbose_name = "compra"
        verbose_name_plural = "compras"

    def save(self, *args, **kwargs):
        self.numero_factura = (self.numero_factura or "").strip()
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"CMP-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def neto_a_pagar(self):
        return max(self.total - (self.monto_retencion or Decimal("0.00")), Decimal("0.00"))

    def pagado(self):
        agg = self.pagos.aggregate(m=Sum("monto"), r=Sum("monto_retencion"))
        return (agg["m"] or Decimal("0.00")) + (agg["r"] or Decimal("0.00"))

    def devuelto(self):
        agg = self.devoluciones.filter(estado="confirmada").aggregate(t=Sum("total"))
        return agg["t"] or Decimal("0.00")

    def saldo_pendiente(self):
        if self.estado == EstadoCompra.ANULADA:
            return Decimal("0.00")
        return max(self.neto_a_pagar() - self.pagado() - self.devuelto(), Decimal("0.00"))

    def __str__(self):
        return f"{self.codigo} · {self.proveedor} ({self.numero_factura})"


class CompraLinea(TransactionalModelMixin):
    compra = models.ForeignKey(Compra, related_name="lineas", on_delete=models.CASCADE)
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    costo_unitario = models.DecimalField("costo unitario", max_digits=12, decimal_places=4)
    tasa_impuesto = models.DecimalField("tasa ISV (%)", max_digits=5, decimal_places=2, default=0)
    base_imponible = models.DecimalField("base imponible", max_digits=14, decimal_places=2, default=0)
    impuesto_monto = models.DecimalField("ISV", max_digits=14, decimal_places=2, default=0)
    total_linea = models.DecimalField("total línea", max_digits=14, decimal_places=2, default=0)
    lote = models.CharField("lote", max_length=40, blank=True, default="")
    fecha_vencimiento = models.DateField("vencimiento", null=True, blank=True)
    unidades_facturadas = models.DecimalField("unidades facturadas", max_digits=14, decimal_places=3, default=0)
    peso_libras_facturado = models.DecimalField("peso facturado (lb)", max_digits=14, decimal_places=3, default=0)
    unidades_recibidas = models.DecimalField("unidades recibidas", max_digits=14, decimal_places=3, null=True, blank=True)
    peso_libras_recibido = models.DecimalField("peso recibido (lb)", max_digits=14, decimal_places=3, null=True, blank=True)
    cantidad_recibida = models.DecimalField("cantidad recibida (kardex)", max_digits=14, decimal_places=3, null=True, blank=True)
    lote_recibido = models.CharField("lote recibido", max_length=40, blank=True, default="")
    fecha_vencimiento_recibida = models.DateField("vencimiento recibido", null=True, blank=True)
    discrepancia_nota = models.CharField("nota de discrepancia", max_length=255, blank=True, default="")

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de compra"
        verbose_name_plural = "líneas de compra"


class PagoProveedor(TransactionalModelMixin):
    compra = models.ForeignKey(Compra, related_name="pagos", on_delete=models.PROTECT)
    fecha = models.DateField("fecha de pago")
    forma_pago = models.CharField(
        "forma de pago",
        max_length=20,
        choices=[
            ("efectivo", "Efectivo"),
            ("transferencia", "Transferencia"),
            ("voucher", "Voucher (POS/Tarjeta)"),
            ("deposito", "Depósito"),
            ("cheque", "Cheque"),
        ],
        default="transferencia",
    )
    banco = models.CharField("banco", max_length=40, blank=True, default="")
    monto = models.DecimalField("monto", max_digits=14, decimal_places=2)
    tipo_retencion = models.CharField(
        "tipo de retención",
        max_length=24,
        choices=TipoRetencionFiscal.choices,
        default=TipoRetencionFiscal.NINGUNA,
    )
    porcentaje_retencion = models.DecimalField("porcentaje de retención (%)", max_digits=5, decimal_places=2, default=0)
    monto_retencion = models.DecimalField("monto retenido", max_digits=14, decimal_places=2, default=0)
    numero_comprobante_retencion = models.CharField("comprobante de retención SAR", max_length=60, blank=True, default="")
    referencia = models.CharField("referencia / comprobante", max_length=80, blank=True, default="")
    estado_conciliacion = models.CharField(
        "estado de conciliación",
        max_length=20,
        choices=[("pendiente", "Pendiente"), ("conciliado", "Conciliado"), ("observado", "Observado")],
        default="pendiente",
    )
    comprobante = models.FileField("comprobante", upload_to="comprobantes/proveedores/", null=True, blank=True)
    nota = models.CharField("nota", max_length=200, blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pagos_proveedores",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "pago a proveedor"
        verbose_name_plural = "pagos a proveedores"


class SolicitudAjusteInventario(models.Model):
    existencia = models.ForeignKey(Existencia, related_name="solicitudes_ajuste", on_delete=models.PROTECT)
    cantidad_actual = models.DecimalField("cantidad actual", max_digits=14, decimal_places=3)
    cantidad_propuesta = models.DecimalField("cantidad propuesta", max_digits=14, decimal_places=3)
    motivo = models.TextField("motivo del ajuste")
    estado = models.CharField(
        "estado",
        max_length=24,
        choices=[
            ("pendiente_aprobacion", "Pendiente de aprobación"),
            ("aprobado", "Aprobado"),
            ("rechazado", "Rechazado"),
        ],
        default="pendiente_aprobacion",
    )
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ajustes_solicitados",
    )
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ajustes_resueltos",
    )
    comentario_gerencia = models.TextField("comentario de gerencia", blank=True, default="")
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    resuelto_en = models.DateTimeField("resuelto en", null=True, blank=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "solicitud de ajuste de inventario"
        verbose_name_plural = "solicitudes de ajuste de inventario"

    @property
    def diferencia(self):
        return (self.cantidad_propuesta or Decimal("0")) - (self.cantidad_actual or Decimal("0"))


class EstadoSolicitudReabastecimiento(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente de Gerencia"
    APROBADA = "aprobada", "Aprobada y recibida"
    RECHAZADA = "rechazada", "Rechazada"


class SolicitudReabastecimiento(models.Model):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    punto = models.ForeignKey(
        "clientes.PuntoVenta",
        verbose_name="punto de venta",
        on_delete=models.PROTECT,
        related_name="solicitudes_reabastecimiento",
    )
    estado = models.CharField(
        "estado",
        max_length=24,
        choices=EstadoSolicitudReabastecimiento.choices,
        default=EstadoSolicitudReabastecimiento.PENDIENTE,
    )
    nota = models.CharField("nota", max_length=255, blank=True, default="")
    comentario_gerencia = models.CharField("comentario de gerencia", max_length=255, blank=True, default="")
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reabastecimientos_solicitados",
    )
    decidido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reabastecimientos_decididos",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    decidido_en = models.DateTimeField("decidido en", null=True, blank=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "solicitud de reabastecimiento"
        verbose_name_plural = "solicitudes de reabastecimiento"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"REB-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo} · {self.punto.name} ({self.get_estado_display()})"


class SolicitudReabastecimientoLinea(models.Model):
    solicitud = models.ForeignKey(
        SolicitudReabastecimiento,
        related_name="lineas",
        on_delete=models.CASCADE,
    )
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    cantidad_solicitada = models.DecimalField("cantidad solicitada", max_digits=14, decimal_places=3)
    cantidad_aprobada = models.DecimalField("cantidad aprobada", max_digits=14, decimal_places=3, null=True, blank=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de reabastecimiento"
        verbose_name_plural = "líneas de reabastecimiento"


class TipoKardex(models.TextChoices):
    COMPRA = "compra", "Compra confirmada"
    INGRESO = "ingreso", "Ingreso manual"
    VENTA = "venta", "Venta"
    MERMA = "merma", "Merma autorizada"
    ANULACION = "anulacion", "Anulación de venta"
    COMPENSACION = "compensacion", "Nota de crédito / Compensación"
    TRASLADO_SALIDA = "traslado_salida", "Traslado interno (Salida)"
    TRASLADO_ENTRADA = "traslado_entrada", "Traslado interno (Entrada)"
    AJUSTE_ENTRADA = "ajuste_entrada", "Ajuste de inventario (+)"
    AJUSTE_SALIDA = "ajuste_salida", "Ajuste de inventario (-)"
    DEVOLUCION_PROVEEDOR = "devolucion_proveedor", "Devolución a proveedor"
    DEVOLUCION_CLIENTE = "devolucion_cliente", "Devolución de cliente"


class KardexMovimiento(TransactionalModelMixin):
    fecha = models.DateTimeField("fecha", default=timezone.now, db_index=True)
    producto = models.ForeignKey(
        "productos.Producto",
        verbose_name="producto",
        related_name="kardex_movimientos",
        on_delete=models.PROTECT,
    )
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="ubicación",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="kardex_movimientos",
    )
    documento = models.CharField("documento / referencia", max_length=100, blank=True, default="", db_index=True)
    tipo_movimiento = models.CharField(
        "tipo de movimiento",
        max_length=32,
        choices=TipoKardex.choices,
        db_index=True,
    )
    entrada_cantidad = models.DecimalField("entrada cantidad", max_digits=14, decimal_places=3, default=0)
    entrada_costo_unitario = models.DecimalField("entrada costo unitario", max_digits=12, decimal_places=4, default=0)
    entrada_costo_total = models.DecimalField("entrada costo total", max_digits=14, decimal_places=2, default=0)
    salida_cantidad = models.DecimalField("salida cantidad", max_digits=14, decimal_places=3, default=0)
    salida_costo_unitario = models.DecimalField("salida costo unitario", max_digits=12, decimal_places=4, default=0)
    salida_costo_total = models.DecimalField("salida costo total", max_digits=14, decimal_places=2, default=0)
    saldo_cantidad = models.DecimalField("saldo cantidad", max_digits=14, decimal_places=3, default=0)
    saldo_costo_promedio = models.DecimalField("saldo costo promedio", max_digits=12, decimal_places=4, default=0)
    saldo_valor_total = models.DecimalField("saldo valor total", max_digits=14, decimal_places=2, default=0)
    saldo_ubicacion_cantidad = models.DecimalField("saldo ubicación cantidad", max_digits=14, decimal_places=3, default=0)
    saldo_ubicacion_valor = models.DecimalField("saldo ubicación valor", max_digits=14, decimal_places=2, default=0)
    lote = models.CharField("lote", max_length=40, blank=True, default="")
    nota = models.CharField("nota", max_length=255, blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="kardex_movimientos",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["fecha", "id"]
        indexes = [
            models.Index(fields=["producto", "fecha", "id"]),
            models.Index(fields=["producto", "ubicacion", "fecha", "id"]),
        ]
        verbose_name = "movimiento de kárdex valorizado"
        verbose_name_plural = "movimientos de kárdex valorizado"

    def __str__(self):
        return f"{self.fecha:%Y-%m-%d} · {self.producto} · {self.get_tipo_movimiento_display()}"


class EstadoJornadaBodega(models.TextChoices):
    ABIERTA = "ABIERTA", "Abierta"
    CERRADA = "CERRADA", "Cerrada"


class JornadaBodega(models.Model):
    fecha = models.DateField("fecha", default=timezone.localdate)
    abierta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="abierta por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="jornadas_bodega_abiertas",
    )
    abierta_en = models.DateTimeField("abierta en", auto_now_add=True)
    cerrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="cerrada por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="jornadas_bodega_cerradas",
    )
    cerrada_en = models.DateTimeField("cerrada en", null=True, blank=True)
    estado = models.CharField(
        "estado",
        max_length=16,
        choices=EstadoJornadaBodega.choices,
        default=EstadoJornadaBodega.ABIERTA,
    )

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "jornada de bodega"
        verbose_name_plural = "jornadas de bodega"

    def __str__(self):
        return f"Jornada Bodega {self.fecha:%Y-%m-%d} ({self.estado})"


class StockBodega(models.Model):
    producto = models.ForeignKey(
        "productos.Producto",
        verbose_name="producto",
        related_name="stocks_bodega",
        on_delete=models.CASCADE,
    )
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="bodega / ubicación",
        related_name="stocks_bodega",
        on_delete=models.CASCADE,
    )
    stock_minimo = models.DecimalField("stock mínimo", max_digits=14, decimal_places=3, default=0)
    stock_maximo = models.DecimalField("stock máximo", max_digits=14, decimal_places=3, null=True, blank=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["producto", "ubicacion"],
                name="unique_stock_bodega_producto_ubicacion",
            ),
        ]
        ordering = ["ubicacion__nombre", "producto__nombre"]
        verbose_name = "stock mínimo por bodega"
        verbose_name_plural = "stocks mínimos por bodega"

    def __str__(self):
        return f"{self.producto} @ {self.ubicacion} (mín. {self.stock_minimo})"


class AlertaStockMinimo(models.Model):
    producto = models.ForeignKey(
        "productos.Producto",
        verbose_name="producto",
        related_name="alertas_stock_minimo",
        on_delete=models.CASCADE,
    )
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="bodega / ubicación",
        related_name="alertas_stock_minimo",
        on_delete=models.CASCADE,
    )
    existencia_actual = models.DecimalField("existencia actual", max_digits=14, decimal_places=3, default=0)
    stock_minimo = models.DecimalField("stock mínimo", max_digits=14, decimal_places=3, default=0)
    origen = models.CharField("origen", max_length=32, blank=True, default="")
    referencia = models.CharField("referencia", max_length=80, blank=True, default="")
    mensaje = models.CharField("mensaje", max_length=255)
    resuelta = models.BooleanField("resuelta", default=False)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    resuelta_en = models.DateTimeField("resuelta en", null=True, blank=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "alerta de stock mínimo"
        verbose_name_plural = "alertas de stock mínimo"

    def __str__(self):
        return self.mensaje


class ManifiestoBodegaSeca(models.Model):
    numero_manifiesto = models.CharField("número de manifiesto", max_length=60, unique=True)
    fecha = models.DateField("fecha", default=timezone.localdate)
    proveedor_origen = models.CharField("proveedor / origen", max_length=160)
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="bodega",
        on_delete=models.PROTECT,
        related_name="manifiestos_seca",
    )
    nota = models.CharField("nota", max_length=255, blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="manifiestos_seca_registrados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "manifiesto de bodega seca"
        verbose_name_plural = "manifiestos de bodega seca"

    def save(self, *args, **kwargs):
        self.numero_manifiesto = (self.numero_manifiesto or "").strip()
        self.proveedor_origen = (self.proveedor_origen or "").strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Manifiesto {self.numero_manifiesto} · {self.proveedor_origen}"


class ManifiestoBodegaSecaLinea(models.Model):
    manifiesto = models.ForeignKey(
        ManifiestoBodegaSeca,
        related_name="lineas",
        on_delete=models.CASCADE,
    )
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    costo_unitario = models.DecimalField("costo unitario", max_digits=12, decimal_places=4, default=0)
    lote = models.CharField("lote", max_length=40, blank=True, default="")
    fecha_vencimiento = models.DateField("vencimiento", null=True, blank=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de manifiesto de bodega seca"
        verbose_name_plural = "líneas de manifiesto de bodega seca"


class EstadoConteoFisico(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    EN_CONTEO = "en_conteo", "En conteo"
    CONCILIADO = "conciliado", "Conciliado"
    ANULADO = "anulado", "Anulado"


class ConteoFisico(TransactionalModelMixin):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="ubicación / bodega",
        on_delete=models.PROTECT,
        related_name="conteos_fisicos",
    )
    fecha = models.DateField("fecha", default=timezone.localdate)
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoConteoFisico.choices,
        default=EstadoConteoFisico.BORRADOR,
    )
    modo_ciego = models.BooleanField("modo conteo ciego", default=True)
    nota = models.CharField("nota", max_length=255, blank=True, default="")
    comentario_aprobacion = models.TextField("comentario de aprobación", blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conteos_fisicos_creados",
    )
    cerrado_conteo_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conteos_fisicos_cerrados",
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conteos_fisicos_aprobados",
    )
    cerrado_conteo_en = models.DateTimeField("conteo cerrado en", null=True, blank=True)
    aprobado_en = models.DateTimeField("aprobado en", null=True, blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "conteo físico"
        verbose_name_plural = "conteos físicos"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"CNT-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo} · {self.ubicacion.nombre} ({self.get_estado_display()})"


class ConteoFisicoLinea(models.Model):
    conteo = models.ForeignKey(ConteoFisico, related_name="lineas", on_delete=models.CASCADE)
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    lote = models.CharField("lote", max_length=40, blank=True, default="")
    fecha_vencimiento = models.DateField("vencimiento", null=True, blank=True)
    existencia_sistema = models.DecimalField("existencia sistema", max_digits=14, decimal_places=3, default=0)
    existencia_fisica = models.DecimalField("existencia física", max_digits=14, decimal_places=3, null=True, blank=True)
    diferencia = models.DecimalField("diferencia", max_digits=14, decimal_places=3, default=0)
    costo_unitario = models.DecimalField("costo unitario", max_digits=12, decimal_places=4, default=0)
    valor_diferencia = models.DecimalField("valor diferencia", max_digits=14, decimal_places=2, default=0)
    nota = models.CharField("nota", max_length=200, blank=True, default="")

    class Meta:
        ordering = ["producto__nombre", "id"]
        verbose_name = "línea de conteo físico"
        verbose_name_plural = "líneas de conteo físico"


class EstadoDevolucionCompra(models.TextChoices):
    CONFIRMADA = "confirmada", "Confirmada"
    ANULADA = "anulada", "Anulada"


class DevolucionCompra(TransactionalModelMixin):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    compra = models.ForeignKey(Compra, related_name="devoluciones", on_delete=models.PROTECT)
    proveedor = models.ForeignKey("libros.Proveedor", related_name="devoluciones_compra", on_delete=models.PROTECT)
    ubicacion = models.ForeignKey(Ubicacion, related_name="devoluciones_compra", on_delete=models.PROTECT)
    fecha = models.DateField("fecha", default=timezone.localdate)
    numero_nota_proveedor = models.CharField("número de nota crédito/débito proveedor", max_length=60)
    motivo = models.TextField("motivo de devolución")
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoDevolucionCompra.choices,
        default=EstadoDevolucionCompra.CONFIRMADA,
    )
    subtotal = models.DecimalField("subtotal", max_digits=14, decimal_places=2, default=0)
    impuesto = models.DecimalField("ISV", max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField("total", max_digits=14, decimal_places=2, default=0)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="devoluciones_compra_creadas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "devolución a proveedor"
        verbose_name_plural = "devoluciones a proveedores"

    def save(self, *args, **kwargs):
        self.numero_nota_proveedor = (self.numero_nota_proveedor or "").strip()
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"DVC-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo} · {self.compra.codigo} ({self.numero_nota_proveedor})"


class DevolucionCompraLinea(TransactionalModelMixin):
    devolucion = models.ForeignKey(DevolucionCompra, related_name="lineas", on_delete=models.CASCADE)
    compra_linea = models.ForeignKey(CompraLinea, related_name="devoluciones", on_delete=models.PROTECT)
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    lote = models.CharField("lote", max_length=40, blank=True, default="")
    fecha_vencimiento = models.DateField("vencimiento", null=True, blank=True)
    cantidad = models.DecimalField("cantidad devuelta", max_digits=14, decimal_places=3)
    costo_unitario = models.DecimalField("costo unitario", max_digits=12, decimal_places=4)
    tasa_impuesto = models.DecimalField("tasa ISV (%)", max_digits=5, decimal_places=2, default=0)
    base_imponible = models.DecimalField("base imponible", max_digits=14, decimal_places=2, default=0)
    impuesto_monto = models.DecimalField("ISV", max_digits=14, decimal_places=2, default=0)
    total_linea = models.DecimalField("total línea", max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de devolución a proveedor"
        verbose_name_plural = "líneas de devolución a proveedor"


class EstadoProgramacionPago(models.TextChoices):
    PENDIENTE_APROBACION = "pendiente_aprobacion", "Pendiente de aprobación"
    APROBADO = "aprobado", "Aprobado"
    EJECUTADO = "ejecutado", "Ejecutado"
    RECHAZADO = "rechazado", "Rechazado"


class ProgramacionPagoCxP(TransactionalModelMixin):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    fecha_programada = models.DateField("fecha programada de pago")
    forma_pago = models.CharField(
        "forma de pago",
        max_length=20,
        choices=[
            ("efectivo", "Efectivo"),
            ("transferencia", "Transferencia"),
            ("voucher", "Voucher (POS/Tarjeta)"),
            ("deposito", "Depósito"),
            ("cheque", "Cheque"),
        ],
        default="transferencia",
    )
    banco = models.CharField("banco", max_length=40, blank=True, default="")
    estado = models.CharField(
        "estado",
        max_length=24,
        choices=EstadoProgramacionPago.choices,
        default=EstadoProgramacionPago.PENDIENTE_APROBACION,
    )
    monto_total = models.DecimalField("monto total", max_digits=14, decimal_places=2, default=0)
    nota = models.CharField("nota", max_length=255, blank=True, default="")
    comentario_gerencia = models.TextField("comentario de gerencia", blank=True, default="")
    referencia_ejecucion = models.CharField("referencia de ejecución", max_length=80, blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="programaciones_cxp_creadas",
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="programaciones_cxp_aprobadas",
    )
    ejecutado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="programaciones_cxp_ejecutadas",
    )
    aprobado_en = models.DateTimeField("aprobado en", null=True, blank=True)
    ejecutado_en = models.DateTimeField("ejecutado en", null=True, blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha_programada", "-id"]
        verbose_name = "programación de pago CxP"
        verbose_name_plural = "programaciones de pagos CxP"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"PRG-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo} · {self.fecha_programada} (L {self.monto_total:.2f})"


class ProgramacionPagoCxPLinea(TransactionalModelMixin):
    programacion = models.ForeignKey(ProgramacionPagoCxP, related_name="lineas", on_delete=models.CASCADE)
    compra = models.ForeignKey(Compra, related_name="programaciones_pago", on_delete=models.PROTECT)
    monto_programado = models.DecimalField("monto programado", max_digits=14, decimal_places=2)
    pago_generado = models.OneToOneField(
        PagoProveedor,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="programacion_linea",
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de programación de pago CxP"
        verbose_name_plural = "líneas de programación de pago CxP"


class RegistroTemperatura(models.Model):
    ubicacion = models.ForeignKey(
        Ubicacion,
        verbose_name="ubicación",
        related_name="registros_temperatura",
        on_delete=models.CASCADE,
    )
    temperatura_c = models.DecimalField("temperatura (°C)", max_digits=6, decimal_places=2)
    rango_min = models.DecimalField("rango mínimo (°C)", max_digits=6, decimal_places=2, default=Decimal("-2.00"))
    rango_max = models.DecimalField("rango máximo (°C)", max_digits=6, decimal_places=2, default=Decimal("4.00"))
    fuera_de_rango = models.BooleanField("fuera de rango", default=False)
    observacion = models.CharField("observación", max_length=255, blank=True, default="")
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="registros_temperatura",
    )
    registrado_en = models.DateTimeField("registrado en", auto_now_add=True)

    class Meta:
        ordering = ["-registrado_en", "-id"]
        verbose_name = "registro de temperatura"
        verbose_name_plural = "registros de temperatura"

    def save(self, *args, **kwargs):
        self.fuera_de_rango = bool(self.temperatura_c < self.rango_min or self.temperatura_c > self.rango_max)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ubicacion} · {self.temperatura_c}°C"
