from django.apps import AppConfig


def _enable_sqlite_wal(sender, connection, **kwargs):
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA busy_timeout=30000;")
            cursor.execute("PRAGMA foreign_keys=ON;")


class BodegaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "bodega"
    verbose_name = "Bodega"

    def ready(self):
        from django.db.backends.signals import connection_created

        connection_created.connect(_enable_sqlite_wal, dispatch_uid="sqlite_wal_pragma")
