from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from config.models_protection import TransactionalModelMixin


class EstadoFactura(models.TextChoices):
    VIGENTE = "vigente", "Vigente"
    ANULADA = "anulada", "Anulada"


class FormaPago(models.TextChoices):
    EFECTIVO = "efectivo", "Efectivo"
    TRANSFERENCIA = "transferencia", "Transferencia"
    VOUCHER = "voucher", "Voucher (POS/Tarjeta)"
    DEPOSITO = "deposito", "Depósito"
    CHEQUE = "cheque", "Cheque"


class BancoHonduras(models.TextChoices):
    ATLANTIDA = "atlantida", "Banco Atlántida"
    OCCIDENTE = "occidente", "Banco de Occidente"
    CUSCATLAN = "cuscatlan", "Banco Cuscatlán"
    DAVIVIENDA = "davivienda", "Davivienda"
    BAC = "bac", "BAC"
    OTROS = "otros", "Otros"


class MonedaCuenta(models.TextChoices):
    HNL = "HNL", "HNL (Lempiras)"
    USD = "USD", "USD (Dólares)"


class CuentaBancaria(models.Model):
    nombre = models.CharField("nombre", max_length=120)
    banco = models.CharField("banco", max_length=40, choices=BancoHonduras.choices)
    numero_cuenta = models.CharField("número de cuenta", max_length=50)
    moneda = models.CharField("moneda", max_length=8, choices=MonedaCuenta.choices, default=MonedaCuenta.HNL)
    cuenta_contable = models.ForeignKey(
        "libros.CuentaContable",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cuentas_bancarias",
        verbose_name="cuenta contable",
    )
    activa = models.BooleanField("activa", default=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["nombre", "id"]
        verbose_name = "cuenta bancaria"
        verbose_name_plural = "cuentas bancarias"

    def __str__(self):
        return f"{self.nombre} ({self.get_banco_display()} · {self.numero_cuenta})"


class EstadoConciliacion(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente"
    CONCILIADO = "conciliado", "Conciliado"
    OBSERVADO = "observado", "Observado"


class CanalFactura(models.TextChoices):
    PDV = "pdv", "Punto de venta"
    RUTA = "ruta", "Ruta"


class CondicionDocumento(models.TextChoices):
    CONTADO = "contado", "Contado"
    CREDITO = "credito", "Crédito"


class FormaDocumento(models.TextChoices):
    EFECTIVO = "efectivo", "Efectivo"
    TRANSFERENCIA = "transferencia", "Transferencia"
    CHEQUE = "cheque", "Cheque"
    VOUCHER = "voucher", "Voucher (POS/Tarjeta)"
    DEPOSITO = "deposito", "Depósito"
    MIXTO = "mixto", "Mixto"
    CREDITO = "credito", "Crédito"


class TipoFiscal(models.TextChoices):
    FACTURA = "FACTURA", "Factura"
    TALONARIO = "TALONARIO", "Talonario"


class EstadoNota(models.TextChoices):
    VIGENTE = "vigente", "Vigente"


class OrigenFactura(models.TextChoices):
    WEB = "web", "Web"
    ANDROID = "android", "Android"


class EstadoSincronizacion(models.TextChoices):
    SINCRONIZADA = "sincronizada", "Sincronizada"
    FUERA_DE_ORDEN = "fuera_de_orden", "Fuera de orden"
    CONFLICTO_INVENTARIO = "conflicto_inventario", "Conflicto de inventario"


class TipoPrecioLinea(models.TextChoices):
    LISTA = "lista", "Precio de lista"
    ESPECIAL_CLIENTE = "especial_cliente", "Precio especial de cliente"
    DESCUENTO_MANUAL = "descuento_manual", "Descuento manual"


class Factura(TransactionalModelMixin):
    codigo = models.CharField("código", max_length=20, unique=True, blank=True)
    mobile_uuid = models.UUIDField("UUID móvil", null=True, blank=True, unique=True)
    client_uuid = models.UUIDField("UUID cliente", null=True, blank=True, unique=True, db_index=True)
    origen = models.CharField("origen", max_length=16, choices=OrigenFactura.choices, default=OrigenFactura.WEB)
    estado_sincronizacion = models.CharField(
        "estado de sincronización",
        max_length=24,
        choices=EstadoSincronizacion.choices,
        default=EstadoSincronizacion.SINCRONIZADA,
    )
    es_documento_fiscal = models.BooleanField("es documento fiscal", default=False)
    lleva_cai = models.BooleanField("lleva CAI", default=False)
    emitida_local_en = models.DateTimeField("emitida localmente en", null=True, blank=True)
    secuencia_local = models.PositiveIntegerField("secuencia local", null=True, blank=True)
    dispositivo_id = models.CharField("dispositivo", max_length=80, blank=True, default="")
    vehiculo = models.ForeignKey(
        "distribucion.Vehiculo",
        related_name="facturas",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    punto = models.ForeignKey("clientes.PuntoVenta", related_name="facturas", on_delete=models.PROTECT)
    cliente = models.ForeignKey("clientes.Cliente", related_name="facturas", on_delete=models.PROTECT)
    canal = models.CharField("canal", max_length=8, choices=CanalFactura.choices, default=CanalFactura.PDV)
    fecha = models.DateField("fecha")
    fecha_vencimiento = models.DateField("fecha de vencimiento", null=True, blank=True)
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
    no_constancia_exonerada = models.CharField("no. constancia exonerada", max_length=80, blank=True, default="")
    nro_orden_exenta = models.CharField("nro. orden exenta", max_length=80, blank=True, default="")
    registro_sag = models.CharField("registro SAG", max_length=80, blank=True, default="")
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


class FacturaLinea(TransactionalModelMixin):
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
    existencia_pos = models.ForeignKey(
        "bodega.Existencia",
        related_name="facturas_pos",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    codigo_articulo = models.CharField("código del artículo", max_length=32, blank=True, default="")
    descripcion = models.CharField("descripción", max_length=160, blank=True, default="")
    categoria_nombre = models.CharField("categoría", max_length=100, blank=True, default="")
    unidad_medida = models.CharField("unidad de medida", max_length=8, blank=True, default="")
    unidades = models.DecimalField("unidades", max_digits=14, decimal_places=3, default=0)
    libras = models.DecimalField("libras", max_digits=14, decimal_places=3, default=0)
    precio = models.DecimalField("precio", max_digits=12, decimal_places=2)
    precio_lista = models.DecimalField("precio de lista", max_digits=12, decimal_places=2, default=0)
    precio_aplicado = models.DecimalField("precio aplicado", max_digits=12, decimal_places=2, default=0)
    descuento_unitario = models.DecimalField("descuento unitario", max_digits=12, decimal_places=2, default=0)
    descuento_total = models.DecimalField("descuento total", max_digits=14, decimal_places=2, default=0)
    tipo_precio = models.CharField(
        "tipo de precio",
        max_length=24,
        choices=TipoPrecioLinea.choices,
        default=TipoPrecioLinea.LISTA,
    )
    uso_precio_especial = models.BooleanField("usó precio especial de cliente", default=False)
    uso_descuento_manual = models.BooleanField("usó descuento manual", default=False)
    descuento = models.DecimalField("descuento", max_digits=14, decimal_places=2, default=0)
    tasa_impuesto = models.DecimalField("tasa ISV (%)", max_digits=5, decimal_places=2, default=0)
    base_imponible = models.DecimalField("base imponible", max_digits=14, decimal_places=2, default=0)
    impuesto_monto = models.DecimalField("ISV", max_digits=14, decimal_places=2, default=0)
    importe = models.DecimalField("importe", max_digits=14, decimal_places=2)
    costo_unitario = models.DecimalField("costo unitario congelado", max_digits=12, decimal_places=4, default=0)
    costo_total = models.DecimalField("costo total congelado", max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(despacho_linea__isnull=False, carga_linea__isnull=True, existencia_pos__isnull=True)
                    | Q(despacho_linea__isnull=True, carga_linea__isnull=False, existencia_pos__isnull=True)
                    | Q(despacho_linea__isnull=True, carga_linea__isnull=True, existencia_pos__isnull=False)
                ),
                name="factura_linea_un_origen",
            )
        ]
        verbose_name = "línea de factura"
        verbose_name_plural = "líneas de factura"


class Pago(TransactionalModelMixin):
    factura = models.ForeignKey(Factura, related_name="pagos", on_delete=models.CASCADE)
    forma = models.CharField("forma", max_length=20, choices=FormaPago.choices)
    banco = models.CharField("banco", max_length=40, choices=BancoHonduras.choices, blank=True, default="")
    cuenta_bancaria = models.ForeignKey(
        CuentaBancaria,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="pagos",
        verbose_name="cuenta bancaria",
    )
    monto = models.DecimalField("monto", max_digits=12, decimal_places=2)
    referencia = models.CharField("referencia", max_length=80, blank=True)
    numero_recibo = models.CharField("número de recibo", max_length=32, blank=True, default="", db_index=True)
    numero_cheque = models.CharField("número de cheque", max_length=40, blank=True, default="")
    banco_emisor_cheque = models.CharField("banco emisor del cheque", max_length=60, blank=True, default="")
    estado_conciliacion = models.CharField(
        "estado de conciliación",
        max_length=20,
        choices=EstadoConciliacion.choices,
        default=EstadoConciliacion.PENDIENTE,
    )
    comprobante = models.FileField("comprobante", upload_to="comprobantes/clientes/", null=True, blank=True)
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

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.numero_recibo:
            self.numero_recibo = f"REC-{self.pk:05d}"
            super().save(update_fields=["numero_recibo"])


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

    @property
    def rango_desde(self):
        return f"{self.serie}-{self.desde:08d}"

    @property
    def rango_hasta(self):
        return f"{self.serie}-{self.hasta:08d}"

    @property
    def correlativo_actual(self):
        return self.siguiente

    @property
    def correlativo_actual_formateado(self):
        return f"{self.serie}-{self.siguiente:08d}"

    @property
    def fecha_limite_emision(self):
        return self.fecha_limite

    @property
    def facturas_restantes(self):
        return max(0, self.hasta - self.siguiente + 1)

    @property
    def alerta_vencido(self):
        return bool(self.fecha_limite and timezone.localdate() > self.fecha_limite)

    @property
    def alerta_pocas_facturas(self):
        return self.facturas_restantes < 50

    @property
    def alerta_agotado(self):
        return self.facturas_restantes <= 0


class ConfiguracionFiscalEmisor(models.Model):
    nombre_emisor = models.CharField("nombre del emisor", max_length=200, default="DEPOSITO OLANCHITO")
    nombre_comercial = models.CharField("nombre comercial", max_length=200, default="POLLO REY")
    propietario = models.CharField("propietario", max_length=200, default="PROP. ELICEO CASTRO Y FAMILIA")
    direccion = models.TextField(
        "dirección",
        default="BO. EL CENTRO, CALLE PRINCIPAL, LOCAL DE ESQUINA, 1 CUADRA AL NORTE DE LA COTOL, OLANCHITO, YORO",
    )
    telefono = models.CharField("teléfono", max_length=60, default="2446-2493")
    rtn = models.CharField("RTN", max_length=32, default="07051954000776")
    correo = models.EmailField("correo electrónico", max_length=120, default="tamar_1963@yahoo.es")
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="config_fiscal_emisor_actualizada",
    )
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "configuración fiscal del emisor"
        verbose_name_plural = "configuración fiscal del emisor"

    def __str__(self):
        return f"{self.nombre_emisor} ({self.nombre_comercial})"

    @classmethod
    def obtener_activa(cls):
        obj = cls.objects.order_by("id").first()
        if obj is None:
            obj = cls.objects.create()
        return obj


class NotaCredito(TransactionalModelMixin):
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


class NotaCreditoLinea(TransactionalModelMixin):
    nota = models.ForeignKey(NotaCredito, related_name="lineas", on_delete=models.CASCADE)
    factura_linea = models.ForeignKey(FacturaLinea, related_name="acreditaciones", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    importe = models.DecimalField("importe", max_digits=14, decimal_places=2)
    costo_unitario = models.DecimalField("costo unitario revertido", max_digits=12, decimal_places=4, default=0)
    costo_total = models.DecimalField("costo total revertido", max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de nota de crédito"
        verbose_name_plural = "líneas de nota de crédito"


class IncidenteSincronizacion(models.Model):
    mobile_uuid = models.UUIDField("UUID móvil", db_index=True)
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="incidentes_sincronizacion",
    )
    vehiculo = models.ForeignKey(
        "distribucion.Vehiculo",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="incidentes_sincronizacion",
    )
    dispositivo_id = models.CharField("dispositivo", max_length=80, blank=True, default="")
    secuencia_local = models.PositiveIntegerField("secuencia local", null=True, blank=True)
    tipo_conflicto = models.CharField("tipo de conflicto", max_length=40, default="conflicto_inventario")
    mensaje = models.TextField("mensaje")
    payload_json = models.JSONField("payload recibido", default=dict)
    resuelto = models.BooleanField("resuelto", default=False)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "incidente de sincronización"
        verbose_name_plural = "incidentes de sincronización"

    def __str__(self):
        return f"{self.mobile_uuid} · {self.tipo_conflicto}"


class EstadoTurnoCaja(models.TextChoices):
    ABIERTA = "abierta", "Abierta"
    CERRADA = "cerrada", "Cerrada"
    CIERRE_AUTOMATICO_PENDIENTE = (
        "cierre_auto_pendiente",
        "Cierre automático - Pendiente de arqueo/revisión",
    )


DENOMINACIONES_BILLETES = ("500", "200", "100", "50", "20", "10", "5", "2", "1")
DEFAULT_UMBRALES_SENCILLO = {
    "500": 0,
    "200": 0,
    "100": 0,
    "50": 2,
    "20": 5,
    "10": 5,
    "5": 5,
    "2": 5,
    "1": 5,
}


def desglose_vacio():
    data = {d: 0 for d in DENOMINACIONES_BILLETES}
    data["monedas"] = "0.00"
    return data


class TurnoCaja(TransactionalModelMixin):
    punto = models.ForeignKey("clientes.PuntoVenta", related_name="turnos_caja", on_delete=models.PROTECT)
    usuario_apertura = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="cajas_abiertas",
        on_delete=models.PROTECT,
    )
    fecha_apertura = models.DateTimeField("fecha de apertura", auto_now_add=True)
    monto_inicial = models.DecimalField("fondo inicial (efectivo)", max_digits=14, decimal_places=2, default=0)
    desglose_inicial = models.JSONField("desglose inicial de billetes y monedas", default=desglose_vacio, blank=True)
    desglose_actual = models.JSONField("inventario actual de billetes y monedas", default=desglose_vacio, blank=True)
    desglose_cierre = models.JSONField("desglose de cierre (arqueo)", null=True, blank=True)
    estado = models.CharField("estado", max_length=24, choices=EstadoTurnoCaja.choices, default=EstadoTurnoCaja.ABIERTA)
    mantener_abierto_siguiente_dia = models.BooleanField(
        "mantener abierto al siguiente día",
        default=False,
    )
    cierre_automatico = models.BooleanField("cierre automático de jornada", default=False)
    usuario_cierre = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        related_name="cajas_cerradas",
        on_delete=models.SET_NULL,
    )
    fecha_cierre = models.DateTimeField("fecha de cierre", null=True, blank=True)
    efectivo_esperado = models.DecimalField("efectivo esperado", max_digits=14, decimal_places=2, default=0)
    efectivo_contado = models.DecimalField("efectivo contado (arqueo)", max_digits=14, decimal_places=2, null=True, blank=True)
    transferencias_verificadas = models.DecimalField("transferencias bancarias", max_digits=14, decimal_places=2, default=0)
    diferencia_efectivo = models.DecimalField("diferencia de efectivo", max_digits=14, decimal_places=2, default=0)
    notas_cierre = models.TextField("notas de cierre", blank=True, default="")

    class Meta:
        ordering = ["-fecha_apertura", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["punto"],
                condition=Q(estado="abierta"),
                name="unique_turno_caja_abierta_por_punto",
            ),
        ]
        verbose_name = "turno de caja"
        verbose_name_plural = "turnos de caja"

    def __str__(self):
        return f"Caja {self.punto.name} #{self.pk} ({self.get_estado_display()})"


