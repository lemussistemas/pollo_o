from django.conf import settings
from django.db import models
from django.utils import timezone


class PuntoVenta(models.Model):
    code = models.CharField("código", max_length=32, unique=True)
    name = models.CharField("nombre", max_length=80)
    sort_order = models.PositiveSmallIntegerField("orden", default=0)
    activo = models.BooleanField("activo", default=True)

    class Meta:
        verbose_name = "punto de venta"
        verbose_name_plural = "puntos de venta"
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Zona(models.Model):
    codigo = models.CharField("código", max_length=32, unique=True)
    nombre = models.CharField("nombre", max_length=80, unique=True)
    activa = models.BooleanField("activa", default=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        verbose_name = "zona"
        verbose_name_plural = "zonas"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class DiaRuta(models.TextChoices):
    LUNES = "lunes", "Lunes"
    MARTES = "martes", "Martes"
    MIERCOLES = "miercoles", "Miércoles"
    JUEVES = "jueves", "Jueves"
    VIERNES = "viernes", "Viernes"
    SABADO = "sabado", "Sábado"
    DOMINGO = "domingo", "Domingo"


class ZonaCliente(models.TextChoices):
    VEINTICUATRO_DE_MAYO = "24_de_mayo", "24 de Mayo"
    TIERRA_BLANCA = "tierra_blanca", "Tierra Blanca"


class RutaCliente(models.TextChoices):
    OLANCHITO = "olanchito", "Olanchito"
    VALLE_ARRIBA = "valle_arriba", "Valle Arriba"


class Cliente(models.Model):
    codigo = models.CharField("código", max_length=20, unique=True, blank=True)
    nombre = models.CharField("nombre", max_length=160)
    rtn = models.CharField("RTN", max_length=20, blank=True)
    telefono = models.CharField("teléfono", max_length=32, blank=True)
    zona = models.CharField("zona", max_length=32, blank=True)
    ruta = models.CharField("ruta", max_length=32, blank=True)
    direccion = models.CharField("dirección", max_length=255, blank=True)
    punto = models.ForeignKey(PuntoVenta, verbose_name="punto de venta", on_delete=models.PROTECT, related_name="clientes")
    dia_ruta = models.CharField("día de ruta", max_length=16, blank=True, choices=DiaRuta.choices)
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="clientes_ruta",
    )
    latitud = models.DecimalField("latitud", max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField("longitud", max_digits=9, decimal_places=6, null=True, blank=True)
    categoria_precio = models.PositiveSmallIntegerField("categoría de precio", default=1)
    credito_habilitado = models.BooleanField("crédito autorizado", default=False)
    limite_credito = models.DecimalField("límite de crédito", max_digits=12, decimal_places=2, null=True, blank=True)
    dias_credito = models.PositiveSmallIntegerField("días de crédito", default=15)
    credito_autorizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="crédito autorizado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="creditos_autorizados",
    )
    credito_autorizado_en = models.DateTimeField("crédito autorizado en", null=True, blank=True)
    notas = models.TextField("notas", blank=True)
    activo = models.BooleanField("activo", default=True)
    mobile_uuid = models.UUIDField("UUID móvil", null=True, blank=True, unique=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="clientes_creados",
    )
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="actualizado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="clientes_actualizados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "cliente"
        verbose_name_plural = "clientes"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre

    @property
    def credito_autorizado(self):
        return bool(self.credito_habilitado)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"CL-{self.pk:05d}"
            super().save(update_fields=["codigo"])


class EstadoEquipo(models.TextChoices):
    INSTALADO = "instalado", "Instalado"
    RETIRADO = "retirado", "Retirado"


