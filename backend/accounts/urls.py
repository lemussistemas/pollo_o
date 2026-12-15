from django.urls import path

from .audit_views import AuditoriaEnVivoView, OperacionVivoView
from .views import (
    ActiveUserTokenRefreshView,
    AppVersionGithubLatestView,
    AppVersionView,
    LoginView,
    LogoutView,
    MeView,
    RoleListView,
    RolePermissionsUpdateView,
    SessionStatusView,
    SistemaView,
    TakeoverLoginStatusView,
    TakeoverRespondView,
    UserDetailView,
    UserListCreateView,
    UserPermissionsUpdateView,
)

urlpatterns = [
    path("auth/login/", LoginView.as_view()),
    path("auth/login/takeover-status/", TakeoverLoginStatusView.as_view()),
    path("auth/session-status/", SessionStatusView.as_view()),
    path("auth/takeover/<uuid:pk>/respond/", TakeoverRespondView.as_view()),
    path("auth/refresh/", ActiveUserTokenRefreshView.as_view()),
    path("auth/logout/", LogoutView.as_view()),
    path("auth/me/", MeView.as_view()),
    path("sistema/", SistemaView.as_view()),
    path("roles/", RoleListView.as_view()),
    path("roles/<int:pk>/permisos/", RolePermissionsUpdateView.as_view()),
    path("usuarios/", UserListCreateView.as_view()),
    path("usuarios/<int:pk>/", UserDetailView.as_view()),
    path("usuarios/<int:pk>/permisos/", UserPermissionsUpdateView.as_view()),
    path("app-version/", AppVersionView.as_view()),
    path("app-version/github-latest/", AppVersionGithubLatestView.as_view()),
    path("auditoria/en-vivo/", AuditoriaEnVivoView.as_view()),
    path("gerencia/operacion-vivo/", OperacionVivoView.as_view()),
]