class UmbralDenominacion(models.Model):
    punto = models.ForeignKey(
        "clientes.PuntoVenta",
        null=True,
        blank=True,
        related_name="umbrales_denominacion",
        on_delete=models.CASCADE,
    )
    denominacion = models.CharField("denominación (L)", max_length=8)
    cantidad_minima = models.PositiveIntegerField("cantidad mínima de billetes", default=5)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["punto_id", "denominacion"]
        constraints = [
            models.UniqueConstraint(
                fields=["punto", "denominacion"],
                name="umbral_punto_denominacion",
            ),
        ]
        verbose_name = "umbral mínimo de denominación"
        verbose_name_plural = "umbrales mínimos de denominaciones"

    def __str__(self):
        alcance = self.punto.name if self.punto_id else "Global"
        return f"{alcance} · L {self.denominacion} >= {self.cantidad_minima}"


class MovimientoCaja(TransactionalModelMixin):
    client_uuid = models.UUIDField("UUID cliente", null=True, blank=True, unique=True, db_index=True)
    turno = models.ForeignKey(TurnoCaja, related_name="movimientos", on_delete=models.CASCADE)
    tipo = models.CharField(
        "tipo",
        max_length=24,
        choices=[
            ("ingreso_venta", "Ingreso por venta"),
            ("abono_cxc", "Abono de cliente (CxC)"),
            ("egreso", "Egreso de caja"),
            ("ajuste_cambio", "Cambio / Reposición de sencillo"),
        ],
    )
    forma = models.CharField("forma", max_length=20, choices=FormaPago.choices)
    monto = models.DecimalField("monto", max_digits=14, decimal_places=2)
    desglose_entrada = models.JSONField("billetes recibidos", default=dict, blank=True)
    desglose_salida = models.JSONField("billetes entregados (vuelto/egreso)", default=dict, blank=True)
    factura = models.ForeignKey(Factura, null=True, blank=True, on_delete=models.SET_NULL, related_name="movimientos_caja")
    pago = models.ForeignKey(Pago, null=True, blank=True, on_delete=models.SET_NULL, related_name="movimientos_caja")
    referencia = models.CharField("referencia", max_length=80, blank=True, default="")
    nota = models.CharField("nota", max_length=200, blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="movimientos_caja",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "movimiento de caja"
        verbose_name_plural = "movimientos de caja"


class EstadoDevolucionCliente(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente de Gerencia"
    RESUELTA = "resuelta", "Resuelta"
    RECHAZADA = "rechazada", "Rechazada"


class DecisionDevolucionCliente(models.TextChoices):
    CAMBIO_MISMO_PRODUCTO = "cambio_mismo_producto", "Cambiar por el mismo producto"
    CAMBIO_OTRO_PRODUCTO = "cambio_otro_producto", "Cambiar por otro producto equivalente"
    DEVOLVER_DINERO = "devolver_dinero", "Devolver dinero (Nota de Crédito / Reembolso)"


class DestinoProductoDevuelto(models.TextChoices):
    REINGRESO_INVENTARIO = "reingreso_inventario", "Reingresar a inventario (buen estado)"
    PERDIDA_MERMA = "perdida_merma", "Registrar como pérdida / merma"


class DevolucionCliente(TransactionalModelMixin):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    factura = models.ForeignKey(Factura, related_name="devoluciones_cliente", on_delete=models.PROTECT)
    cliente = models.ForeignKey("clientes.Cliente", related_name="devoluciones_cliente", on_delete=models.PROTECT)
    fecha_solicitud = models.DateField("fecha de solicitud", default=timezone.localdate)
    es_dia_diferente = models.BooleanField("es día diferente a la factura", default=False)
    motivo = models.TextField("motivo de devolución")
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoDevolucionCliente.choices,
        default=EstadoDevolucionCliente.PENDIENTE,
    )
    decision = models.CharField(
        "decisión de gerencia",
        max_length=32,
        choices=DecisionDevolucionCliente.choices,
        blank=True,
        default="",
    )
    destino_producto = models.CharField(
        "destino del producto devuelto",
        max_length=24,
        choices=DestinoProductoDevuelto.choices,
        default=DestinoProductoDevuelto.PERDIDA_MERMA,
    )
    tratamiento_contable = models.CharField("tratamiento contable", max_length=32, blank=True, default="")
    forma_reembolso = models.CharField("forma de reembolso", max_length=24, blank=True, default="")
    banco_reembolso = models.CharField("banco de reembolso", max_length=40, blank=True, default="")
    monto_devuelto = models.DecimalField("monto devuelto", max_digits=14, decimal_places=2, default=0)
    producto_reemplazo = models.ForeignKey(
        "productos.Producto",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reemplazos_devoluciones",
    )
    cantidad_reemplazo = models.DecimalField("cantidad reemplazo", max_digits=14, decimal_places=3, default=0)
    monto_reemplazo = models.DecimalField("monto reemplazo", max_digits=14, decimal_places=2, default=0)
    nota_credito = models.ForeignKey(
        NotaCredito,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="devoluciones_origen",
    )
    comentario_gerencia = models.TextField("comentario de gerencia", blank=True, default="")
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="devoluciones_cliente_solicitadas",
    )
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="devoluciones_cliente_resueltas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    resuelto_en = models.DateTimeField("resuelto en", null=True, blank=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "devolución de cliente"
        verbose_name_plural = "devoluciones de clientes"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"DCL-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo} · {self.factura.codigo} ({self.get_estado_display()})"