class Equipo(models.Model):
    cliente = models.ForeignKey(Cliente, related_name="equipos", on_delete=models.CASCADE)
    modelo = models.CharField("modelo", max_length=120)
    placa = models.CharField("placa", max_length=32, blank=True)
    foto = models.ImageField("foto", upload_to="equipos/%Y/%m/", blank=True)
    ubicacion = models.CharField("ubicación", max_length=160, blank=True)
    latitud = models.DecimalField("latitud", max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField("longitud", max_digits=9, decimal_places=6, null=True, blank=True)
    estado = models.CharField(
        "estado",
        max_length=16,
        choices=EstadoEquipo.choices,
        default=EstadoEquipo.INSTALADO,
    )
    ubicacion_bloqueada = models.BooleanField("ubicación cerrada", default=False)
    retirado_en = models.DateTimeField("retirado en", null=True, blank=True)

    class Meta:
        verbose_name = "equipo"
        verbose_name_plural = "equipos"
        ordering = ["id"]

    def __str__(self):
        return self.modelo

    def save(self, *args, **kwargs):
        if self.estado == EstadoEquipo.RETIRADO:
            self.ubicacion_bloqueada = True
            if self.retirado_en is None:
                self.retirado_en = timezone.now()
        else:
            self.ubicacion_bloqueada = False
            self.retirado_en = None
        super().save(*args, **kwargs)


class TomaFisica(models.TextChoices):
    CONFIRMADO = "confirmado", "En toma física"
    PENDIENTE = "pendiente", "Pendiente"
    SIN_TOMA = "sin_toma", "Sin toma"


class AsignacionEquipo(models.Model):
    cliente = models.ForeignKey(
        Cliente,
        verbose_name="cliente vinculado",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="equipos_asignados",
    )
    sku = models.CharField("SKU", max_length=32, unique=True)
    serie = models.CharField("serie", max_length=40, blank=True)
    descripcion = models.CharField("descripción", max_length=160)
    nombre = models.CharField("nombre", max_length=160)
    tipo = models.CharField("tipo", max_length=20)
    marca = models.CharField("marca", max_length=40, blank=True)
    modelo = models.CharField("modelo", max_length=80, blank=True)
    cliente_final = models.CharField("cliente", max_length=160, blank=True)
    toma = models.CharField("toma física", max_length=16, choices=TomaFisica.choices, default=TomaFisica.SIN_TOMA)
    fecha_entrega = models.DateField("fecha de entrega", null=True, blank=True)
    fecha_instalacion = models.DateField("fecha de instalación", null=True, blank=True)
    nota_instalacion = models.CharField("nota de instalación", max_length=80, blank=True)
    fecha_venta = models.DateField("fecha de la venta", null=True, blank=True)
    venta = models.DecimalField("venta", max_digits=14, decimal_places=2, null=True, blank=True)
    municipio = models.CharField("municipio", max_length=80, blank=True)
    supervisor = models.CharField("supervisor", max_length=80, blank=True)
    deposito = models.CharField("depósito", max_length=80, blank=True)
    latitud = models.DecimalField("latitud", max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField("longitud", max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        verbose_name = "equipo asignado"
        verbose_name_plural = "equipos asignados"
        ordering = ["cliente_final", "nombre", "sku"]

    def __str__(self):
        return f"{self.nombre} · {self.cliente_final or self.sku}"


class EstadoSolicitudCredito(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente"
    APROBADA = "aprobada", "Aprobada"
    RECHAZADA = "rechazada", "Rechazada"


class SolicitudCredito(models.Model):
    cliente = models.ForeignKey(Cliente, related_name="solicitudes_credito", on_delete=models.CASCADE)
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="solicitado por",
        related_name="solicitudes_credito_creadas",
        on_delete=models.PROTECT,
    )
    monto_solicitado = models.DecimalField("monto solicitado", max_digits=12, decimal_places=2)
    motivo = models.TextField("motivo", blank=True)
    estado = models.CharField(
        "estado",
        max_length=16,
        choices=EstadoSolicitudCredito.choices,
        default=EstadoSolicitudCredito.PENDIENTE,
    )
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="resuelto por",
        null=True,
        blank=True,
        related_name="solicitudes_credito_resueltas",
        on_delete=models.SET_NULL,
    )
    resuelto_en = models.DateTimeField("resuelto en", null=True, blank=True)
    comentario_gerencia = models.TextField("comentario de gerencia", blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "solicitud de crédito"
        verbose_name_plural = "solicitudes de crédito"

    def __str__(self):
        return f"{self.cliente} · L {self.monto_solicitado} ({self.get_estado_display()})"


class TipoHistorialCliente(models.TextChoices):
    INACTIVIDAD = "inactividad", "Inactividad > 1 mes"
    CAMBIO_CATEGORIA = "cambio_categoria", "Cambio de categoría"
    PRECIO_ESPECIAL = "precio_especial", "Precio especial"
    NOTA = "nota", "Nota"


class ClienteHistorial(models.Model):
    cliente = models.ForeignKey(Cliente, related_name="historial", on_delete=models.CASCADE)
    tipo = models.CharField(
        "tipo",
        max_length=32,
        choices=TipoHistorialCliente.choices,
        default=TipoHistorialCliente.INACTIVIDAD,
    )
    motivo = models.CharField("motivo", max_length=255)
    detalle = models.TextField("detalle", blank=True, default="")
    categoria_anterior = models.PositiveSmallIntegerField("categoría anterior", null=True, blank=True)
    categoria_nueva = models.PositiveSmallIntegerField("categoría nueva", null=True, blank=True)
    descuentos_desactivados = models.PositiveIntegerField("descuentos desactivados", default=0)
    notificado_gerencia = models.BooleanField("notificado a gerencia", default=True)
    leido_gerencia = models.BooleanField("leído por gerencia", default=False)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="clientes_historial_creados",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "historial de cliente"
        verbose_name_plural = "historial de clientes"

    def __str__(self):
        return f"{self.cliente} · {self.motivo}"


class InactividadEjecucionDiaria(models.Model):
    fecha = models.DateField("fecha", unique=True)
    clientes_evaluados = models.PositiveIntegerField("clientes evaluados", default=0)
    clientes_afectados = models.PositiveIntegerField("clientes afectados", default=0)
    ejecutado_en = models.DateTimeField("ejecutado en", auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "ejecución diaria de inactividad"
        verbose_name_plural = "ejecuciones diarias de inactividad"

    def __str__(self):
        return f"{self.fecha} ({self.clientes_afectados} afectados)"


class ClienteFavoritoVendedor(models.Model):
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor",
        on_delete=models.CASCADE,
        related_name="clientes_favoritos",
    )
    cliente = models.ForeignKey(
        Cliente,
        verbose_name="cliente",
        on_delete=models.CASCADE,
        related_name="favorito_de_vendedores",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        verbose_name = "cliente favorito de vendedor"
        verbose_name_plural = "clientes favoritos de vendedores"
        ordering = ["-creado_en", "cliente__nombre"]
        constraints = [
            models.UniqueConstraint(
                fields=["vendedor", "cliente"],
                name="unique_vendedor_cliente_favorito",
            )
        ]

    def __str__(self):
        return f"{self.vendedor} ★ {self.cliente}"


class ListaZonaVendedor(models.Model):
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="vendedor",
        on_delete=models.CASCADE,
        related_name="listas_zona",
    )
    nombre = models.CharField("nombre", max_length=120)
    zona = models.ForeignKey(
        Zona,
        verbose_name="zona",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="listas_vendedores",
    )
    clientes = models.ManyToManyField(
        Cliente,
        verbose_name="clientes",
        blank=True,
        related_name="listas_zona_vendedores",
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "lista por zona de vendedor"
        verbose_name_plural = "listas por zona de vendedores"
        ordering = ["nombre", "-actualizado_en"]

    def __str__(self):
        return f"{self.vendedor} · {self.nombre}"
