from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from config.models_protection import TransactionalModelMixin


class Ruta(models.Model):
    codigo = models.CharField("código", max_length=32, unique=True)
    nombre = models.CharField("nombre", max_length=80, unique=True)
    descripcion = models.CharField("zona / descripción", max_length=200, blank=True, default="")
    activa = models.BooleanField("activa", default=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "ruta"
        verbose_name_plural = "rutas"

    def __str__(self):
        return self.nombre


class TipoVehiculo(models.TextChoices):
    CAMION = "camion", "Camión"
    MOTOCARGA = "motocarga", "Motocarga"
    MONTACARGAS = "montacargas", "Montacargas"
    PICKUP = "pickup", "Pick-up"
    PANEL = "panel", "Panel"
    OTRO = "otro", "Otro"


class Vehiculo(models.Model):
    codigo = models.CharField("código", max_length=32, unique=True)
    nombre = models.CharField("nombre", max_length=80)
    tipo = models.CharField("tipo", max_length=32, default=TipoVehiculo.CAMION)
    placa = models.CharField("placa / identificador", max_length=32, blank=True, default="")
    ruta_predeterminada = models.CharField(
        "ruta predeterminada",
        max_length=32,
        blank=True,
        default="olanchito",
    )
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="vehiculos",
    )
    activo = models.BooleanField("activo", default=True)
    kilometraje_actual = models.PositiveIntegerField("kilometraje actual", default=0)
    en_mantenimiento = models.BooleanField("en mantenimiento", default=False)
    motivo_mantenimiento = models.CharField("motivo de mantenimiento / taller", max_length=240, blank=True, default="")
    mantenimiento_desde = models.DateTimeField("en mantenimiento desde", null=True, blank=True)

    class Meta:
        ordering = ["codigo"]
        verbose_name = "vehículo"
        verbose_name_plural = "vehículos"

    def get_tipo_display(self) -> str:
        cleaned = (self.tipo or "").strip()
        if not cleaned:
            return "Otro"
        return dict(TipoVehiculo.choices).get(cleaned, cleaned.replace("_", " ").strip().title())

    def __str__(self):
        return self.nombre


class EstadoCarga(models.TextChoices):
    SOLICITADA = "solicitada", "Solicitada"
    PENDIENTE_APROBACION = "pendiente_aprobacion", "Pendiente de aprobación"
    APROBADA = "aprobada", "Aprobada por gerencia"
    PENDIENTE_CHEQUEO_SALIDA = "pendiente_chequeo_salida", "Pendiente de chequeo de salida"
    CONFIRMADA = "confirmada", "Lista para salir"
    EN_RUTA = "en_ruta", "En ruta"
    REGRESO_PENDIENTE_CHEQUEO = "regreso_pendiente_chequeo", "Regreso pendiente de chequeo"
    PENDIENTE_CONFIRMACION_REGRESO = (
        "pendiente_confirmacion_regreso",
        "Pendiente confirmación de regreso y revisión de carga",
    )
    PENDIENTE_AUTORIZACION_CIERRE = "pendiente_autorizacion_cierre", "Pendiente autorización de Gerencia"
    CERRADA = "cerrada", "Cerrada"
    CANCELADA = "cancelada", "Cancelada"


class ModalidadJornada(models.TextChoices):
    RUTA_COMERCIAL = "ruta_comercial", "Ruta comercial (vendedor)"
    ENCARGO_GERENCIA = "encargo_gerencia", "Encargo de gerencia"
    MIXTA = "mixta", "Jornada mixta"


