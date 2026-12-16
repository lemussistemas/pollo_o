from datetime import timedelta
import json
import re
import secrets
import urllib.error
import urllib.request
import uuid

from django.contrib.auth import authenticate
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .audit import client_ip_from_request, registrar_auditoria
from .authentication import (
    LoginFailedRateThrottle,
    blacklist_token_jti,
    clear_active_session,
    get_active_session_id,
    has_active_session,
    invalidate_user_tokens,
    issue_access_from_refresh,
    mark_session_replaced,
    register_active_session,
)
from .catalog import NOMBRE, POLITICA_DEVOLUCION, PUNTOS, VEHICULOS, flujo_for
from .models import (
    DEFAULT_APK_DOWNLOAD_URL,
    AccessLevel,
    AppVersionConfig,
    PasswordResetToken,
    PermisoUbicacionUsuario,
    Permission,
    Role,
    RoleCode,
    RolePermission,
    SessionTakeoverRequest,
    SessionTakeoverStatus,
    User,
    UserPermission,
)
from .password_reset import (
    build_reset_url,
    crear_token_recuperacion,
    enviar_correo_recuperacion,
    hash_reset_token,
    smtp_esta_configurado,
    validar_fortaleza_password,
)
from .permissions import IsAdminOnly, IsGerenciaOnly, require_access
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
        if has_active_session(user.pk):
            old_sid = get_active_session_id(user.pk) or ""
            takeover = SessionTakeoverRequest.objects.create(
                user=user,
                old_session=old_sid,
                status=SessionTakeoverStatus.PENDING,
                challenge_token=secrets.token_urlsafe(32),
                ip_address=ip or "",
                expires_at=timezone.now() + timedelta(seconds=8),
            )
            return Response(
                {
                    "status": "TAKEOVER_PENDING",
                    "request_id": str(takeover.id),
                    "challenge_token": takeover.challenge_token,
                    "expires_in": 8,
                },
                status=status.HTTP_202_ACCEPTED,
            )

        user = User.objects.with_access().get(pk=user.pk)
        session_id = str(uuid.uuid4())
        refresh = RefreshToken.for_user(user)
        refresh["session_id"] = session_id
        register_active_session(
            user.pk,
            session_id,
            str(refresh.get("jti") or ""),
            refresh.get("exp"),
        )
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
                "replaced_previous_session": False,
            }
        )


class SessionStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        now = timezone.now()
        req = (
            SessionTakeoverRequest.objects.filter(
                user=request.user,
                status=SessionTakeoverStatus.PENDING,
                expires_at__gt=now,
            )
            .order_by("-created_at")
            .first()
        )
        if req is None:
            return Response({"pending": False, "request_id": None, "remaining_seconds": 0})
        remaining = max(1, int((req.expires_at - now).total_seconds() + 0.999))
        return Response(
            {
                "pending": True,
                "request_id": str(req.id),
                "remaining_seconds": remaining,
                "ip_address": req.ip_address,
            }
        )


