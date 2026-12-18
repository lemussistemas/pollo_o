import uuid

from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.db import models


class AccessLevel(models.TextChoices):
    NONE = "none", "Sin acceso"
    VIEW = "view", "Consulta"
    OWN = "own", "Solo lo propio"
    OPERATE = "operate", "Operar"
    FULL = "full", "Completo"


LEVEL_RANK = {
    AccessLevel.NONE: 0,
    AccessLevel.VIEW: 1,
    AccessLevel.OWN: 2,
    AccessLevel.OPERATE: 3,
    AccessLevel.FULL: 4,
}


class RoleCode(models.TextChoices):
    ADMIN = "admin", "Administrador"
    GERENCIA = "gerencia", "Gerencia"
    CONTADOR = "contador", "Contabilidad"
    FACTURACION = "facturacion", "Facturación"
    VENDEDOR = "vendedor", "Vendedor"
    INVENTARIO = "inventario", "Inventario"
    CHEQUEO = "chequeo", "Chequeo y Control"


class UserManager(DjangoUserManager):
    def with_access(self):
        return self.select_related("role", "vehiculo_asignado").prefetch_related(
            "role__grants__permission",
            "user_permissions_custom__permission",
            "permisos_ubicacion__ubicacion",
            "permisos_ubicacion__punto_venta",
        )


class Role(models.Model):
    code = models.CharField("código", max_length=32, unique=True, choices=RoleCode.choices)
    name = models.CharField("nombre", max_length=64)
    summary = models.CharField("resumen", max_length=255)
    description = models.TextField("descripción")
    sort_order = models.PositiveSmallIntegerField("orden", default=0)
    is_system = models.BooleanField("rol del sistema", default=True)

    class Meta:
        verbose_name = "rol"
        verbose_name_plural = "roles"
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Permission(models.Model):
    code = models.CharField("código", max_length=64, unique=True)
    module = models.CharField("módulo", max_length=32)
    name = models.CharField("nombre", max_length=128)
    description = models.TextField("descripción", blank=True)
    sort_order = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        verbose_name = "permiso"
        verbose_name_plural = "permisos"
        ordering = ["sort_order", "code"]

    def __str__(self):
        return self.name


class RolePermission(models.Model):
    role = models.ForeignKey(Role, related_name="grants", on_delete=models.CASCADE)
    permission = models.ForeignKey(Permission, related_name="grants", on_delete=models.CASCADE)
    level = models.CharField(
        "nivel",
        max_length=16,
        choices=AccessLevel.choices,
        default=AccessLevel.NONE,
    )

    class Meta:
        verbose_name = "permiso del rol"
        verbose_name_plural = "permisos del rol"
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="unique_role_permission")
        ]

    def __str__(self):
        return f"{self.role.code}:{self.permission.code}:{self.level}"


class User(AbstractUser):
    role = models.ForeignKey(
        Role,
        verbose_name="rol",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="users",
    )
    phone = models.CharField("teléfono", max_length=32, blank=True)
    vehiculo_asignado = models.ForeignKey(
        "distribucion.Vehiculo",
        verbose_name="camión asignado",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="vendedores_asignados",
    )
    last_seen_at = models.DateTimeField("última actividad", null=True, blank=True)

    objects = UserManager()

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"
        ordering = ["first_name", "last_name", "username"]

    def access_map(self):
        cached = getattr(self, "_access_map", None)
        if cached is not None:
            return cached
        mapping = {}
        if self.role_id:
            for grant in self.role.grants.all():
                mapping[grant.permission.code] = grant.level
        if getattr(self, "pk", None):
            for custom in self.user_permissions_custom.all():
                mapping[custom.permission.code] = custom.level
        self._access_map = mapping
        return mapping

    def is_admin_role(self):
        return bool(
            self.is_active
            and (self.is_superuser or (self.role_id and self.role.code == RoleCode.ADMIN))
        )

    def has_access(self, code, minimum=AccessLevel.VIEW):
        if minimum not in LEVEL_RANK:
            raise ValueError(f"Nivel desconocido: {minimum}")
        if not self.is_active:
            return False
        if self.is_superuser or (self.role_id and self.role.code in (RoleCode.ADMIN, RoleCode.GERENCIA)):
            return True
        current = self.access_map().get(code, AccessLevel.NONE)
        return LEVEL_RANK[current] >= LEVEL_RANK[minimum]


