import logging
import re

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied, ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import Throttled
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)

EXACT_TRANSLATIONS = {
    "Authentication credentials were not provided.": "Debes iniciar sesión para realizar esta acción.",
    "Given token not valid for any token type": "Tu sesión venció o el token es inválido. Inicia sesión nuevamente.",
    "Token is invalid or expired": "Tu sesión venció. Inicia sesión nuevamente.",
    "Token is expired": "Tu sesión venció. Inicia sesión nuevamente.",
    "Invalid token.": "Token de sesión inválido. Inicia sesión nuevamente.",
    "User is inactive": "Tu usuario está inactivo. Contacta a Gerencia.",
    "User not found": "Usuario no encontrado.",
    "No active account found with the given credentials": "Usuario o contraseña incorrectos.",
    "Unable to log in with provided credentials.": "Usuario o contraseña incorrectos.",
    "You do not have permission to perform this action.": "No tienes permisos para realizar esta acción.",
    "Not found.": "El recurso solicitado no existe o fue eliminado.",
    "Invalid page.": "La página solicitada no existe.",
    "This field is required.": "Este campo es obligatorio.",
    "This field may not be blank.": "Este campo no puede estar vacío.",
    "This field may not be null.": "Este campo no puede estar vacío.",
    "Enter a valid number.": "Ingresa un número válido.",
    "A valid integer is required.": "Ingresa un número entero válido.",
    "Enter a valid email address.": "Ingresa un correo electrónico válido.",
    "Invalid pk": "El registro seleccionado no existe.",
}


def _translate_text(text: str) -> str:
    cleaned = text.strip()
    if cleaned in EXACT_TRANSLATIONS:
        return EXACT_TRANSLATIONS[cleaned]
    if cleaned.startswith("No ") and cleaned.endswith("matches the given query."):
        return "El recurso solicitado no existe o fue eliminado."
    if re.match(r'^Method "[A-Z]+" not allowed\.$', cleaned):
        return "Método no permitido para esta operación."
    if cleaned.startswith("Token ") and ("invalid" in cleaned.lower() or "expired" in cleaned.lower()):
        return "Tu sesión venció. Inicia sesión nuevamente."
    return text


def _translate_payload(data):
    if isinstance(data, dict):
        return {k: _translate_payload(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_translate_payload(item) for item in data]
    if isinstance(data, str):
        return _translate_text(data)
    return data


def custom_exception_handler(exc, context):
    if isinstance(exc, Http404):
        return Response(
            {"detail": "El recurso solicitado no existe o fue eliminado."},
            status=status.HTTP_404_NOT_FOUND,
        )
    if isinstance(exc, DjangoPermissionDenied):
        return Response(
            {"detail": "No tienes permisos para realizar esta acción."},
            status=status.HTTP_403_FORBIDDEN,
        )
    if isinstance(exc, DjangoValidationError):
        msg = " ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
        return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, Throttled):
        wait_s = int(exc.wait) + 1 if exc.wait is not None else 60
        return Response(
            {"detail": f"Demasiados intentos fallidos. Espera {wait_s} segundos antes de reintentar."},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(wait_s)},
        )

    response = exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled exception in API view", exc_info=exc)
        return Response(
            {"detail": "Ocurrió un error interno en el servidor. Intenta de nuevo o contacta a soporte."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    response.data = _translate_payload(response.data)
    if isinstance(response.data, dict) and hasattr(exc, "get_codes") and exc.get_codes() == "SESSION_REPLACED":
        response.data["code"] = "SESSION_REPLACED"
    return response
