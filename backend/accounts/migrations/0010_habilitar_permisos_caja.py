from django.db import migrations


CAJA_PERMISSIONS = [
    (
        "caja.ver",
        "caja",
        "Ver caja y cuentas por cobrar",
        "Consultar turnos de caja, arqueos, cuentas por cobrar y vouchers de clientes.",
        82,
    ),
    (
        "caja.operar",
        "caja",
        "Operar turnos de caja",
        "Abrir turnos de caja, registrar egresos, cambio de sencillo y cerrar/arquear caja.",
        84,
    ),
]

ROLE_CAJA_GRANTS = {
    "admin": {"caja.ver": "full", "caja.operar": "full"},
    "gerencia": {"caja.ver": "full", "caja.operar": "full"},
    "facturacion": {"caja.ver": "operate", "caja.operar": "operate"},
    "contador": {"caja.ver": "full"},
    "chequeo": {"caja.ver": "view"},
}


def habilitar_permisos_caja(apps, schema_editor):
    Permission = apps.get_model("accounts", "Permission")
    Role = apps.get_model("accounts", "Role")
    RolePermission = apps.get_model("accounts", "RolePermission")

    perms = {}
    for code, module, name, description, sort_order in CAJA_PERMISSIONS:
        perm, _ = Permission.objects.update_or_create(
            code=code,
            defaults={
                "module": module,
                "name": name,
                "description": description,
                "sort_order": sort_order,
            },
        )
        perms[code] = perm

    for role in Role.objects.all():
        role_grants = ROLE_CAJA_GRANTS.get(role.code, {})
        for code, perm in perms.items():
            target_level = role_grants.get(code)
            if target_level is not None:
                RolePermission.objects.update_or_create(
                    role=role,
                    permission=perm,
                    defaults={"level": target_level},
                )
            else:
                RolePermission.objects.get_or_create(
                    role=role,
                    permission=perm,
                    defaults={"level": "none"},
                )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0009_passwordresettoken_alertasistema_and_more"),
    ]

    operations = [
        migrations.RunPython(habilitar_permisos_caja, migrations.RunPython.noop),
    ]