class TakeoverRespondView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        action = str(request.data.get("action") or "").strip().upper()
        if action not in {"KEEP_OLD", "USE_NEW"}:
            return Response(
                {"detail": "Acción inválida. Usa KEEP_OLD o USE_NEW."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            req = (
                SessionTakeoverRequest.objects.select_for_update()
                .filter(pk=pk, user=request.user)
                .first()
            )
            if req is None:
                return Response(
                    {"detail": "Solicitud de sesión no encontrada."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if action == "KEEP_OLD":
                req.status = SessionTakeoverStatus.REJECTED
                req.save(update_fields=["status"])
                registrar_auditoria(
                    usuario=request.user,
                    modulo="AUTH",
                    accion="ALERTA_SEGURIDAD_ACCESO_RECHAZADO",
                    detalle=(
                        f"Intento de acceso rechazado en la cuenta {request.user.username} "
                        f"desde {req.ip_address or 'IP desconocida'}. El usuario reportó que no era él."
                    ),
                    referencia=request.user.username,
                    origen="WEB",
                )
                return Response(
                    {
                        "status": "REJECTED",
                        "detail": "Sesión mantenida y alerta enviada al administrador.",
                    }
                )

            req.status = SessionTakeoverStatus.APPROVED
            req.save(update_fields=["status"])
            mark_session_replaced(req.old_session)
            clear_active_session(request.user.pk)
            return Response(
                {
                    "status": "APPROVED",
                    "detail": "Sesión anterior cerrada.",
                }
            )


class TakeoverLoginStatusView(APIView):
    permission_classes = []
    authentication_classes = []

    def post(self, request):
        request_id = str(request.data.get("request_id") or "").strip()
        challenge_token = str(request.data.get("challenge_token") or "").strip()
        if not request_id or not challenge_token:
            return Response(
                {"detail": "Faltan request_id o challenge_token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            req = (
                SessionTakeoverRequest.objects.select_for_update()
                .filter(pk=request_id, challenge_token=challenge_token)
                .first()
            )
            if req is None:
                return Response(
                    {"detail": "Solicitud no encontrada o token inválido."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if req.status == SessionTakeoverStatus.REJECTED:
                return Response(
                    {
                        "detail": "La sesión activa rechazó este inicio de sesión y reportó el intento al administrador."
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            now = timezone.now()
            if req.status == SessionTakeoverStatus.APPROVED or now >= req.expires_at:
                if req.status == SessionTakeoverStatus.PENDING:
                    req.status = SessionTakeoverStatus.APPROVED
                    req.save(update_fields=["status"])

                mark_session_replaced(req.old_session)
                user = User.objects.with_access().get(pk=req.user_id)
                session_id = str(uuid.uuid4())
                refresh = RefreshToken.for_user(user)
                refresh["session_id"] = session_id
                register_active_session(
                    user.pk,
                    session_id,
                    str(refresh.get("jti") or ""),
                    refresh.get("exp"),
                )
                registrar_auditoria(
                    usuario=user,
                    modulo="AUTH",
                    accion="LOGIN_REEMPLAZA_SESION",
                    detalle=f"Inicio de sesión web ({user.username}) reemplazó una sesión anterior desde IP {req.ip_address or 'desconocida'}.",
                    referencia=user.username,
                    origen="WEB",
                )
                registrar_auditoria(
                    usuario=user,
                    modulo="AUTH",
                    accion="LOGIN",
                    detalle=f"Inicio de sesión web ({user.username}) desde IP {req.ip_address or 'desconocida'}.",
                    referencia=user.username,
                    origen="WEB",
                )
                return Response(
                    {
                        "access": str(refresh.access_token),
                        "refresh": str(refresh),
                        "user": UserSerializer(user).data,
                        "replaced_previous_session": True,
                    },
                    status=status.HTTP_200_OK,
                )

            remaining = max(1, int((req.expires_at - now).total_seconds() + 0.999))
            return Response(
                {
                    "status": "TAKEOVER_PENDING",
                    "remaining_seconds": remaining,
                },
                status=status.HTTP_202_ACCEPTED,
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
        clear_active_session(request.user.pk)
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
        target_role_id = request.data.get("role_id")
        if target_role_id and Role.objects.filter(pk=target_role_id, code=RoleCode.ADMIN).exists() and not request.user.is_admin_role():
            raise PermissionDenied("Solo el Administrador del sistema puede crear usuarios con rol Administrador.")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        user = User.objects.with_access().get(pk=user.pk)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = User.objects.with_access()
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_permissions(self):
        if self.request.method == "DELETE":
            return [IsAuthenticated(), IsAdminOnly()]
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
        # Solo Admin puede editar o promover a rol Admin
        target_role_id = request.data.get("role_id")
        if (instance.is_admin_role() or (target_role_id and Role.objects.filter(pk=target_role_id, code=RoleCode.ADMIN).exists())) and not request.user.is_admin_role():
            raise PermissionDenied("Solo el Administrador del sistema puede modificar o asignar el rol Administrador.")
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        if not user.is_active:
            invalidate_user_tokens(user.pk)
        user = User.objects.with_access().get(pk=user.pk)
        return Response(UserSerializer(user).data)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.pk == request.user.pk:
            raise ValidationError({"detail": "No puedes eliminar tu propio usuario activo."})
        if instance.is_admin_role():
            otro_admin = (
                User.objects.filter(is_active=True)
                .filter(Q(is_superuser=True) | Q(role__code=RoleCode.ADMIN))
                .exclude(pk=instance.pk)
                .exists()
            )
            if not otro_admin:
                raise ValidationError({"detail": "Debe quedar al menos un usuario Administrador activo."})
        username = instance.username
        user_id = instance.pk
        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError(
                {
                    "detail": (
                        f"El usuario '{username}' tiene historial operativo o contable asociado y no puede "
                        f"eliminarse físicamente. Desactívalo en su lugar."
                    )
                }
            ) from exc
        invalidate_user_tokens(user_id)
        registrar_auditoria(
            usuario=request.user,
            modulo="USUARIOS",
            accion="USUARIO_ELIMINADO",
            detalle=f"Usuario '{username}' eliminado por {request.user.username}.",
            referencia=username,
            origen="WEB",
        )
        return Response({"deleted": True, "id": user_id, "username": username}, status=status.HTTP_200_OK)


class UserPermissionsUpdateView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOnly]

    def put(self, request, pk):
        target = get_object_or_404(User.objects.with_access(), pk=pk)
        if target.is_admin_role():
            raise ValidationError({"detail": "El rol Administrador siempre tiene acceso completo."})

        if request.data.get("reset_to_role"):
            UserPermission.objects.filter(user=target).delete()
            registrar_auditoria(
                usuario=request.user,
                modulo="USUARIOS",
                accion="PERMISOS_USUARIO_RESTABLECIDOS",
                detalle=f"Permisos de '{target.username}' restablecidos a los valores de su rol.",
                referencia=target.username,
                origen="WEB",
            )
            target = User.objects.with_access().get(pk=target.pk)
            return Response(UserSerializer(target).data)

        raw_perms = request.data.get("permissions")
        if not isinstance(raw_perms, dict):
            raise ValidationError({"permissions": "Envía un objeto {codigo_permiso: nivel}."})

        valid_levels = set(AccessLevel.values)
        all_perms = {p.code: p for p in Permission.objects.all()}
        role_defaults = (
            {g.permission.code: g.level for g in target.role.grants.all()} if target.role_id else {}
        )

        with transaction.atomic():
            for code, level in raw_perms.items():
                if code not in all_perms:
                    raise ValidationError({"permissions": f"Permiso desconocido: {code}"})
                if level not in valid_levels:
                    raise ValidationError({"permissions": f"Nivel inválido '{level}' para {code}."})
                perm_obj = all_perms[code]
                if role_defaults.get(code, AccessLevel.NONE) == level:
                    UserPermission.objects.filter(user=target, permission=perm_obj).delete()
                else:
                    UserPermission.objects.update_or_create(
                        user=target,
                        permission=perm_obj,
                        defaults={"level": level},
                    )

        registrar_auditoria(
            usuario=request.user,
            modulo="USUARIOS",
            accion="PERMISOS_USUARIO_ACTUALIZADOS",
            detalle=f"Permisos individuales actualizados para '{target.username}' por {request.user.username}.",
            referencia=target.username,
            origen="WEB",
        )
        target = User.objects.with_access().get(pk=target.pk)
        return Response(UserSerializer(target).data)


class RolePermissionsUpdateView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOnly]

    def put(self, request, pk):
        role = get_object_or_404(Role, pk=pk)
        if role.code == RoleCode.ADMIN:
            raise ValidationError({"detail": "Los permisos del rol Administrador no se pueden restringir."})
        raw_perms = request.data.get("permissions")
        if not isinstance(raw_perms, dict):
            raise ValidationError({"permissions": "Envía un objeto {codigo_permiso: nivel}."})
        valid_levels = set(AccessLevel.values)
        all_perms = {p.code: p for p in Permission.objects.all()}
        with transaction.atomic():
            for code, level in raw_perms.items():
                if code not in all_perms:
                    raise ValidationError({"permissions": f"Permiso desconocido: {code}"})
                if level not in valid_levels:
                    raise ValidationError({"permissions": f"Nivel inválido '{level}' para {code}."})
                RolePermission.objects.update_or_create(
                    role=role,
                    permission=all_perms[code],
                    defaults={"level": level},
                )
        registrar_auditoria(
            usuario=request.user,
            modulo="USUARIOS",
            accion="PERMISOS_ROL_ACTUALIZADOS",
            detalle=f"Permisos del rol '{role.name}' actualizados por {request.user.username}.",
            referencia=role.code,
            origen="WEB",
        )
        role = (
            Role.objects.annotate(active_users=Count("users", filter=Q(users__is_active=True)))
            .prefetch_related("grants__permission")
            .get(pk=role.pk)
        )
        return Response(RoleSerializer(role).data)


class IsGerenciaOrAdmin(BasePermission):
    message = "Solo Gerencia o Administradores pueden modificar la versión de la app."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser:
            return True
        return bool(user.role_id and user.role.code in (RoleCode.ADMIN, RoleCode.GERENCIA))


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


class PermisoUbicacionMatrizView(APIView):
    permission_classes = [IsAuthenticated, IsGerenciaOnly]

    def get(self, request):
        from bodega.models import Ubicacion
        from clientes.models import PuntoVenta

        ubicaciones = [
            {
                "id": u.id,
                "codigo": u.codigo,
                "nombre": u.nombre,
                "tipo": u.tipo,
                "tipo_label": u.get_tipo_display(),
                "punto_venta_id": u.punto_venta_id,
            }
            for u in Ubicacion.objects.filter(activa=True).order_by("tipo", "nombre")
        ]
        puntos_venta = [
            {"id": pv.id, "code": pv.code, "name": pv.name}
            for pv in PuntoVenta.objects.filter(activo=True).order_by("sort_order", "name")
        ]
        usuarios = User.objects.with_access().order_by("first_name", "last_name", "username")
        return Response(
            {
                "ubicaciones": ubicaciones,
                "puntos_venta": puntos_venta,
                "usuarios": UserSerializer(usuarios, many=True).data,
            }
        )


class UserLocationPermissionsUpdateView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOnly]

    def put(self, request, pk):
        from bodega.models import Ubicacion
        from clientes.models import PuntoVenta

        target = get_object_or_404(User.objects.with_access(), pk=pk)
        if target.is_admin_role() or (target.role_id and target.role.code == RoleCode.GERENCIA):
            raise ValidationError(
                {"detail": "Los roles Administrador y Gerencia tienen acceso global sin restricciones de ubicación."}
            )

        if request.data.get("limpiar"):
            PermisoUbicacionUsuario.objects.filter(user=target).delete()
            registrar_auditoria(
                usuario=request.user,
                modulo="USUARIOS",
                accion="PERMISOS_UBICACION_LIMPIADOS",
                detalle=f"Restricciones por ubicación eliminadas para '{target.username}' (acceso general).",
                referencia=target.username,
                origen="WEB",
            )
            target = User.objects.with_access().get(pk=target.pk)
            return Response(UserSerializer(target).data)

        raw_items = request.data.get("permisos")
        if not isinstance(raw_items, list):
            raise ValidationError({"permisos": "Envía una lista de permisos de ubicación/punto de venta."})

        valid_ubics = set(Ubicacion.objects.filter(activa=True).values_list("id", flat=True))
        valid_pdvs = set(PuntoVenta.objects.filter(activo=True).values_list("id", flat=True))

        to_create = []
        seen_ubics = set()
        seen_pdvs = set()
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            ubic_id = item.get("ubicacion_id")
            pdv_id = item.get("punto_venta_id")
            puede_operar = bool(item.get("puede_operar"))
            puede_ver = bool(item.get("puede_ver")) or puede_operar
            if not puede_ver and not puede_operar:
                continue
            if ubic_id and pdv_id:
                raise ValidationError(
                    {"permisos": "Cada fila debe especificar ubicacion_id o punto_venta_id, no ambos."}
                )
            if ubic_id:
                uid = int(ubic_id)
                if uid not in valid_ubics:
                    raise ValidationError({"permisos": f"Ubicación inválida o inactiva: {uid}"})
                if uid in seen_ubics:
                    continue
                seen_ubics.add(uid)
                to_create.append(
                    PermisoUbicacionUsuario(
                        user=target,
                        ubicacion_id=uid,
                        puede_ver=puede_ver,
                        puede_operar=puede_operar,
                    )
                )
            elif pdv_id:
                pid = int(pdv_id)
                if pid not in valid_pdvs:
                    raise ValidationError({"permisos": f"Punto de venta inválido o inactivo: {pid}"})
                if pid in seen_pdvs:
                    continue
                seen_pdvs.add(pid)
                to_create.append(
                    PermisoUbicacionUsuario(
                        user=target,
                        punto_venta_id=pid,
                        puede_ver=puede_ver,
                        puede_operar=puede_operar,
                    )
                )

        with transaction.atomic():
            PermisoUbicacionUsuario.objects.filter(user=target).delete()
            if to_create:
                PermisoUbicacionUsuario.objects.bulk_create(to_create)

        registrar_auditoria(
            usuario=request.user,
            modulo="USUARIOS",
            accion="PERMISOS_UBICACION_ACTUALIZADOS",
            detalle=(
                f"Permisos por ubicación actualizados para '{target.username}' "
                f"({len(to_create)} asignación(es)) por {request.user.username}."
            ),
            referencia=target.username,
            origen="WEB",
        )
        target = User.objects.with_access().get(pk=target.pk)
        return Response(UserSerializer(target).data)


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "password_reset"

    def post(self, request):
        identifier = str(request.data.get("identifier") or request.data.get("username") or "").strip()
        if not identifier:
            raise ValidationError({"identifier": "Ingresa tu usuario o correo electrónico."})

        ip = client_ip_from_request(request) or ""
        user = (
            User.objects.filter(is_active=True)
            .filter(Q(username__iexact=identifier) | Q(email__iexact=identifier))
            .first()
        )
        smtp_ok = smtp_esta_configurado()
        sent = False
        if user is not None:
            _tok, raw_token = crear_token_recuperacion(user, ip=ip, minutos=30)
            reset_url = build_reset_url(raw_token)
            if smtp_ok and user.email:
                sent = enviar_correo_recuperacion(user, reset_url)
            registrar_auditoria(
                usuario=user,
                modulo="AUTH",
                accion="PASSWORD_RESET_SOLICITADO",
                detalle=f"Solicitud de recuperación para '{user.username}' desde IP {ip or 'desconocida'} (SMTP enviado: {sent}).",
                referencia=user.username,
                origen="WEB",
            )

        return Response(
            {
                "ok": True,
                "smtp_configured": smtp_ok,
                "email_sent": sent,
                "detail": (
                    "Si la cuenta existe y tiene correo configurado, enviamos un enlace temporal de recuperación."
                    if smtp_ok
                    else "El servidor no tiene correo SMTP configurado. Solicita al Administrador que genere tu enlace seguro de recuperación en Usuarios."
                ),
            },
            status=status.HTTP_200_OK,
        )


class PasswordResetVerifyView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        raw_token = str(request.query_params.get("token") or "").strip()
        if not raw_token:
            return Response({"valid": False, "detail": "Falta el token."}, status=status.HTTP_400_BAD_REQUEST)
        tok = (
            PasswordResetToken.objects.select_related("user")
            .filter(
                token_hash=hash_reset_token(raw_token),
                usado_en__isnull=True,
                expira_en__gt=timezone.now(),
                user__is_active=True,
            )
            .first()
        )
        if tok is None:
            return Response(
                {"valid": False, "detail": "El enlace o token es inválido o ya expiró."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                "valid": True,
                "username": tok.user.username,
                "expira_en": tok.expira_en.isoformat(),
            }
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "password_reset"

    def post(self, request):
        raw_token = str(request.data.get("token") or "").strip()
        new_password = request.data.get("new_password") or ""
        confirm_password = request.data.get("confirm_password") or ""

        if not raw_token:
            raise ValidationError({"token": "El token de recuperación es obligatorio."})
        if new_password != confirm_password:
            raise ValidationError({"confirm_password": "La confirmación de contraseña no coincide."})

        now = timezone.now()
        with transaction.atomic():
            tok = (
                PasswordResetToken.objects.select_for_update()
                .select_related("user")
                .filter(
                    token_hash=hash_reset_token(raw_token),
                    usado_en__isnull=True,
                    expira_en__gt=now,
                    user__is_active=True,
                )
                .first()
            )
            if tok is None:
                raise ValidationError({"token": "El enlace o token de recuperación es inválido o ya expiró."})

            user = tok.user
            validar_fortaleza_password(new_password, user)
            user.set_password(new_password)
            user.save(update_fields=["password"])
            tok.usado_en = now
            tok.save(update_fields=["usado_en"])
            PasswordResetToken.objects.filter(user=user, usado_en__isnull=True).exclude(pk=tok.pk).update(
                expira_en=now
            )

        invalidate_user_tokens(user.pk)
        registrar_auditoria(
            usuario=user,
            modulo="AUTH",
            accion="PASSWORD_RESET_COMPLETADO",
            detalle=f"Contraseña restablecida para '{user.username}' y sesiones activas cerradas.",
            referencia=user.username,
            origen="WEB",
        )
        return Response(
            {
                "ok": True,
                "detail": "Contraseña actualizada correctamente. Todas tus sesiones anteriores fueron cerradas.",
            }
        )


class AdminGenerateResetLinkView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOnly]

    def post(self, request, pk):
        target = get_object_or_404(User, pk=pk, is_active=True)
        ip = client_ip_from_request(request) or ""
        tok, raw_token = crear_token_recuperacion(target, creado_por=request.user, ip=ip, minutos=60)
        reset_url = build_reset_url(raw_token)
        smtp_sent = False
        if request.data.get("enviar_correo") and target.email:
            smtp_sent = enviar_correo_recuperacion(target, reset_url)

        registrar_auditoria(
            usuario=request.user,
            modulo="AUTH",
            accion="PASSWORD_RESET_ENLACE_ADMIN",
            detalle=f"Administrador {request.user.username} generó enlace de recuperación para '{target.username}'.",
            referencia=target.username,
            origen="WEB",
        )
        return Response(
            {
                "username": target.username,
                "token": raw_token,
                "reset_url": reset_url,
                "expira_en": tok.expira_en.isoformat(),
                "smtp_sent": smtp_sent,
            },
            status=status.HTTP_201_CREATED,
        )
