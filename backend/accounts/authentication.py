import time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken


def _revocation_ttl_default() -> int:
    jwt_cfg = getattr(settings, "SIMPLE_JWT", {}) or {}
    lifetime = jwt_cfg.get("REFRESH_TOKEN_LIFETIME")
    if lifetime is not None:
        return max(int(lifetime.total_seconds()), 60)
    return 7 * 24 * 3600


def blacklist_token_jti(jti: str | None, exp_ts: int | float | None = None) -> None:
    if not jti:
        return
    ttl = _revocation_ttl_default()
    if exp_ts is not None:
        remaining = int(float(exp_ts) - time.time())
        if remaining <= 0:
            return
        ttl = remaining
    cache.set(f"jwt_blacklist:{jti}", 1, timeout=ttl)


def is_token_blacklisted(jti: str | None) -> bool:
    if not jti:
        return False
    return bool(cache.get(f"jwt_blacklist:{jti}"))


def invalidate_user_tokens(user_id: int) -> None:
    cache.set(f"jwt_user_revoked_after:{user_id}", time.time(), timeout=_revocation_ttl_default())
    clear_active_session(user_id)


SESSION_REPLACED_MESSAGE = (
    "Tu sesión se cerró automáticamente porque se inició sesión en esta cuenta desde otro dispositivo. "
    "Si no fuiste tú, avisa al administrador para que evalúe cambiar la contraseña."
)


def register_active_session(
    user_id: int,
    session_id: str,
    jti: str = "",
    exp_ts: int | float | None = None,
) -> bool:
    previous = cache.get(f"active_session:{user_id}")
    replaced = False
    if isinstance(previous, dict):
        prev_jti = previous.get("jti")
        prev_sid = previous.get("session_id")
        if not (prev_jti and is_token_blacklisted(prev_jti)):
            replaced = True
            if prev_sid and prev_sid != session_id:
                cache.set(f"replaced_session:{prev_sid}", 1, timeout=_revocation_ttl_default())

    ttl = _revocation_ttl_default()
    if exp_ts is not None:
        remaining = int(float(exp_ts) - time.time())
        if remaining > 0:
            ttl = remaining
    cache.set(
        f"active_session:{user_id}",
        {"session_id": session_id, "jti": jti, "exp": exp_ts},
        timeout=ttl,
    )
    return replaced


def is_session_replaced(session_id: str | None) -> bool:
    if not session_id:
        return False
    return bool(cache.get(f"replaced_session:{session_id}"))


def is_active_session_mismatch(user_id: int, session_id: str | None) -> bool:
    if not session_id:
        return False
    data = cache.get(f"active_session:{user_id}")
    if not isinstance(data, dict):
        return False
    active_sid = data.get("session_id")
    return bool(active_sid and active_sid != session_id)


def has_active_session(user_id: int) -> bool:
    data = cache.get(f"active_session:{user_id}")
    if not data:
        return False
    jti = data.get("jti") if isinstance(data, dict) else None
    if jti and is_token_blacklisted(jti):
        clear_active_session(user_id)
        return False
    return True


def get_active_session_id(user_id: int) -> str | None:
    if not has_active_session(user_id):
        return None
    data = cache.get(f"active_session:{user_id}")
    if isinstance(data, dict):
        return data.get("session_id")
    return None


def mark_session_replaced(session_id: str | None) -> None:
    if session_id:
        cache.set(f"replaced_session:{session_id}", 1, timeout=_revocation_ttl_default())


def clear_active_session(user_id: int) -> None:
    cache.delete(f"active_session:{user_id}")


def _is_user_token_revoked(user_id: int, iat: int | float | None) -> bool:
    revoked_after = cache.get(f"jwt_user_revoked_after:{user_id}")
    if revoked_after is None or iat is None:
        return False
    return float(iat) <= float(revoked_after)


class LoginFailedRateThrottle(ScopedRateThrottle):
    """
    Limita los intentos de login fallidos por IP (scope='login', ej. 5/minute)
    sin bloquear inicios de sesión legítimos desde la misma red.
    """

    scope = "login"

    def _resolve_rate(self, view=None) -> bool:
        resolved_scope = getattr(view, self.scope_attr, None) if view is not None else None
        self.scope = resolved_scope or self.scope
        self.rate = self.get_rate()
        if not self.rate:
            return False
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return True

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }

    def allow_request(self, request, view):
        if not self._resolve_rate(view):
            return True
        self.key = self.get_cache_key(request, view)
        if self.key is None:
            return True
        self.history = self.cache.get(self.key, [])
        self.now = self.timer()
        while self.history and self.history[-1] <= self.now - self.duration:
            self.history.pop()
        if len(self.history) >= self.num_requests:
            return self.throttle_failure()
        return True

    @classmethod
    def record_failed_attempt(cls, request, view) -> None:
        throttle = cls()
        if not throttle._resolve_rate(view):
            return
        key = throttle.get_cache_key(request, view)
        if key is None:
            return
        now = throttle.timer()
        history = throttle.cache.get(key, [])
        while history and history[-1] <= now - throttle.duration:
            history.pop()
        history.insert(0, now)
        throttle.cache.set(key, history, throttle.duration)


class PolloJWTAuthentication(JWTAuthentication):
    """Autenticación JWT que valida usuario activo, lista negra de JTI y revocación por usuario."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        session_id = validated_token.get("session_id")
        if is_session_replaced(session_id) or is_active_session_mismatch(user.pk, session_id):
            raise AuthenticationFailed(SESSION_REPLACED_MESSAGE, code="SESSION_REPLACED")
        if is_token_blacklisted(validated_token.get("jti")):
            raise AuthenticationFailed("Tu sesión fue cerrada. Inicia sesión nuevamente.", code="token_revoked")
        if _is_user_token_revoked(user.pk, validated_token.get("iat")):
            raise AuthenticationFailed("Tu sesión fue revocada. Inicia sesión nuevamente.", code="token_revoked")
        return user


def issue_access_from_refresh(raw_refresh: str) -> str:
    """Valida el refresh token, usuario activo y revocaciones; retorna nuevo access token."""
    try:
        refresh = RefreshToken(raw_refresh)
    except TokenError as exc:
        raise InvalidToken(exc.args[0]) from exc

    jti = refresh.get("jti")
    if is_token_blacklisted(jti):
        raise AuthenticationFailed("Tu sesión fue cerrada. Inicia sesión nuevamente.", code="token_revoked")

    user_id = refresh.get("user_id")
    User = get_user_model()
    user = User.objects.filter(pk=user_id).first()
    if user is None or not user.is_active:
        raise AuthenticationFailed("Tu usuario está inactivo o no existe. Inicia sesión nuevamente.", code="user_inactive")
    if _is_user_token_revoked(user.pk, refresh.get("iat")):
        raise AuthenticationFailed("Tu sesión fue revocada. Inicia sesión nuevamente.", code="token_revoked")
    session_id = refresh.get("session_id")
    if is_session_replaced(session_id) or is_active_session_mismatch(user.pk, session_id):
        raise AuthenticationFailed(SESSION_REPLACED_MESSAGE, code="SESSION_REPLACED")

    return str(refresh.access_token)