class Carga(models.Model):
    vehiculo = models.ForeignKey(Vehiculo, related_name="cargas", on_delete=models.PROTECT)
    fecha = models.DateField("fecha")
    nota = models.CharField("nota", max_length=200, blank=True)
    estado = models.CharField(
        "estado",
        max_length=32,
        choices=EstadoCarga.choices,
        default=EstadoCarga.CONFIRMADA,
    )
    modalidad_jornada = models.CharField(
        "modalidad de jornada",
        max_length=24,
        choices=ModalidadJornada.choices,
        default=ModalidadJornada.RUTA_COMERCIAL,
    )
    ruta_autorizada = models.CharField(
        "ruta autorizada",
        max_length=32,
        blank=True,
        default="",
    )
    zona_codigo = models.CharField(
        "zona de ruta",
        max_length=32,
        blank=True,
        default="",
    )
    origen = models.CharField("origen", max_length=16, default="web")
    mobile_uuid = models.UUIDField("UUID móvil", null=True, blank=True, unique=True)
    finish_uuid = models.UUIDField("UUID de finalización", null=True, blank=True, unique=True)
    confirmada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cargas_confirmadas",
    )
    confirmada_en = models.DateTimeField("confirmada en", null=True, blank=True)
    chequeo_salida_aprobado = models.BooleanField("chequeo de salida aprobado", default=False)
    chequeo_salida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="chequeos_salida_aprobados",
    )
    chequeo_salida_en = models.DateTimeField("chequeo de salida aprobado en", null=True, blank=True)
    regreso_declarado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="regresos_declarados",
    )
    regreso_declarado_en = models.DateTimeField("regreso declarado en", null=True, blank=True)
    declaracion_regreso = models.JSONField("declaración de regreso del vendedor", null=True, blank=True)
    mantener_abierto_siguiente_dia = models.BooleanField(
        "mantener abierto al siguiente día",
        default=False,
    )
    cierre_automatico = models.BooleanField("cierre automático de jornada", default=False)
    cierre_automatico_en = models.DateTimeField("cierre automático en", null=True, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cargas_armadas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "carga"
        verbose_name_plural = "cargas"

    def __str__(self):
        return f"{self.vehiculo} {self.fecha}"


class Despacho(models.Model):
    carga = models.ForeignKey(Carga, related_name="despachos", on_delete=models.CASCADE)
    punto = models.ForeignKey("clientes.PuntoVenta", related_name="despachos", on_delete=models.PROTECT)
    nota = models.CharField("nota", max_length=200, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="despachos_hechos",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["carga", "punto"], name="despacho_carga_punto"),
        ]
        ordering = ["punto__sort_order", "punto__name"]
        verbose_name = "despacho"
        verbose_name_plural = "despachos"

    def __str__(self):
        return f"{self.carga} → {self.punto}"


