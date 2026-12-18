from django.db import migrations

from accounts.catalog import PERMISSIONS, ROLES, level_for


def sincronizar_catalogo_permisos(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Permission = apps.get_model("accounts", "Permission")
    RolePermission = apps.get_model("accounts", "RolePermission")

    roles = {}
    for item in ROLES:
        role, _ = Role.objects.update_or_create(
            code=item["code"],
            defaults={
                "name": item["name"],
                "summary": item["summary"],
                "description": item["description"],
                "sort_order": item["sort_order"],
                "is_system": True,
            },
        )
        roles[role.code] = role

    # Incluir cualquier otro rol existente en BD para no dejar permisos huérfanos.
    for role in Role.objects.all():
        roles.setdefault(role.code, role)

    for code, module, name, description, sort_order in PERMISSIONS:
        perm, _ = Permission.objects.update_or_create(
            code=code,
            defaults={
                "module": module,
                "name": name,
                "description": description,
                "sort_order": sort_order,
            },
        )
        for role_code, role in roles.items():
            RolePermission.objects.update_or_create(
                role=role,
                permission=perm,
                defaults={"level": level_for(role_code, code)},
            )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0010_habilitar_permisos_caja"),
    ]

    operations = [
        migrations.RunPython(sincronizar_catalogo_permisos, migrations.RunPython.noop),
    ]
