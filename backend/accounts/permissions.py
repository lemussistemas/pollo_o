from rest_framework.permissions import BasePermission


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