class DespachoLinea(models.Model):
    despacho = models.ForeignKey(Despacho, related_name="lineas", on_delete=models.CASCADE)
    linea = models.ForeignKey("CargaLinea", related_name="repartos", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de despacho"
        verbose_name_plural = "líneas de despacho"


class Retorno(models.Model):
    carga = models.OneToOneField(Carga, related_name="retorno", on_delete=models.PROTECT)
    nota = models.CharField("nota", max_length=200, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="retornos_hechos",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        verbose_name = "regreso"
        verbose_name_plural = "regresos"

    def __str__(self):
        return f"Regreso {self.carga}"


class RetornoLinea(models.Model):
    retorno = models.ForeignKey(Retorno, related_name="lineas", on_delete=models.CASCADE)
    linea = models.OneToOneField("CargaLinea", related_name="retorno_linea", on_delete=models.PROTECT)
    regresado = models.DecimalField("regresó en buen estado", max_digits=14, decimal_places=3)
    danado = models.DecimalField("dañado", max_digits=14, decimal_places=3)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de regreso"
        verbose_name_plural = "líneas de regreso"


class CargaLinea(models.Model):
    carga = models.ForeignKey(Carga, related_name="lineas", on_delete=models.CASCADE)
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    lote = models.CharField("lote", max_length=40, blank=True)
    fecha_vencimiento = models.DateField("vencimiento", null=True, blank=True)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de carga"
        verbose_name_plural = "líneas de carga"


class TipoMovimientoVehiculo(models.TextChoices):
    CARGA_BODEGA = "carga_bodega", "Carga desde bodega"
    VENTA_RUTA = "venta_ruta", "Venta en ruta"
    RETORNO = "retorno", "Retorno a bodega"


class MovimientoVehiculo(models.Model):
    vehiculo = models.ForeignKey(Vehiculo, related_name="movimientos_inventario", on_delete=models.PROTECT)
    carga = models.ForeignKey(Carga, related_name="movimientos_vehiculo", null=True, blank=True, on_delete=models.SET_NULL)
    producto = models.ForeignKey("productos.Producto", related_name="movimientos_vehiculo", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)
    unidad = models.CharField("unidad", max_length=16, blank=True, default="")
    tipo = models.CharField("tipo de movimiento", max_length=20, choices=TipoMovimientoVehiculo.choices)
    factura = models.ForeignKey(
        "facturacion.Factura",
        related_name="movimientos_vehiculo",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="movimientos_vehiculo",
    )
    secuencia_local = models.PositiveIntegerField("secuencia local", null=True, blank=True)
    fecha = models.DateTimeField("fecha")
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "movimiento de vehículo"
        verbose_name_plural = "movimientos de vehículo"

    def __str__(self):
        return f"{self.vehiculo} · {self.get_tipo_display()} · {self.producto} ({self.cantidad})"


class EstadoSolicitudCarga(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    PENDIENTE_APROBACION = "pendiente_aprobacion", "Pendiente de aprobación"
    APROBADA = "aprobada", "Aprobada por gerencia"
    RECHAZADA = "rechazada", "Rechazada"
    EN_PREPARACION = "en_preparacion", "En preparación"
    PENDIENTE_CHEQUEO_BODEGA = "pendiente_chequeo_bodega", "Pendiente chequeo de bodega"
    LISTA_PARA_SALIDA = "lista_para_salida", "Lista para salida"
    DESPACHADA = "despachada", "Despachada"
    CANCELADA = "cancelada", "Cancelada"


class SolicitudCarga(models.Model):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    mobile_uuid = models.UUIDField("UUID móvil", null=True, blank=True, unique=True)
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor solicitante",
        related_name="solicitudes_carga",
        on_delete=models.PROTECT,
    )
    vehiculo = models.ForeignKey(Vehiculo, related_name="solicitudes_carga", on_delete=models.PROTECT)
    ruta_solicitada = models.CharField(
        "ruta solicitada",
        max_length=32,
        choices=[("olanchito", "Olanchito"), ("valle_arriba", "Valle Arriba")],
    )
    ruta_aprobada = models.CharField(
        "ruta aprobada",
        max_length=32,
        blank=True,
        default="",
        choices=[("olanchito", "Olanchito"), ("valle_arriba", "Valle Arriba")],
    )
    modalidad_jornada = models.CharField(
        "tipo de trabajo",
        max_length=24,
        choices=ModalidadJornada.choices,
        default=ModalidadJornada.RUTA_COMERCIAL,
    )
    fecha_solicitada = models.DateField("fecha solicitada")
    observaciones = models.TextField("observaciones", blank=True)
    estado = models.CharField(
        "estado",
        max_length=32,
        choices=EstadoSolicitudCarga.choices,
        default=EstadoSolicitudCarga.PENDIENTE_APROBACION,
    )
    instrucciones_gerencia = models.TextField("instrucciones de gerencia", blank=True)
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitudes_carga_aprobadas",
    )
    aprobado_en = models.DateTimeField("aprobado en", null=True, blank=True)
    chequeado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitudes_carga_chequeadas",
    )
    chequeado_en = models.DateTimeField("chequeado en", null=True, blank=True)
    notas_bodega = models.TextField("observaciones de bodega", blank=True)
    carga = models.OneToOneField(
        Carga,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="solicitud_origen",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-fecha_solicitada", "-id"]
        verbose_name = "solicitud de carga"
        verbose_name_plural = "solicitudes de carga"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"SOL-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo} · {self.vehiculo} ({self.get_estado_display()})"


class EstadoSolicitudProductoEspecial(models.TextChoices):
    PENDIENTE = "PENDIENTE", "Pendiente"
    DISPONIBLE_EN_BODEGA = "DISPONIBLE_EN_BODEGA", "Disponible en Bodega"
    PROGRAMADO = "PROGRAMADO", "Programado"
    RECHAZADO = "RECHAZADO", "Rechazado"


class SolicitudProductoEspecial(models.Model):
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor",
        related_name="solicitudes_producto_especial",
        on_delete=models.PROTECT,
    )
    producto = models.ForeignKey(
        "productos.Producto",
        verbose_name="producto",
        null=True,
        blank=True,
        related_name="solicitudes_especiales",
        on_delete=models.SET_NULL,
    )
    producto_descripcion = models.CharField("descripción del producto", max_length=200, blank=True)
    cantidad_solicitada = models.DecimalField("cantidad solicitada", max_digits=14, decimal_places=3, default=1)
    nota_vendedor = models.TextField("nota del vendedor", blank=True)
    estado = models.CharField(
        "estado",
        max_length=24,
        choices=EstadoSolicitudProductoEspecial.choices,
        default=EstadoSolicitudProductoEspecial.PENDIENTE,
    )
    respuesta_gerencia = models.TextField("respuesta de gerencia", blank=True)
    fecha_disponibilidad = models.DateField("fecha de disponibilidad", null=True, blank=True)
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="resuelto por",
        null=True,
        blank=True,
        related_name="solicitudes_producto_resueltas",
        on_delete=models.SET_NULL,
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "solicitud de producto especial"
        verbose_name_plural = "solicitudes de productos especiales"

    def __str__(self):
        label = self.producto.nombre if self.producto_id else (self.producto_descripcion or "Producto")
        return f"#{self.pk} · {label} ({self.get_estado_display()})"