class DevolucionClienteLinea(TransactionalModelMixin):
    devolucion = models.ForeignKey(DevolucionCliente, related_name="lineas", on_delete=models.CASCADE)
    factura_linea = models.ForeignKey(FacturaLinea, related_name="devoluciones_cliente", on_delete=models.PROTECT)
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    precio_unitario = models.DecimalField("precio unitario", max_digits=12, decimal_places=2)
    importe = models.DecimalField("importe", max_digits=14, decimal_places=2)
    costo_unitario = models.DecimalField("costo unitario", max_digits=12, decimal_places=4, default=0)
    costo_total = models.DecimalField("costo total", max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de devolución de cliente"
        verbose_name_plural = "líneas de devolución de cliente"


class CategoriaGastoCajaChica(models.TextChoices):
    COMBUSTIBLE = "combustible", "Combustible y lubricantes"
    PAPELERIA = "papeleria", "Papelería y útiles de oficina"
    LIMPIEZA = "limpieza", "Limpieza y aseo"
    VIATICOS = "viaticos", "Viáticos y alimentación"
    MANTENIMIENTO = "mantenimiento", "Mantenimiento y reparaciones"
    SERVICIOS_BASICOS = "servicios_basicos", "Servicios básicos"
    OTROS = "otros", "Otros gastos generales"


class EstadoReposicionCajaChica(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente de aprobación"
    APROBADA = "aprobada", "Aprobada y contabilizada"
    RECHAZADA = "rechazada", "Rechazada"


class FondoCajaChica(models.Model):
    nombre = models.CharField("nombre", max_length=120)
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="fondos_caja_chica",
        on_delete=models.PROTECT,
    )
    monto_fijo = models.DecimalField("monto fijo", max_digits=14, decimal_places=2)
    saldo_actual = models.DecimalField("saldo actual", max_digits=14, decimal_places=2)
    cuenta_contable = models.ForeignKey(
        "libros.CuentaContable",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="fondos_caja_chica",
    )
    activo = models.BooleanField("activo", default=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-activo", "nombre", "id"]
        verbose_name = "fondo de caja chica"
        verbose_name_plural = "fondos de caja chica"

    def __str__(self):
        return f"{self.nombre} (L {self.saldo_actual:.2f} / L {self.monto_fijo:.2f})"


class ReposicionCajaChica(TransactionalModelMixin):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    fondo = models.ForeignKey(FondoCajaChica, related_name="reposiciones", on_delete=models.PROTECT)
    fecha = models.DateField("fecha", default=timezone.localdate)
    monto_repuesto = models.DecimalField("monto repuesto", max_digits=14, decimal_places=2)
    banco_origen = models.CharField(
        "banco de origen",
        max_length=40,
        choices=BancoHonduras.choices,
        blank=True,
        default="",
    )
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoReposicionCajaChica.choices,
        default=EstadoReposicionCajaChica.PENDIENTE,
    )
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reposiciones_caja_chica_solicitadas",
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reposiciones_caja_chica_aprobadas",
    )
    aprobado_en = models.DateTimeField("aprobado en", null=True, blank=True)
    partida_contable = models.ForeignKey(
        "libros.PartidaContable",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reposiciones_caja_chica",
    )
    observacion = models.TextField("observación", blank=True, default="")
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "reposición de caja chica"
        verbose_name_plural = "reposiciones de caja chica"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"RCC-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo or self.pk} · {self.fondo.nombre} (L {self.monto_repuesto:.2f})"


