from django.http import JsonResponse

from accounts.authentication import PolloJWTAuthentication
from core.exceptions import build_error_payload


class GlobalExceptionMiddleware:
    """Middleware de respaldo para capturar excepciones fuera de DRF y devolver JSON estándar."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        user = getattr(request, "user", None)
        if (user is None or not getattr(user, "is_authenticated", False)) and request.META.get(
            "HTTP_AUTHORIZATION"
        ):
            try:
                auth_result = PolloJWTAuthentication().authenticate(request)
                if auth_result is not None:
                    request.user = auth_result[0]
            except Exception:
                pass

        payload, http_status = build_error_payload(exception, request=request)
        return JsonResponse(payload, status=http_status)