class SolicitudCargaLinea(models.Model):
    solicitud = models.ForeignKey(SolicitudCarga, related_name="lineas", on_delete=models.CASCADE)
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    cantidad_solicitada = models.DecimalField("cantidad solicitada", max_digits=14, decimal_places=3)
    cantidad_aprobada = models.DecimalField("cantidad aprobada", max_digits=14, decimal_places=3, null=True, blank=True)
    cantidad_preparada = models.DecimalField("cantidad preparada por bodega", max_digits=14, decimal_places=3, null=True, blank=True)
    observacion = models.CharField("observación", max_length=200, blank=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "línea de solicitud de carga"
        verbose_name_plural = "líneas de solicitud de carga"


class EstadoEncargo(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente"
    RECIBIDO = "recibido", "Recibido por vendedor"
    EN_EJECUCION = "en_ejecucion", "En ejecución"
    COMPLETADO = "completado", "Completado"
    NO_COMPLETADO = "no_completado", "No completado"
    CANCELADO = "cancelado", "Cancelado"


class EncargoGerencia(models.Model):
    codigo = models.CharField("código", max_length=24, unique=True, blank=True)
    asunto = models.CharField("asunto", max_length=160)
    descripcion = models.TextField("descripción", blank=True)
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor responsable",
        related_name="encargos_recibidos",
        on_delete=models.PROTECT,
    )
    vehiculo = models.ForeignKey(
        Vehiculo,
        null=True,
        blank=True,
        related_name="encargos",
        on_delete=models.SET_NULL,
    )
    ruta_destino = models.CharField("ruta o destino", max_length=120, blank=True)
    fecha_prevista = models.DateField("fecha prevista")
    instrucciones = models.TextField("instrucciones", blank=True)
    observaciones = models.TextField("observaciones", blank=True)
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=EstadoEncargo.choices,
        default=EstadoEncargo.PENDIENTE,
    )
    resultado_vendedor = models.TextField("resultado reportado por vendedor", blank=True)
    recibido_en = models.DateTimeField("recibido en", null=True, blank=True)
    completado_en = models.DateTimeField("completado en", null=True, blank=True)
    asignado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="encargos_asignados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-fecha_prevista", "-id"]
        verbose_name = "encargo de gerencia"
        verbose_name_plural = "encargos de gerencia"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"ENC-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def __str__(self):
        return f"{self.codigo} · {self.asunto}"