class UserPermission(models.Model):
    """Permiso individual por usuario que sobrescribe el nivel heredado de su rol."""

    user = models.ForeignKey(
        User,
        related_name="user_permissions_custom",
        on_delete=models.CASCADE,
    )
    permission = models.ForeignKey(
        Permission,
        related_name="user_grants",
        on_delete=models.CASCADE,
    )
    level = models.CharField(
        "nivel",
        max_length=16,
        choices=AccessLevel.choices,
        default=AccessLevel.NONE,
    )

    class Meta:
        verbose_name = "permiso personalizado de usuario"
        verbose_name_plural = "permisos personalizados de usuarios"
        constraints = [
            models.UniqueConstraint(fields=["user", "permission"], name="unique_user_permission")
        ]

    def __str__(self):
        return f"{self.user.username}:{self.permission.code}:{self.level}"


DEFAULT_APK_DOWNLOAD_URL = (
    "https://github.com/Gustavo1490/pollo-o-vendedor-apk/releases/latest/download/pollo-o-vendedor.apk"
)


class AppVersionConfig(models.Model):
    min_version_code = models.IntegerField("código de versión mínimo", default=1)
    latest_version_name = models.CharField("nombre de versión", max_length=32, default="1.0.0")
    download_url = models.URLField("URL de descarga", max_length=500, default=DEFAULT_APK_DOWNLOAD_URL)
    update_message = models.TextField(
        "mensaje de actualización",
        default="Hay una nueva versión obligatoria de la app. Actualiza para continuar.",
    )
    force_update = models.BooleanField("actualización obligatoria", default=True)
    updated_at = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "configuración de versión de app"
        verbose_name_plural = "configuración de versión de app"

    def __str__(self):
        return f"v{self.latest_version_name} (min {self.min_version_code})"

    @classmethod
    def get_solo(cls):
        obj = cls.objects.order_by("id").first()
        if obj is None:
            obj = cls.objects.create()
        return obj


class AuditOrigen(models.TextChoices):
    WEB = "WEB", "Web"
    ANDROID = "ANDROID", "Android"


class AuditLog(models.Model):
    usuario = models.ForeignKey(
        User,
        verbose_name="usuario",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    rol = models.CharField("rol", max_length=64, blank=True)
    modulo = models.CharField("módulo", max_length=64)
    accion = models.CharField("acción", max_length=80)
    detalle = models.TextField("detalle", blank=True)
    referencia = models.CharField("referencia", max_length=120, blank=True)
    monto = models.DecimalField("monto", max_digits=14, decimal_places=2, null=True, blank=True)
    origen = models.CharField(
        "origen",
        max_length=16,
        choices=AuditOrigen.choices,
        default=AuditOrigen.WEB,
    )
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        verbose_name = "bitácora de auditoría"
        verbose_name_plural = "bitácora de auditoría"
        ordering = ["-creado_en", "-id"]
        indexes = [
            models.Index(fields=["creado_en"], name="audit_creado_idx"),
            models.Index(fields=["modulo"], name="audit_modulo_idx"),
            models.Index(fields=["usuario"], name="audit_usuario_idx"),
        ]

    def __str__(self):
        return f"[{self.modulo}] {self.accion} ({self.origen})"


class SessionTakeoverStatus(models.TextChoices):
    PENDING = "PENDING", "Pendiente"
    APPROVED = "APPROVED", "Aprobada"
    REJECTED = "REJECTED", "Rechazada"


class SessionTakeoverRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="takeover_requests",
    )
    old_session = models.CharField("sesión anterior", max_length=64, blank=True)
    status = models.CharField(
        "estado",
        max_length=16,
        choices=SessionTakeoverStatus.choices,
        default=SessionTakeoverStatus.PENDING,
    )
    challenge_token = models.CharField("token de reto", max_length=128)
    ip_address = models.CharField("dirección IP", max_length=64, blank=True)
    created_at = models.DateTimeField("creado en", auto_now_add=True)
    expires_at = models.DateTimeField("expira en")

    class Meta:
        verbose_name = "solicitud de reemplazo de sesión"
        verbose_name_plural = "solicitudes de reemplazo de sesión"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status"], name="takeover_user_status_idx"),
        ]

    def __str__(self):
        return f"Takeover {self.user.username} ({self.status})"


class CategoriaAlerta(models.TextChoices):
    INVENTARIO = "inventario", "Inventario"
    VENCIMIENTO = "vencimiento", "Vencimiento de lotes"
    TEMPERATURA = "temperatura", "Temperatura"
    CXC = "cxc", "Cuentas por Cobrar"
    CXP = "cxp", "Cuentas por Pagar"
    RUTAS = "rutas", "Rutas y Flota"
    RRHH = "rrhh", "Recursos Humanos"
    SEGURIDAD = "seguridad", "Seguridad"


