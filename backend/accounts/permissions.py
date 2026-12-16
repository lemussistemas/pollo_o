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
    Solo permite excepción explícita de superusuario en modo emergencia con motivo documentado (>= 10 caracteres).
    """
    if not solicitante_id or not aprobador or not getattr(aprobador, "id", None):
        return
    if int(solicitante_id) != int(aprobador.id):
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