class EncargoLinea(models.Model):
    encargo = models.ForeignKey(EncargoGerencia, related_name="lineas", on_delete=models.CASCADE)
    producto = models.ForeignKey("productos.Producto", on_delete=models.PROTECT)
    cantidad = models.DecimalField("cantidad", max_digits=14, decimal_places=3)

    class Meta:
        ordering = ["id"]
        verbose_name = "producto de encargo"
        verbose_name_plural = "productos de encargo"


class HistorialTransicion(models.Model):
    entidad = models.CharField("entidad", max_length=32)  # carga, solicitud_carga, encargo
    entidad_id = models.PositiveIntegerField("ID de entidad", db_index=True)
    estado_anterior = models.CharField("estado anterior", max_length=40, blank=True)
    estado_nuevo = models.CharField("estado nuevo", max_length=40)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="transiciones_distribucion",
    )
    origen = models.CharField("origen", max_length=16, default="web")
    operacion_uuid = models.CharField("ID de operación", max_length=64, blank=True, default="")
    observaciones = models.TextField("observaciones", blank=True)
    fecha_hora = models.DateTimeField("fecha y hora", auto_now_add=True)

    class Meta:
        ordering = ["-fecha_hora", "-id"]
        verbose_name = "historial de transición"
        verbose_name_plural = "historial de transiciones"

    def __str__(self):
        return f"{self.entidad}#{self.entidad_id}: {self.estado_anterior} → {self.estado_nuevo}"


class LiquidacionRuta(TransactionalModelMixin):
    carga = models.OneToOneField(Carga, related_name="liquidacion", on_delete=models.PROTECT)
    efectivo_esperado = models.DecimalField("efectivo esperado", max_digits=14, decimal_places=2, default=0)
    transferencias_esperadas = models.DecimalField("transferencias esperadas", max_digits=14, decimal_places=2, default=0)
    efectivo_entregado = models.DecimalField("efectivo entregado", max_digits=14, decimal_places=2, default=0)
    transferencias_reportadas = models.DecimalField("transferencias reportadas", max_digits=14, decimal_places=2, default=0)
    diferencia_monetaria = models.DecimalField("diferencia monetaria", max_digits=14, decimal_places=2, default=0)
    tiene_diferencia_fisica = models.BooleanField("tiene diferencia física/dañado", default=False)
    detalle_diferencia_fisica = models.TextField("detalle diferencia física", blank=True, default="")
    observaciones = models.TextField("observaciones", blank=True, default="")
    estado = models.CharField(
        "estado",
        max_length=24,
        choices=[
            ("pendiente_aprobacion", "Pendiente de aprobación de Gerencia"),
            ("aprobada", "Aprobada y cerrada"),
            ("rechazada", "Rechazada por Gerencia"),
        ],
        default="pendiente_aprobacion",
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="liquidaciones_creadas",
    )
    autorizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="liquidaciones_autorizadas",
    )
    autorizado_en = models.DateTimeField("autorizado en", null=True, blank=True)
    motivo_gerencia = models.TextField("comentario de gerencia", blank=True, default="")
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "liquidación de ruta"
        verbose_name_plural = "liquidaciones de ruta"

    def __str__(self):
        return f"Liquidación Carga #{self.carga_id} ({self.get_estado_display()})"


class ConfiguracionRutaVendedor(models.Model):
    vendedor = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor",
        related_name="configuracion_ruta",
        on_delete=models.CASCADE,
    )
    zona_codigo = models.CharField("zona seleccionada", max_length=32, blank=True, default="")
    ruta_codigo = models.CharField("ruta seleccionada", max_length=32, blank=True, default="")
    dias_ventana = models.PositiveSmallIntegerField("ventana de priorización (días)", default=45)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "configuración de ruta del vendedor"
        verbose_name_plural = "configuraciones de ruta de vendedores"

    def __str__(self):
        return f"{self.vendedor} · zona={self.zona_codigo or 'todas'}"


