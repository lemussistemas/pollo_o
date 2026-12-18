from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission


def validar_no_auto_aprobacion(
    solicitante_id,
    aprobador,
    *,
    entidad="solicitud",
    permitir_emergencia_superuser=True,
    emergencia_flag=False,
    motivo_emergencia="",
):
    """
    Impide que un usuario apruebe o autorice una solicitud o diferencia creada por él mismo.
    Gerencia y Administración (o superusuario) pueden aprobar sus propias solicitudes.
    """
    if not solicitante_id or not aprobador or not getattr(aprobador, "id", None):
        return
    if int(solicitante_id) != int(aprobador.id):
        return
    role_code = getattr(getattr(aprobador, "role", None), "code", "")
    if getattr(aprobador, "is_superuser", False) or role_code in ("admin", "gerencia"):
        return

    motivo_limpio = (motivo_emergencia or "").strip()
    if (
        permitir_emergencia_superuser
        and getattr(aprobador, "is_superuser", False)
        and bool(emergencia_flag)
        and len(motivo_limpio) >= 10
    ):
        from accounts.audit import registrar_auditoria

        registrar_auditoria(
            usuario=aprobador,
            modulo="SEGREGACION",
            accion="SEGREGACION_EMERGENCIA_SUPERUSER",
            detalle=f"Auto-aprobación en modo emergencia ({entidad}): {motivo_limpio[:240]}",
            referencia=entidad[:60],
            origen="WEB",
        )
        return

    raise PermissionDenied(
        f"Segregación de funciones: no puedes aprobar o autorizar una {entidad} creada o registrada por tu mismo usuario."
    )


def require_access(code, minimum="view"):
    class RoleAccess(BasePermission):
        message = "No tienes permiso para esta acción."

        def has_permission(self, request, view):
            user = request.user
            return bool(user and user.is_authenticated and user.has_access(code, minimum))

    RoleAccess.__name__ = f"Access_{code}_{minimum}"
    return RoleAccess


class IsAdminOnly(BasePermission):
    message = "Solo el Administrador del sistema puede realizar esta acción."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        return bool(user.is_superuser or (user.role_id and user.role.code == "admin"))


class IsGerenciaOnly(BasePermission):
    message = "Solo Gerencia o Administración pueden acceder a esta vista."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser:
            return True
        return bool(user.role_id and user.role.code in ("admin", "gerencia"))


class IsGerenciaOrChequeoReadOnly(BasePermission):
    message = "Solo Gerencia, Administración o Chequeo pueden consultar esta vista."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser:
            return True
        role_code = user.role.code if user.role_id else ""
        if role_code in ("admin", "gerencia"):
            return True
        if role_code == "chequeo" and request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        return False


def _es_sin_restriccion_ubicacion(user) -> bool:
    if not user or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    role_code = user.role.code if getattr(user, "role_id", None) else ""
    return role_code in ("admin", "gerencia")


def _permisos_ubicacion_usuario(user):
    if not user or not getattr(user, "pk", None):
        return []
    prefetched = getattr(user, "_prefetched_objects_cache", {}) or {}
    if "permisos_ubicacion" in prefetched:
        return list(prefetched["permisos_ubicacion"])
    from .models import PermisoUbicacionUsuario

    return list(
        PermisoUbicacionUsuario.objects.filter(user_id=user.pk).select_related("ubicacion", "punto_venta")
    )


def ubicaciones_permitidas_ids(user, *, operar: bool = False):
    """
    Retorna None si el usuario no tiene restricciones de ubicación configuradas (o es Admin/Gerencia).
    Si tiene al menos una restricción, retorna el set de IDs de Ubicacion permitidos.
    """
    if _es_sin_restriccion_ubicacion(user):
        return None
    perms = _permisos_ubicacion_usuario(user)
    if not perms:
        return None

    from bodega.models import Ubicacion

    ubic_perms = [p for p in perms if p.ubicacion_id is not None]
    pdv_perms = [p for p in perms if p.punto_venta_id is not None]
    if not ubic_perms and not pdv_perms:
        return None

    allowed = set()
    for p in ubic_perms:
        if (p.puede_operar if operar else (p.puede_ver or p.puede_operar)):
            allowed.add(p.ubicacion_id)

    pdv_ids = [
        p.punto_venta_id
        for p in pdv_perms
        if (p.puede_operar if operar else (p.puede_ver or p.puede_operar))
    ]
    if pdv_ids:
        for uid in Ubicacion.objects.filter(punto_venta_id__in=pdv_ids).values_list("id", flat=True):
            allowed.add(uid)
    return allowed


def puntos_venta_permitidos_ids(user, *, operar: bool = False):
    """
    Retorna None si el usuario no tiene restricciones de PuntoVenta configuradas (o es Admin/Gerencia).
    Si tiene al menos una restricción, retorna el set de IDs de PuntoVenta permitidos.
    """
    if _es_sin_restriccion_ubicacion(user):
        return None
    perms = _permisos_ubicacion_usuario(user)
    if not perms:
        return None

    pdv_perms = [p for p in perms if p.punto_venta_id is not None]
    ubic_perms = [p for p in perms if p.ubicacion_id is not None]
    if not pdv_perms and not ubic_perms:
        return None

    allowed = set()
    for p in pdv_perms:
        if (p.puede_operar if operar else (p.puede_ver or p.puede_operar)):
            allowed.add(p.punto_venta_id)

    for p in ubic_perms:
        if (p.puede_operar if operar else (p.puede_ver or p.puede_operar)):
            ubic = getattr(p, "ubicacion", None)
            if ubic and ubic.punto_venta_id:
                allowed.add(ubic.punto_venta_id)
    return allowed


def usuario_puede_acceder_ubicacion(user, ubicacion_id, *, operar: bool = False) -> bool:
    if not ubicacion_id:
        return True
    allowed = ubicaciones_permitidas_ids(user, operar=operar)
    if allowed is None:
        return True
    return int(ubicacion_id) in allowed


def usuario_puede_acceder_punto_venta(user, punto_venta_id, *, operar: bool = False) -> bool:
    if not punto_venta_id:
        return True
    allowed = puntos_venta_permitidos_ids(user, operar=operar)
    if allowed is None:
        return True
    return int(punto_venta_id) in allowed


def validar_acceso_ubicacion(user, ubicacion_id, *, operar: bool = False) -> None:
    if not usuario_puede_acceder_ubicacion(user, ubicacion_id, operar=operar):
        accion = "operar" if operar else "consultar"
        raise PermissionDenied(
            f"No tienes permiso para {accion} en esta ubicación/bodega."
        )


def validar_acceso_punto_venta(user, punto_venta_id, *, operar: bool = False) -> None:
    if not usuario_puede_acceder_punto_venta(user, punto_venta_id, operar=operar):
        accion = "operar" if operar else "consultar"
        raise PermissionDenied(
            f"No tienes permiso para {accion} en este punto de venta."
        )


def filtrar_queryset_por_ubicacion(queryset, user, field_name: str = "ubicacion_id", *, operar: bool = False):
    allowed = ubicaciones_permitidas_ids(user, operar=operar)
    if allowed is None:
        return queryset
    if not allowed:
        return queryset.none()
    return queryset.filter(**{f"{field_name}__in": allowed})


def filtrar_queryset_por_punto_venta(queryset, user, field_name: str = "punto_id", *, operar: bool = False):
    allowed = puntos_venta_permitidos_ids(user, operar=operar)
    if allowed is None:
        return queryset
    if not allowed:
        return queryset.none()
    return queryset.filter(**{f"{field_name}__in": allowed})
