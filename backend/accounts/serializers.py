import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .catalog import MODULE_LABELS
from .models import AccessLevel, AppVersionConfig, Permission, Role, RoleCode, User

USERNAME_PATTERN = re.compile(r"[a-z0-9._-]{3,150}")


def grant_payload(grant):
    permission = grant.permission
    return {
        "code": permission.code,
        "module": permission.module,
        "module_label": MODULE_LABELS.get(permission.module, permission.module),
        "name": permission.name,
        "description": permission.description,
        "level": grant.level,
        "level_label": grant.get_level_display(),
        "sort_order": permission.sort_order,
    }


class RoleSerializer(serializers.ModelSerializer):
    permissions = serializers.SerializerMethodField()
    active_users = serializers.IntegerField(read_only=True)

    class Meta:
        model = Role
        fields = (
            "id",
            "code",
            "name",
            "summary",
            "description",
            "sort_order",
            "active_users",
            "permissions",
        )

    def get_permissions(self, role):
        grants = sorted(role.grants.all(), key=lambda grant: grant.permission.sort_order)
        return [grant_payload(grant) for grant in grants]


class RoleBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ("id", "code", "name", "summary")


class UserSerializer(serializers.ModelSerializer):
    role = RoleBriefSerializer(read_only=True)
    full_name = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()
    custom_permissions = serializers.SerializerMethodField()
    is_admin = serializers.SerializerMethodField()

    vehiculo_asignado_nombre = serializers.SerializerMethodField()
    permisos_ubicacion = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "first_name",
            "last_name",
            "full_name",
            "email",
            "phone",
            "is_active",
            "is_admin",
            "role",
            "vehiculo_asignado",
            "vehiculo_asignado_nombre",
            "permissions",
            "custom_permissions",
            "permisos_ubicacion",
            "last_login",
            "date_joined",
        )

    def get_is_admin(self, user):
        return user.is_admin_role()

    def get_custom_permissions(self, user):
        if not getattr(user, "pk", None):
            return {}
        return {cp.permission.code: cp.level for cp in user.user_permissions_custom.all()}

    def get_permisos_ubicacion(self, user):
        if not getattr(user, "pk", None):
            return []
        return [
            {
                "id": p.id,
                "ubicacion_id": p.ubicacion_id,
                "ubicacion_nombre": p.ubicacion.nombre if p.ubicacion_id else "",
                "ubicacion_tipo": p.ubicacion.tipo if p.ubicacion_id else "",
                "punto_venta_id": p.punto_venta_id,
                "punto_venta_nombre": p.punto_venta.name if p.punto_venta_id else "",
                "puede_ver": p.puede_ver,
                "puede_operar": p.puede_operar,
            }
            for p in user.permisos_ubicacion.all()
        ]

    def get_vehiculo_asignado_nombre(self, user):
        if not user.vehiculo_asignado_id:
            return ""
        v = user.vehiculo_asignado
        placa = getattr(v, "placa", "") or getattr(v, "codigo", "")
        return f"{v.nombre} ({placa})" if placa else v.nombre

    def get_full_name(self, user):
        full_name = user.get_full_name().strip()
        return full_name or user.username

    def get_permissions(self, user):
        if not user.role_id:
            if user.is_superuser:
                return [
                    {
                        "code": perm.code,
                        "module": perm.module,
                        "module_label": MODULE_LABELS.get(perm.module, perm.module),
                        "name": perm.name,
                        "description": perm.description,
                        "level": AccessLevel.FULL,
                        "level_label": AccessLevel.FULL.label,
                        "role_level": AccessLevel.FULL,
                        "overridden": False,
                        "sort_order": perm.sort_order,
                    }
                    for perm in Permission.objects.order_by("sort_order")
                ]
            return []
        custom_map = {cp.permission.code: cp.level for cp in user.user_permissions_custom.all()}
        is_full_access = user.is_admin_role() or (
            user.is_active and user.role.code == RoleCode.GERENCIA
        )
        grants = sorted(user.role.grants.all(), key=lambda grant: grant.permission.sort_order)
        result = []
        for grant in grants:
            code = grant.permission.code
            if is_full_access:
                effective_level = AccessLevel.FULL
                overridden = False
            elif code in custom_map:
                effective_level = custom_map[code]
                overridden = effective_level != grant.level
            else:
                effective_level = grant.level
                overridden = False
            payload = grant_payload(grant)
            payload["level"] = effective_level
            payload["level_label"] = AccessLevel(effective_level).label
            payload["role_level"] = grant.level
            payload["overridden"] = overridden
            result.append(payload)
        return result


