import json
import re
import urllib.error
import urllib.request

from django.contrib.auth import authenticate
from django.core.cache import cache
from django.db.models import Count, Q
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .audit import client_ip_from_request, registrar_auditoria
from .authentication import (
    LoginFailedRateThrottle,
    blacklist_token_jti,
    invalidate_user_tokens,
    issue_access_from_refresh,
)
from .catalog import NOMBRE, POLITICA_DEVOLUCION, PUNTOS, VEHICULOS, flujo_for
from .models import DEFAULT_APK_DOWNLOAD_URL, AppVersionConfig, Role, RoleCode, User
from .permissions import require_access
from .serializers import AppVersionConfigSerializer, RoleSerializer, UserSerializer, UserWriteSerializer


class LoginView(APIView):
    permission_classes = []
    authentication_classes = []
    throttle_classes = [LoginFailedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        username = str(request.data.get("username") or "").strip()
        password = request.data.get("password") or ""
        ip = client_ip_from_request(request)
        user = authenticate(request, username=username, password=password)
        if user is None:
            LoginFailedRateThrottle.record_failed_attempt(request, self)
            registrar_auditoria(
                usuario=None,
                modulo="AUTH",
                accion="LOGIN_FALLIDO",
                detalle=f"Intento de login web fallido para '{username or '-'}' desde IP {ip or 'desconocida'}.",
                referencia=(username or "-")[:120],
                origen="WEB",
            )
            return Response(
                {"detail": "Usuario o contraseña incorrectos."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        if user.role_id is None:
            return Response(
                {"detail": "Este usuario no tiene rol. Pide a gerencia que le asigne uno."},
                status=status.HTTP_403_FORBIDDEN,
            )
        user = User.objects.with_access().get(pk=user.pk)
        refresh = RefreshToken.for_user(user)
        registrar_auditoria(
            usuario=user,
            modulo="AUTH",
            accion="LOGIN",
            detalle=f"Inicio de sesión web ({user.username}) desde IP {ip or 'desconocida'}.",
            referencia=user.username,
            origen="WEB",
        )
        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": UserSerializer(user).data,
            }
        )


class ActiveUserTokenRefreshView(APIView):
    """Renovación de access token que verifica que el usuario siga activo y el refresh no esté revocado."""

    permission_classes = []
    authentication_classes = []

    def get_authenticate_header(self, request):
        return 'Bearer realm="api"'

    def post(self, request):
        raw_refresh = request.data.get("refresh")
        if not raw_refresh:
            return Response(
                {"detail": "El token de actualización es obligatorio."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"access": issue_access_from_refresh(raw_refresh)}, status=status.HTTP_200_OK)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if request.auth is not None:
            blacklist_token_jti(request.auth.get("jti"), request.auth.get("exp"))
        raw_refresh = request.data.get("refresh") if isinstance(request.data, dict) else None
        if raw_refresh:
            try:
                tok = RefreshToken(raw_refresh)
                blacklist_token_jti(tok.get("jti"), tok.get("exp"))
            except TokenError:
                pass
        registrar_auditoria(
            usuario=request.user,
            modulo="AUTH",
            accion="LOGOUT",
            detalle=f"Cierre de sesión web ({request.user.username}).",
            referencia=request.user.username,
            origen="WEB",
        )
        return Response({"status": "logged_out"})


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = User.objects.with_access().get(pk=request.user.pk)
        return Response(UserSerializer(user).data)


class SistemaView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = User.objects.with_access().get(pk=request.user.pk)
        return Response(
            {
                "nombre": NOMBRE,
                "puntos_de_venta": len(PUNTOS),
                "puntos": PUNTOS,
                "vehiculos": VEHICULOS,
                "politica_devolucion": POLITICA_DEVOLUCION,
                "flujo": flujo_for(user),
            }
        )


class RoleListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = RoleSerializer

    def get_queryset(self):
        return (
            Role.objects.annotate(
                active_users=Count("users", filter=Q(users__is_active=True))
            )
            .prefetch_related("grants__permission")
            .order_by("sort_order")
        )


class UserListCreateView(generics.ListCreateAPIView):
    def get_permissions(self):
        if self.request.method == "POST":
            permission = require_access("usuarios.gestionar", "operate")
        else:
            permission = require_access("usuarios.ver", "view")
        return [IsAuthenticated(), permission()]

    def get_queryset(self):
        return User.objects.with_access().order_by("first_name", "last_name", "username")

    def get_serializer_class(self):
        if self.request.method == "POST":
            return UserWriteSerializer
        return UserSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        user = User.objects.with_access().get(pk=user.pk)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(generics.RetrieveUpdateAPIView):
    queryset = User.objects.with_access()
    http_method_names = ["get", "patch", "head", "options"]

    def get_permissions(self):
        if self.request.method == "PATCH":
            permission = require_access("usuarios.gestionar", "operate")
        else:
            permission = require_access("usuarios.ver", "view")
        return [IsAuthenticated(), permission()]

    def get_serializer_class(self):
        if self.request.method == "PATCH":
            return UserWriteSerializer
        return UserSerializer

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        if not user.is_active:
            invalidate_user_tokens(user.pk)
        user = User.objects.with_access().get(pk=user.pk)
        return Response(UserSerializer(user).data)


class IsGerenciaOrAdmin(BasePermission):
    message = "Solo Gerencia o Administradores pueden modificar la versión de la app."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser:
            return True
        return bool(user.role_id and user.role.code == RoleCode.GERENCIA)


class AppVersionView(APIView):
    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated(), IsGerenciaOrAdmin()]

    def get(self, request):
        config = AppVersionConfig.get_solo()
        return Response(AppVersionConfigSerializer(config).data)

    def _update(self, request, partial):
        config = AppVersionConfig.get_solo()
        serializer = AppVersionConfigSerializer(config, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def patch(self, request):
        return self._update(request, partial=True)

    def put(self, request):
        return self._update(request, partial=False)


GITHUB_RELEASES_LATEST_URL = (
    "https://api.github.com/repos/Gustavo1490/pollo-o-vendedor-apk/releases/latest"
)
GITHUB_LATEST_CACHE_KEY = "app_version_github_latest"
GITHUB_LATEST_CACHE_TTL = 180


def _extract_suggested_version_code(title: str, tag_name: str) -> int:
    """Extrae el código de versión desde el título del release o el último segmento del tag."""
    title_match = re.search(r"\bv(\d+)\b", title or "", re.IGNORECASE)
    if title_match:
        return max(int(title_match.group(1)), 1)
    trailing_match = re.search(r"(\d+)\s*$", title or "")
    if trailing_match:
        return max(int(trailing_match.group(1)), 1)
    tag_digits = re.findall(r"\d+", tag_name or "")
    if tag_digits:
        return max(int(tag_digits[-1]), 1)
    return 1


class AppVersionGithubLatestView(APIView):
    permission_classes = [IsAuthenticated, IsGerenciaOrAdmin]

    def get(self, request):
        cached = cache.get(GITHUB_LATEST_CACHE_KEY)
        if cached is not None:
            return Response(cached)

        req = urllib.request.Request(
            GITHUB_RELEASES_LATEST_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "pollo-o-backend",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_status = (
                status.HTTP_503_SERVICE_UNAVAILABLE
                if exc.code in (403, 429, 503, 504)
                else status.HTTP_502_BAD_GATEWAY
            )
            return Response(
                {"detail": f"GitHub respondió con estado {exc.code} al consultar el último release."},
                status=err_status,
            )
        except TimeoutError:
            return Response(
                {"detail": "Tiempo de espera agotado al consultar la última versión en GitHub."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except (urllib.error.URLError, json.JSONDecodeError, ValueError):
            return Response(
                {"detail": "No se pudo consultar la última versión en GitHub. Intenta de nuevo más tarde."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        tag_name = str(data.get("tag_name") or "").strip()
        version_name = re.sub(r"^[vV]+", "", tag_name)
        title = str(data.get("name") or "").strip()
        release_notes = str(data.get("body") or "").strip()
        published_at = data.get("published_at") or ""

        download_url = DEFAULT_APK_DOWNLOAD_URL
        for asset in data.get("assets") or []:
            if (
                isinstance(asset, dict)
                and asset.get("name") == "pollo-o-vendedor.apk"
                and asset.get("browser_download_url")
            ):
                download_url = str(asset["browser_download_url"])
                break

        payload = {
            "tag_name": tag_name,
            "version_name": version_name,
            "suggested_version_code": _extract_suggested_version_code(title, tag_name),
            "release_notes": release_notes,
            "download_url": download_url,
            "published_at": published_at,
        }
        cache.set(GITHUB_LATEST_CACHE_KEY, payload, timeout=GITHUB_LATEST_CACHE_TTL)
        return Response(payload)
