import hashlib
from decimal import Decimal, InvalidOperation

from django.core.cache import cache
from rest_framework.exceptions import ValidationError

from .models import AuditLog, AuditOrigen


def client_ip_from_request(request) -> str:
    if request is None:
        return ""
    xff = (request.META.get("HTTP_X_FORWARDED_FOR") or "").strip()
    if xff:
        return xff.split(",")[0].strip()[:45]
    return (request.META.get("REMOTE_ADDR") or "").strip()[:45]


def verificar_no_duplicado(
    *,
    scope: str,
    usuario_id: int | None,
    firma: str,
    idempotency_key: str = "",
    window_seconds: int = 5,
) -> None:
    """Evita duplicados por doble clic usando clave de idempotencia o ventana de 5s."""
    uid = usuario_id or 0
    idem = (idempotency_key or "").strip()
    if idem:
        key = f"idem:{scope}:{uid}:{hashlib.sha256(idem.encode()).hexdigest()[:32]}"
        if not cache.add(key, 1, timeout=300):
            raise ValidationError(
                {"detail": "Solicitud duplicada: esta clave de idempotencia ya fue procesada."}
            )
        return

    digest = hashlib.sha256(firma.encode()).hexdigest()[:32]
    key = f"dedup:{scope}:{uid}:{digest}"
    if not cache.add(key, 1, timeout=window_seconds):
        raise ValidationError(
            {"detail": "Operación duplicada detectada. Espera unos segundos antes de reintentar."}
        )


def registrar_auditoria(
    *,
    usuario=None,
    rol: str = "",
    modulo: str,
    accion: str,
    detalle: str = "",
    referencia: str = "",
    monto=None,
    origen: str = AuditOrigen.WEB,
) -> AuditLog:
    """Registra un evento operativo en la bitácora general del sistema."""
    user_obj = usuario if (usuario is not None and getattr(usuario, "is_authenticated", False)) else None

    resolved_rol = (rol or "").strip()
    if not resolved_rol and user_obj is not None:
        if getattr(user_obj, "role_id", None) and getattr(user_obj, "role", None):
            resolved_rol = user_obj.role.name or user_obj.role.code
        elif getattr(user_obj, "is_superuser", False):
            resolved_rol = "Gerencia"

    resolved_monto = None
    if monto is not None and monto != "":
        try:
            resolved_monto = Decimal(str(monto)).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError, TypeError):
            resolved_monto = None

    resolved_origen = (
        AuditOrigen.ANDROID
        if str(origen).upper() == AuditOrigen.ANDROID
        else AuditOrigen.WEB
    )

    return AuditLog.objects.create(
        usuario=user_obj,
        rol=resolved_rol[:64],
        modulo=str(modulo)[:64],
        accion=str(accion)[:80],
        detalle=str(detalle or ""),
        referencia=str(referencia or "")[:120],
        monto=resolved_monto,
        origen=resolved_origen,
    )
