from datetime import timedelta
import hashlib
import logging
import re
import secrets

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import PasswordResetToken

logger = logging.getLogger(__name__)


def hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()


def smtp_esta_configurado() -> bool:
    return bool((getattr(settings, "EMAIL_HOST", "") or "").strip())


def build_reset_url(raw_token: str) -> str:
    base = (getattr(settings, "FRONTEND_BASE_URL", "http://localhost:5173") or "").rstrip("/")
    return f"{base}/login?reset_token={raw_token}"


def crear_token_recuperacion(user, *, creado_por=None, ip: str = "", minutos: int = 30):
    now = timezone.now()
    PasswordResetToken.objects.filter(user=user, usado_en__isnull=True, expira_en__gt=now).update(
        expira_en=now
    )
    raw_token = secrets.token_urlsafe(32)
    token_obj = PasswordResetToken.objects.create(
        user=user,
        token_hash=hash_reset_token(raw_token),
        creado_por=creado_por,
        ip_solicitud=(ip or "")[:64],
        expira_en=now + timedelta(minutes=minutos),
    )
    return token_obj, raw_token


def enviar_correo_recuperacion(user, reset_url: str) -> bool:
    if not smtp_esta_configurado() or not (user.email or "").strip():
        return False
    subject = "Recuperación de contraseña - Depósito Olanchito"
    nombre = user.get_full_name().strip() or user.username
    body = (
        f"Hola {nombre},\n\n"
        f"Se solicitó un restablecimiento de contraseña para tu cuenta ({user.username}).\n"
        f"Abre el siguiente enlace para definir una nueva contraseña (válido por 30 minutos):\n\n"
        f"{reset_url}\n\n"
        f"Si no solicitaste este cambio, ignora este mensaje."
    )
    try:
        send_mail(
            subject,
            body,
            getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@depositoolanchito.hn"),
            [user.email.strip()],
            fail_silently=False,
        )
        return True
    except Exception:
        logger.exception("No se pudo enviar correo de recuperación para %s", user.username)
        return False


def validar_fortaleza_password(password: str, user) -> None:
    if not password or len(password) < 8:
        raise ValidationError({"new_password": ["La contraseña debe tener al menos 8 caracteres."]})
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValidationError(
            {"new_password": ["La contraseña debe incluir al menos una letra y un número."]}
        )
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        raise ValidationError({"new_password": list(exc.messages)}) from exc
