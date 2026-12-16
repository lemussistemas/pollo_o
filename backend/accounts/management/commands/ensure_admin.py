import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from accounts.models import Role, RoleCode


class Command(BaseCommand):
    help = "Crea o asegura de forma idempotente el superusuario administrador desde variables de entorno."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="Actualiza la contraseña si el usuario ya existe.",
        )

    def handle(self, *args, **options):
        User = get_user_model()
        username = (os.environ.get("DJANGO_SUPERUSER_USERNAME") or "admin").strip() or "admin"
        email = (os.environ.get("DJANGO_SUPERUSER_EMAIL") or "admin@depositoolanchito.hn").strip()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD") or ""
        reset_password = bool(options.get("reset_password"))

        admin_role = Role.objects.filter(code=RoleCode.ADMIN).first()
        user = User.objects.filter(username=username).first()

        if user is not None:
            changed_fields = []
            if not user.is_superuser:
                user.is_superuser = True
                changed_fields.append("is_superuser")
            if not user.is_staff:
                user.is_staff = True
                changed_fields.append("is_staff")
            if not user.is_active:
                user.is_active = True
                changed_fields.append("is_active")
            if email and user.email != email:
                user.email = email
                changed_fields.append("email")
            if admin_role is not None and user.role_id is None:
                user.role = admin_role
                changed_fields.append("role")
            if reset_password and password:
                user.set_password(password)
                changed_fields.append("password")

            if changed_fields:
                user.save(update_fields=changed_fields)
                self.stdout.write(self.style.SUCCESS(f"Superusuario '{username}' actualizado ({', '.join(changed_fields)})."))
            else:
                self.stdout.write(f"Superusuario '{username}' ya existe y está al día.")
            return

        if not password:
            self.stdout.write(
                self.style.WARNING(
                    f"DJANGO_SUPERUSER_PASSWORD no está definida; se omitió la creación de '{username}'."
                )
            )
            return

        user = User.objects.create_superuser(username=username, email=email, password=password)
        if admin_role is not None and user.role_id is None:
            user.role = admin_role
            user.save(update_fields=["role"])
        self.stdout.write(self.style.SUCCESS(f"Superusuario '{username}' creado correctamente."))