class SeveridadAlerta(models.TextChoices):
    CRITICA = "critica", "Crítica"
    ADVERTENCIA = "advertencia", "Advertencia"
    INFO = "info", "Informativa"


class AlertaSistema(models.Model):
    clave_unica = models.CharField("clave única", max_length=160, unique=True)
    categoria = models.CharField(
        "categoría",
        max_length=32,
        choices=CategoriaAlerta.choices,
        db_index=True,
    )
    severidad = models.CharField(
        "severidad",
        max_length=16,
        choices=SeveridadAlerta.choices,
        default=SeveridadAlerta.ADVERTENCIA,
        db_index=True,
    )
    titulo = models.CharField("título", max_length=160)
    mensaje = models.TextField("mensaje")
    referencia_tipo = models.CharField("tipo de referencia", max_length=64, blank=True, default="")
    referencia_id = models.PositiveIntegerField("ID de referencia", null=True, blank=True)
    enlace = models.CharField("enlace", max_length=160, blank=True, default="")
    leida = models.BooleanField("leída", default=False)
    leida_por = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="alertas_leidas",
    )
    leida_en = models.DateTimeField("leída en", null=True, blank=True)
    resuelta = models.BooleanField("resuelta", default=False, db_index=True)
    resuelta_por = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="alertas_resueltas",
    )
    resuelta_en = models.DateTimeField("resuelta en", null=True, blank=True)
    nota_resolucion = models.CharField("nota de resolución", max_length=255, blank=True, default="")
    metadata = models.JSONField("metadatos", default=dict, blank=True)
    creada_en = models.DateTimeField("creada en", auto_now_add=True)
    actualizada_en = models.DateTimeField("actualizada en", auto_now=True)

    class Meta:
        verbose_name = "alerta del sistema"
        verbose_name_plural = "alertas del sistema"
        ordering = ["resuelta", "-creada_en", "-id"]
        indexes = [
            models.Index(fields=["resuelta", "severidad"], name="alerta_resuelta_sev_idx"),
            models.Index(fields=["categoria", "resuelta"], name="alerta_cat_resuelta_idx"),
        ]

    def __str__(self):
        return f"[{self.severidad}] {self.titulo}"


class PermisoUbicacionUsuario(models.Model):
    user = models.ForeignKey(
        User,
        verbose_name="usuario",
        related_name="permisos_ubicacion",
        on_delete=models.CASCADE,
    )
    ubicacion = models.ForeignKey(
        "bodega.Ubicacion",
        verbose_name="ubicación / bodega",
        related_name="permisos_usuario",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
    )
    punto_venta = models.ForeignKey(
        "clientes.PuntoVenta",
        verbose_name="punto de venta",
        related_name="permisos_usuario",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
    )
    puede_ver = models.BooleanField("puede consultar", default=True)
    puede_operar = models.BooleanField("puede operar", default=False)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)
    actualizado_en = models.DateTimeField("actualizado en", auto_now=True)

    class Meta:
        verbose_name = "permiso de ubicación de usuario"
        verbose_name_plural = "permisos de ubicación de usuarios"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "ubicacion"],
                condition=models.Q(ubicacion__isnull=False),
                name="unique_user_ubicacion_perm",
            ),
            models.UniqueConstraint(
                fields=["user", "punto_venta"],
                condition=models.Q(punto_venta__isnull=False),
                name="unique_user_puntoventa_perm",
            ),
            models.CheckConstraint(
                condition=models.Q(ubicacion__isnull=False) | models.Q(punto_venta__isnull=False),
                name="perm_ubicacion_o_pdv_requerido",
            ),
        ]

    def __str__(self):
        destino = self.ubicacion or self.punto_venta
        return f"{self.user.username} -> {destino}"


class PasswordResetToken(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        verbose_name="usuario",
        related_name="password_reset_tokens",
        on_delete=models.CASCADE,
    )
    token_hash = models.CharField("hash del token", max_length=128, unique=True, db_index=True)
    creado_por = models.ForeignKey(
        User,
        verbose_name="generado por",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="password_resets_generados",
    )
    ip_solicitud = models.CharField("IP de solicitud", max_length=64, blank=True, default="")
    expira_en = models.DateTimeField("expira en")
    usado_en = models.DateTimeField("usado en", null=True, blank=True)
    creado_en = models.DateTimeField("creado en", auto_now_add=True)

    class Meta:
        verbose_name = "token de recuperación de contraseña"
        verbose_name_plural = "tokens de recuperación de contraseña"
        ordering = ["-creado_en"]

    def __str__(self):
        return f"Reset {self.user.username} ({self.id})"