class OrigenKilometraje(models.TextChoices):
    RUTA = "ruta", "Ruta"
    MANUAL = "manual", "Manual"


class RegistroKilometraje(models.Model):
    vehiculo = models.ForeignKey(
        Vehiculo,
        verbose_name="vehículo",
        related_name="registros_kilometraje",
        on_delete=models.CASCADE,
    )
    fecha = models.DateField("fecha", default=timezone.localdate)
    kilometraje = models.PositiveIntegerField("kilometraje")
    origen = models.CharField(
        "origen",
        max_length=16,
        choices=OrigenKilometraje.choices,
        default=OrigenKilometraje.MANUAL,
    )
    observaciones = models.CharField("observaciones", max_length=240, blank=True, default="")
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="registrado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="registros_kilometraje",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "registro de kilometraje"
        verbose_name_plural = "registros de kilometraje"

    def __str__(self):
        return f"{self.vehiculo} · {self.kilometraje} km ({self.fecha})"


class PlanMantenimientoPreventivo(models.Model):
    vehiculo = models.ForeignKey(
        Vehiculo,
        verbose_name="vehículo",
        related_name="planes_mantenimiento",
        on_delete=models.CASCADE,
    )
    nombre_servicio = models.CharField("nombre del servicio", max_length=120)
    cada_km = models.PositiveIntegerField("cada km", null=True, blank=True)
    cada_dias = models.PositiveIntegerField("cada días", null=True, blank=True)
    ultimo_km = models.PositiveIntegerField("último km", default=0)
    ultima_fecha = models.DateField("última fecha", null=True, blank=True)
    proximo_km = models.PositiveIntegerField("próximo km", null=True, blank=True)
    proxima_fecha = models.DateField("próxima fecha", null=True, blank=True)
    alerta_km_previo = models.PositiveIntegerField("alerta km previo", default=500)
    alerta_dias_previo = models.PositiveIntegerField("alerta días previo", default=7)
    activo = models.BooleanField("activo", default=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["vehiculo__codigo", "nombre_servicio"]
        verbose_name = "plan de mantenimiento preventivo"
        verbose_name_plural = "planes de mantenimiento preventivo"

    def save(self, *args, **kwargs):
        if self.cada_km and self.proximo_km is None:
            self.proximo_km = (self.ultimo_km or 0) + self.cada_km
        if self.cada_dias and self.proxima_fecha is None and self.ultima_fecha:
            self.proxima_fecha = self.ultima_fecha + timedelta(days=self.cada_dias)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.vehiculo} · {self.nombre_servicio}"


class TipoOrdenMantenimiento(models.TextChoices):
    PREVENTIVO = "preventivo", "Preventivo"
    CORRECTIVO = "correctivo", "Correctivo"


class EstadoOrdenMantenimiento(models.TextChoices):
    ABIERTA = "abierta", "Abierta"
    EN_PROCESO = "en_proceso", "En proceso"
    COMPLETADA = "completada", "Completada"
    CANCELADA = "cancelada", "Cancelada"


