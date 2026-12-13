from rest_framework.permissions import BasePermission


def require_access(code, minimum="view"):
    class RoleAccess(BasePermission):
        message = "No tienes permiso para esta acción."

        def has_permission(self, request, view):
            user = request.user
            return bool(user and user.is_authenticated and user.has_access(code, minimum))

    RoleAccess.__name__ = f"Access_{code}_{minimum}"
    return RoleAccess


class IsGerenciaOnly(BasePermission):
    message = "Solo Gerencia puede acceder a esta vista."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser:
            return True
        return bool(user.role_id and user.role.code == "gerencia")