class EgresoCajaChica(TransactionalModelMixin):
    fondo = models.ForeignKey(FondoCajaChica, related_name="egresos", on_delete=models.PROTECT)
    fecha = models.DateField("fecha", default=timezone.localdate)
    concepto = models.CharField("concepto", max_length=200)
    monto = models.DecimalField("monto", max_digits=14, decimal_places=2)
    comprobante_ref = models.CharField("comprobante / referencia", max_length=80, blank=True, default="")
    categoria_gasto = models.CharField(
        "categoría de gasto",
        max_length=32,
        choices=CategoriaGastoCajaChica.choices,
        default=CategoriaGastoCajaChica.OTROS,
    )
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="egresos_caja_chica",
    )
    repuesto = models.BooleanField("repuesto", default=False)
    reposicion = models.ForeignKey(
        ReposicionCajaChica,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="egresos_cubiertos",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "egreso de caja chica"
        verbose_name_plural = "egresos de caja chica"

    def __str__(self):
        return f"{self.fecha} · {self.concepto} (L {self.monto:.2f})"


class EstadoExtractoBancario(models.TextChoices):
    ABIERTO = "abierto", "Abierto"
    CONCILIADO = "conciliado", "Conciliado"


class TipoMovimientoExtracto(models.TextChoices):
    CREDITO = "credito", "Crédito (Ingreso)"
    DEBITO = "debito", "Débito (Egreso)"


class ExtractoBancario(TransactionalModelMixin):
    banco = models.CharField("banco", max_length=40, choices=BancoHonduras.choices)
    periodo_mes = models.PositiveSmallIntegerField("mes del periodo")
    periodo_anio = models.PositiveSmallIntegerField("año del periodo")
    saldo_inicial_banco = models.DecimalField("saldo inicial banco", max_digits=14, decimal_places=2, default=0)
    saldo_final_banco = models.DecimalField("saldo final banco", max_digits=14, decimal_places=2, default=0)
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoExtractoBancario.choices,
        default=EstadoExtractoBancario.ABIERTO,
    )
    nombre_archivo = models.CharField("archivo importado", max_length=200, blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="extractos_bancarios_creados",
    )
    cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="extractos_bancarios_cerrados",
    )
    cerrado_en = models.DateTimeField("cerrado en", null=True, blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-periodo_anio", "-periodo_mes", "-id"]
        verbose_name = "extracto bancario"
        verbose_name_plural = "extractos bancarios"

    def __str__(self):
        return f"{self.get_banco_display()} {self.periodo_mes:02d}/{self.periodo_anio}"


class LineaExtractoBancario(TransactionalModelMixin):
    extracto = models.ForeignKey(ExtractoBancario, related_name="lineas", on_delete=models.CASCADE)
    fecha = models.DateField("fecha")
    descripcion = models.CharField("descripción", max_length=255)
    referencia = models.CharField("referencia", max_length=100, blank=True, default="")
    monto = models.DecimalField("monto", max_digits=14, decimal_places=2)
    tipo = models.CharField("tipo", max_length=16, choices=TipoMovimientoExtracto.choices)
    conciliado = models.BooleanField("conciliado", default=False)
    pago_vinculado = models.ForeignKey(
        Pago,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="lineas_extracto",
    )
    pago_proveedor_vinculado = models.ForeignKey(
        "bodega.PagoProveedor",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="lineas_extracto",
    )
    nota_conciliacion = models.CharField("nota de conciliación", max_length=200, blank=True, default="")
    conciliado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="lineas_extracto_conciliadas",
    )
    conciliado_en = models.DateTimeField("conciliado en", null=True, blank=True)

    class Meta:
        ordering = ["fecha", "id"]
        verbose_name = "línea de extracto bancario"
        verbose_name_plural = "líneas de extracto bancario"

    def __str__(self):
        return f"{self.fecha} · {self.tipo} L {self.monto:.2f}"