class OrdenMantenimiento(models.Model):
    vehiculo = models.ForeignKey(
        Vehiculo,
        verbose_name="vehículo",
        related_name="ordenes_mantenimiento",
        on_delete=models.PROTECT,
    )
    plan_preventivo = models.ForeignKey(
        PlanMantenimientoPreventivo,
        verbose_name="plan preventivo",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ordenes",
    )
    tipo = models.CharField(
        "tipo",
        max_length=16,
        choices=TipoOrdenMantenimiento.choices,
        default=TipoOrdenMantenimiento.CORRECTIVO,
    )
    descripcion = models.TextField("descripción")
    taller_proveedor = models.ForeignKey(
        "libros.Proveedor",
        verbose_name="taller / proveedor",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ordenes_mantenimiento",
    )
    fecha_ingreso = models.DateField("fecha de ingreso", default=timezone.localdate)
    fecha_salida = models.DateField("fecha de salida", null=True, blank=True)
    kilometraje_ingreso = models.PositiveIntegerField("kilometraje de ingreso", default=0)
    estado = models.CharField(
        "estado",
        max_length=16,
        choices=EstadoOrdenMantenimiento.choices,
        default=EstadoOrdenMantenimiento.ABIERTA,
    )
    costo_mano_obra = models.DecimalField("costo mano de obra", max_digits=14, decimal_places=2, default=0)
    costo_repuestos = models.DecimalField("costo repuestos", max_digits=14, decimal_places=2, default=0)
    costo_total = models.DecimalField("costo total", max_digits=14, decimal_places=2, default=0)
    compra_vinculada = models.ForeignKey(
        "bodega.Compra",
        verbose_name="compra vinculada",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ordenes_mantenimiento",
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ordenes_mantenimiento_creadas",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        ordering = ["-fecha_ingreso", "-id"]
        verbose_name = "orden de mantenimiento"
        verbose_name_plural = "órdenes de mantenimiento"

    def save(self, *args, **kwargs):
        self.costo_total = Decimal(self.costo_mano_obra or 0) + Decimal(self.costo_repuestos or 0)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"OM-{self.id or 'nuevo'} · {self.vehiculo} ({self.get_estado_display()})"


class TipoGastoRuta(models.TextChoices):
    COMBUSTIBLE = "combustible", "Combustible"
    VIATICOS = "viaticos", "Viáticos"
    PEAJE = "peaje", "Peaje"
    HIELO = "hielo", "Hielo"
    REPARACION_MENOR = "reparacion_menor", "Reparación menor"
    OTRO = "otro", "Otro"


class GastoDirectoRuta(models.Model):
    carga = models.ForeignKey(
        Carga,
        verbose_name="carga / jornada",
        related_name="gastos_directos",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    vehiculo = models.ForeignKey(
        Vehiculo,
        verbose_name="vehículo",
        related_name="gastos_directos",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    ruta = models.ForeignKey(
        Ruta,
        verbose_name="ruta",
        related_name="gastos_directos",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    ruta_codigo = models.CharField("código de ruta", max_length=32, blank=True, default="", db_index=True)
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor",
        related_name="gastos_directos_ruta",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    fecha = models.DateField("fecha", default=timezone.localdate, db_index=True)
    tipo = models.CharField(
        "tipo de gasto",
        max_length=24,
        choices=TipoGastoRuta.choices,
        default=TipoGastoRuta.COMBUSTIBLE,
    )
    monto = models.DecimalField("monto", max_digits=14, decimal_places=2)
    comprobante_ref = models.CharField("comprobante / referencia", max_length=80, blank=True, default="")
    observaciones = models.TextField("observaciones", blank=True, default="")
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="registrado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="gastos_ruta_registrados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "gasto directo de ruta"
        verbose_name_plural = "gastos directos de ruta"

    def save(self, *args, **kwargs):
        if self.carga_id and not self.vehiculo_id:
            self.vehiculo = self.carga.vehiculo
        if self.vehiculo_id and not self.vendedor_id and self.vehiculo.vendedor_id:
            self.vendedor_id = self.vehiculo.vendedor_id
        if not (self.ruta_codigo or "").strip():
            resolved = ""
            if self.ruta_id and self.ruta.codigo:
                resolved = self.ruta.codigo
            elif self.carga_id and self.carga.ruta_autorizada:
                resolved = self.carga.ruta_autorizada
            elif self.vehiculo_id and self.vehiculo.ruta_predeterminada:
                resolved = self.vehiculo.ruta_predeterminada
            self.ruta_codigo = (resolved or "").strip().lower()
        else:
            self.ruta_codigo = self.ruta_codigo.strip().lower()
        self.comprobante_ref = (self.comprobante_ref or "").strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.fecha} · {self.get_tipo_display()} · L {self.monto:.2f}"
