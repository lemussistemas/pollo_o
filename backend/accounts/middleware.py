from django.contrib.auth import get_user_model
from django.utils import timezone


class LastSeenMiddleware:
    """Actualiza `last_seen_at` del usuario autenticado como máximo cada 45 segundos."""

    MIN_INTERVAL_SECONDS = 45

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False) and getattr(user, "pk", None):
            now = timezone.now()
            last_seen = getattr(user, "last_seen_at", None)
            if last_seen is None or (now - last_seen).total_seconds() > self.MIN_INTERVAL_SECONDS:
                try:
                    User = get_user_model()
                    User.objects.filter(pk=user.pk).update(last_seen_at=now)
                    user.last_seen_at = now
                except Exception:
                    pass
        return response