class UserWriteSerializer(serializers.ModelSerializer):
    role_id = serializers.PrimaryKeyRelatedField(
        source="role",
        queryset=Role.objects.order_by("sort_order"),
        error_messages={
            "required": "Elige un rol.",
            "does_not_exist": "Ese rol no existe.",
            "incorrect_type": "El rol no es válido.",
        },
    )
    password = serializers.CharField(write_only=True, required=False, trim_whitespace=False)

    class Meta:
        model = User
        fields = (
            "username",
            "password",
            "first_name",
            "last_name",
            "email",
            "phone",
            "is_active",
            "role_id",
            "vehiculo_asignado",
        )
        extra_kwargs = {
            "first_name": {"required": True, "allow_blank": False},
            "last_name": {"required": True, "allow_blank": False},
            "email": {"required": False, "allow_blank": True},
            "phone": {"required": False, "allow_blank": True},
            "is_active": {"required": False},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            self.fields.pop("username")

    def validate_username(self, value):
        value = value.strip().lower()
        if not USERNAME_PATTERN.fullmatch(value):
            raise serializers.ValidationError(
                "Usa de 3 a 150 caracteres: letras minúsculas, números, punto, guion o guion bajo."
            )
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("Ese usuario ya existe.")
        return value

    def validate_first_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("El nombre es obligatorio.")
        return value

    def validate_last_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("El apellido es obligatorio.")
        return value

    def validate_email(self, value):
        return value.strip()

    def validate_phone(self, value):
        return value.strip()

    def validate(self, attrs):
        password = attrs.get("password")
        if self.instance is None and not password:
            raise serializers.ValidationError({"password": "La contraseña es obligatoria."})
        if password:
            tentative = self.instance or User(
                username=attrs.get("username", ""),
                first_name=attrs.get("first_name", ""),
                last_name=attrs.get("last_name", ""),
                email=attrs.get("email", ""),
            )
            try:
                validate_password(password, tentative)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"password": list(exc.messages)}) from exc

        if self.instance is not None:
            next_role = attrs.get("role", self.instance.role)
            next_active = attrs.get("is_active", self.instance.is_active)
            for protected_code, label in (
                (RoleCode.ADMIN, "Administrador"),
                (RoleCode.GERENCIA, "Gerencia"),
            ):
                was_active_role = (
                    self.instance.is_active
                    and self.instance.role_id
                    and self.instance.role.code == protected_code
                )
                stays_role = (
                    next_active
                    and next_role is not None
                    and next_role.code == protected_code
                )
                if was_active_role and not stays_role:
                    still_there = (
                        User.objects.filter(is_active=True, role__code=protected_code)
                        .exclude(pk=self.instance.pk)
                        .exists()
                    )
                    if not still_there:
                        raise serializers.ValidationError(
                            f"Debe quedar al menos un usuario activo con el rol de {label} (administración)."
                        )
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        validated_data.setdefault("is_active", True)
        role = validated_data.get("role")
        if role and role.code == RoleCode.ADMIN:
            validated_data["is_staff"] = True
            validated_data["is_superuser"] = True
        elif role and role.code == RoleCode.GERENCIA:
            validated_data["is_staff"] = True
            validated_data["is_superuser"] = False
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if instance.role_id:
            if instance.role.code == RoleCode.ADMIN:
                instance.is_staff = True
                instance.is_superuser = True
            elif instance.role.code == RoleCode.GERENCIA:
                instance.is_staff = True
                instance.is_superuser = False
            else:
                instance.is_staff = False
                instance.is_superuser = False
        if password:
            instance.set_password(password)
        instance.save()
        instance._access_map = None
        return instance


class AppVersionConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = AppVersionConfig
        fields = (
            "min_version_code",
            "latest_version_name",
            "download_url",
            "update_message",
            "force_update",
            "updated_at",
        )
        read_only_fields = ("updated_at",)

    def validate_min_version_code(self, value):
        if value < 1:
            raise serializers.ValidationError("El código de versión mínimo debe ser al menos 1.")
        return value

    def validate_latest_version_name(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("El nombre de versión es obligatorio.")
        return value
