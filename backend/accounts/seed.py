from django.db import transaction

from .catalog import PERMISSIONS, ROLES, level_for
from .models import Permission, Role, RolePermission, User

DEMO_PASSWORD = "Pollo2026"

# Plantilla operativa de Depósito Olanchito:
# - 1 Admin (control total, usuarios y permisos individuales)
# - 1 Gerencia
# - 2 Contabilidad
# - 5 Facturación (uno por cada punto de venta)
# - 3 Bodega / Inventario
# - 2 Vendedores
# - 1 Chequeo / Control (solo lectura, sin operaciones)
DEMO_USERS = [
    ("admin", "Administrador", "Sistema", "admin", True, True),
    ("gerencia", "Gerencia", "General", "gerencia", True, False),
    ("contador", "Contabilidad", "Principal", "contador", False, False),
    ("contabilidad2", "Auxiliar", "Contable", "contador", False, False),
    ("facturacion", "Facturación", "Sala de Ventas", "facturacion", False, False),
    ("caja_pulperias", "Facturación", "Pulperías", "facturacion", False, False),
    ("caja_bodegas", "Facturación", "Bodegas", "facturacion", False, False),
    ("caja_foranea", "Facturación", "Ruta Foránea", "facturacion", False, False),
    ("caja_opl", "Facturación", "OPL", "facturacion", False, False),
    ("inventario", "Encargado", "Bodega", "inventario", False, False),
    ("bodega2", "Auxiliar", "Bodega 1", "inventario", False, False),
    ("bodega3", "Auxiliar", "Bodega 2", "inventario", False, False),
    ("vendedor", "Vendedor", "Ruta 1 Olanchito", "vendedor", False, False),
    ("vendedor2", "Vendedor", "Ruta 2 Valle Arriba", "vendedor", False, False),
    ("chequeo", "Control y", "Chequeo Operativo", "chequeo", False, False),
]


@transaction.atomic
def seed():
    roles = {}
    for item in ROLES:
        role, _created = Role.objects.update_or_create(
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

    known_permissions = set()
    for code, module, name, description, sort_order in PERMISSIONS:
        permission, _created = Permission.objects.update_or_create(
            code=code,
            defaults={
                "module": module,
                "name": name,
                "description": description,
                "sort_order": sort_order,
            },
        )
        known_permissions.add(permission.code)
        for role in roles.values():
            RolePermission.objects.update_or_create(
                role=role,
                permission=permission,
                defaults={"level": level_for(role.code, permission.code)},
            )

    Permission.objects.exclude(code__in=known_permissions).delete()

    created_users = []
    for username, first_name, last_name, role_code, is_staff, is_superuser in DEMO_USERS:
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": first_name,
                "last_name": last_name,
                "role": roles[role_code],
                "is_staff": is_staff,
                "is_superuser": is_superuser,
                "is_active": True,
            },
        )
        if created:
            user.set_password(DEMO_PASSWORD)
            user.save(update_fields=["password"])
            created_users.append(username)
        else:
            changed = []
            if user.last_name == "Demo":
                user.first_name = first_name
                user.last_name = last_name
                changed.extend(["first_name", "last_name"])
            if user.role_id != roles[role_code].id:
                user.role = roles[role_code]
                changed.append("role")
            if user.is_staff != is_staff:
                user.is_staff = is_staff
                changed.append("is_staff")
            if user.is_superuser != is_superuser:
                user.is_superuser = is_superuser
                changed.append("is_superuser")
            if changed:
                user.save(update_fields=changed)

    from clientes.seed import seed_puntos
    from distribucion.seed import seed_vehiculos

    seed_puntos()
    seed_vehiculos()

    # Asignar camiones predeterminados a los 2 vendedores si aún no tienen vehículo
    from distribucion.models import Vehiculo

    c1 = Vehiculo.objects.filter(codigo="CAM-01").first() or Vehiculo.objects.order_by("id").first()
    c2 = Vehiculo.objects.filter(codigo="CAM-02").first() or Vehiculo.objects.order_by("id")[1:2].first()
    if c1:
        User.objects.filter(username="vendedor", vehiculo_asignado__isnull=True).update(vehiculo_asignado=c1)
    if c2:
        User.objects.filter(username="vendedor2", vehiculo_asignado__isnull=True).update(vehiculo_asignado=c2)

    return {
        "roles": len(roles),
        "permissions": len(known_permissions),
        "users_created": created_users,
    }
