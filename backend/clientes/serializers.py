from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from config.file_validation import IMAGE_EXTENSIONS, MAX_EQUIPO_PHOTO_BYTES, validate_uploaded_file

from .models import (
    Cliente,
    ClienteFavoritoVendedor,
    ClienteHistorial,
    DiaRuta,
    Equipo,
    EstadoEquipo,
    EstadoSolicitudCredito,
    ListaZonaVendedor,
    PuntoVenta,
    RutaCliente,
    SolicitudCredito,
    Zona,
    ZonaCliente,
)

User = get_user_model()
CREDIT_FIELDS = ("credito_habilitado", "limite_credito")


def pair_or_empty(latitud, longitud, label):
    if (latitud is None) ^ (longitud is None):
        raise serializers.ValidationError(f"{label}: indica latitud y longitud juntas.")
    for value, name in ((latitud, "latitud"), (longitud, "longitud")):
        if value is None:
            continue
        if name == "latitud" and not Decimal("-90") <= value <= Decimal("90"):
            raise serializers.ValidationError("La latitud debe estar entre -90 y 90.")
        if name == "longitud" and not Decimal("-180") <= value <= Decimal("180"):
            raise serializers.ValidationError("La longitud debe estar entre -180 y 180.")


class PuntoSerializer(serializers.ModelSerializer):
    class Meta:
        model = PuntoVenta
        fields = ("id", "code", "name", "activo")


class VendedorBriefSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "full_name")

    def get_full_name(self, user):
        return user.get_full_name().strip() or user.username


class EquipoSerializer(serializers.ModelSerializer):
    foto = serializers.SerializerMethodField()

    class Meta:
        model = Equipo
        fields = (
            "id",
            "modelo",
            "placa",
            "foto",
            "ubicacion",
            "latitud",
            "longitud",
            "estado",
            "ubicacion_bloqueada",
            "retirado_en",
        )

    def get_foto(self, equipo):
        if not equipo.foto:
            return ""
        return equipo.foto.url


class ClienteSerializer(serializers.ModelSerializer):
    punto = PuntoSerializer(read_only=True)
    vendedor = VendedorBriefSerializer(read_only=True)
    creado_por = VendedorBriefSerializer(read_only=True)
    actualizado_por = VendedorBriefSerializer(read_only=True)
    credito_autorizado_por = VendedorBriefSerializer(read_only=True)
    equipos = EquipoSerializer(many=True, read_only=True)
    es_nuevo = serializers.SerializerMethodField()
    dia_ruta_label = serializers.CharField(source="get_dia_ruta_display", read_only=True)
    zona_label = serializers.SerializerMethodField()
    ruta_label = serializers.SerializerMethodField()
    categoria_precio_label = serializers.SerializerMethodField()

    class Meta:
        model = Cliente
        fields = (
            "id",
            "codigo",
            "nombre",
            "rtn",
            "telefono",
            "zona",
            "zona_label",
            "ruta",
            "ruta_label",
            "direccion",
            "punto",
            "dia_ruta",
            "dia_ruta_label",
            "vendedor",
            "latitud",
            "longitud",
            "categoria_precio",
            "categoria_precio_label",
            "credito_habilitado",
            "limite_credito",
            "credito_autorizado_por",
            "credito_autorizado_en",
            "notas",
            "activo",
            "es_nuevo",
            "creado_por",
            "actualizado_por",
            "creado_en",
            "actualizado_en",
            "equipos",
        )

    def get_es_nuevo(self, cliente):
        return cliente.creado_en >= timezone.now() - timedelta(days=7)

    def get_zona_label(self, cliente):
        if not cliente.zona:
            return ""
        z = Zona.objects.filter(codigo=cliente.zona).first()
        if z:
            return z.nombre
        return dict(ZonaCliente.choices).get(cliente.zona, cliente.zona)

    def get_ruta_label(self, cliente):
        if not cliente.ruta:
            return ""
        from distribucion.models import Ruta

        r = Ruta.objects.filter(codigo=cliente.ruta).first()
        if r:
            return r.nombre
        return dict(RutaCliente.choices).get(cliente.ruta, cliente.ruta)

    def get_categoria_precio_label(self, cliente):
        return f"Cat {cliente.categoria_precio or 1}"


class ClienteHistorialSerializer(serializers.ModelSerializer):
    creado_por = VendedorBriefSerializer(read_only=True)
    tipo_label = serializers.CharField(source="get_tipo_display", read_only=True)

    class Meta:
        model = ClienteHistorial
        fields = (
            "id",
            "cliente_id",
            "tipo",
            "tipo_label",
            "motivo",
            "detalle",
            "categoria_anterior",
            "categoria_nueva",
            "descuentos_desactivados",
            "notificado_gerencia",
            "leido_gerencia",
            "creado_por",
            "creado_en",
        )


class ClienteWriteSerializer(serializers.ModelSerializer):
    punto_id = serializers.PrimaryKeyRelatedField(source="punto", queryset=PuntoVenta.objects.all())
    vendedor_id = serializers.PrimaryKeyRelatedField(
        source="vendedor",
        queryset=User.objects.filter(role__code="vendedor", is_active=True),
        allow_null=True,
        required=False,
    )
    limite_credito = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )

    class Meta:
        model = Cliente
        fields = (
            "nombre",
            "rtn",
            "telefono",
            "zona",
            "ruta",
            "direccion",
            "punto_id",
            "dia_ruta",
            "vendedor_id",
            "latitud",
            "longitud",
            "categoria_precio",
            "credito_habilitado",
            "limite_credito",
            "notas",
            "activo",
        )
        extra_kwargs = {
            "dia_ruta": {"required": False, "allow_blank": True},
            "rtn": {"required": False, "allow_blank": True},
            "telefono": {"required": False, "allow_blank": True},
            "zona": {"required": False, "allow_blank": True},
            "ruta": {"required": False, "allow_blank": True},
            "direccion": {"required": False, "allow_blank": True},
            "notas": {"required": False, "allow_blank": True},
            "credito_habilitado": {"required": False},
            "activo": {"required": False},
            "latitud": {"required": False, "allow_null": True},
            "longitud": {"required": False, "allow_null": True},
            "categoria_precio": {"required": False},
        }

    def validate_categoria_precio(self, value):
        if value is not None and not (1 <= int(value) <= 5):
            raise serializers.ValidationError("La categoría debe estar entre 1 y 5.")
        return value

    def validate_nombre(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("El nombre es obligatorio.")
        return value

    def validate_telefono(self, value):
        return (value or "").strip()

    def validate_zona(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            return cleaned
        valid_codes = set(ZonaCliente.values) | set(Zona.objects.values_list("codigo", flat=True))
        if cleaned not in valid_codes:
            raise serializers.ValidationError("Selecciona una zona válida.")
        return cleaned

    def validate_ruta(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            return cleaned
        from distribucion.models import Ruta

        valid_codes = set(RutaCliente.values) | set(Ruta.objects.values_list("codigo", flat=True))
        if cleaned not in valid_codes:
            raise serializers.ValidationError("Selecciona una ruta válida.")
        return cleaned

    def validate_dia_ruta(self, value):
        if value and value not in DiaRuta.values:
            raise serializers.ValidationError("Ese día de ruta no existe.")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        instance = self.instance

        telefono = attrs.get("telefono", instance.telefono if instance else "")
        zona = attrs.get("zona", instance.zona if instance else "")
        ruta = attrs.get("ruta", instance.ruta if instance else "")

        if instance is None:
            if not telefono:
                raise serializers.ValidationError({"telefono": "El número de teléfono es obligatorio."})
            if not zona:
                raise serializers.ValidationError({"zona": "La zona es obligatoria."})
            if not ruta:
                raise serializers.ValidationError({"ruta": "La ruta es obligatoria."})
        else:
            if "telefono" in attrs and not telefono:
                raise serializers.ValidationError({"telefono": "El número de teléfono es obligatorio."})

        latitud = attrs.get("latitud", instance.latitud if instance else None)
        longitud = attrs.get("longitud", instance.longitud if instance else None)
        pair_or_empty(latitud, longitud, "Ubicación del cliente")

        punto = attrs.get("punto", instance.punto if instance else None)
        current_enabled = instance.credito_habilitado if instance else False
        current_limit = instance.limite_credito if instance else None
        next_enabled = attrs.get("credito_habilitado", current_enabled)
        next_limit = attrs.get("limite_credito", current_limit)
        credit_changed = next_enabled != current_enabled or next_limit != current_limit
        if credit_changed and not user.has_access("clientes.credito", "operate"):
            raise PermissionDenied("Solo gerencia puede autorizar o quitar el crédito.")
        if next_enabled and punto is not None and punto.code == "ruta_foranea":
            raise serializers.ValidationError(
                "Ruta foránea solo permite ventas de contado; no se puede habilitar crédito."
            )
        if next_enabled and (next_limit is None or next_limit <= 0):
            raise serializers.ValidationError({"limite_credito": "Indica un límite de crédito mayor que cero."})
        if not next_enabled:
            attrs["limite_credito"] = None

        if user.access_map().get("clientes.gestionar") == "own":
            attrs["vendedor"] = user

        attrs["_credit_changed"] = credit_changed
        return attrs

    def create(self, validated_data):
        credit_changed = validated_data.pop("_credit_changed", False)
        user = self.context["request"].user
        cliente = Cliente(**validated_data)
        cliente.creado_por = user
        cliente.actualizado_por = user
        if credit_changed:
            cliente.credito_autorizado_por = user
            cliente.credito_autorizado_en = timezone.now()
        cliente.save()
        return cliente

    def update(self, instance, validated_data):
        credit_changed = validated_data.pop("_credit_changed", False)
        user = self.context["request"].user
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.actualizado_por = user
        if credit_changed:
            instance.credito_autorizado_por = user
            instance.credito_autorizado_en = timezone.now()
        instance.save()
        return instance


class EquipoWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Equipo
        fields = ("modelo", "placa", "foto", "ubicacion", "latitud", "longitud", "estado")
        extra_kwargs = {
            "placa": {"required": False, "allow_blank": True},
            "foto": {"required": False, "allow_null": True},
            "ubicacion": {"required": False, "allow_blank": True},
            "latitud": {"required": False, "allow_null": True},
            "longitud": {"required": False, "allow_null": True},
            "estado": {"required": False},
        }

    def validate_modelo(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("El modelo del equipo es obligatorio.")
        return value

    def validate_estado(self, value):
        if value not in EstadoEquipo.values:
            raise serializers.ValidationError("Ese estado no existe.")
        return value

    def validate_foto(self, value):
        if not value:
            return value
        validate_uploaded_file(
            value,
            allowed_extensions=IMAGE_EXTENSIONS,
            max_bytes=MAX_EQUIPO_PHOTO_BYTES,
            field_name=None,
        )
        return value

    def validate(self, attrs):
        instance = self.instance
        if instance is None:
            if not (attrs.get("placa") or "").strip():
                raise serializers.ValidationError({"placa": "Indica la placa del equipo."})
            if not attrs.get("foto"):
                raise serializers.ValidationError({"foto": "Adjunta la foto del equipo."})
            if attrs.get("latitud") is None or attrs.get("longitud") is None:
                raise serializers.ValidationError("Indica la latitud y la longitud del equipo.")
        latitud = attrs.get("latitud", instance.latitud if instance else None)
        longitud = attrs.get("longitud", instance.longitud if instance else None)
        pair_or_empty(latitud, longitud, "Ubicación del equipo")
        reinstalling = (
            instance
            and instance.estado == EstadoEquipo.RETIRADO
            and attrs.get("estado") == EstadoEquipo.INSTALADO
        )
        if instance and instance.ubicacion_bloqueada and not reinstalling:
            for field in ("ubicacion", "latitud", "longitud"):
                if field not in attrs:
                    continue
                if attrs[field] != getattr(instance, field):
                    raise serializers.ValidationError(
                        "La ubicación quedó cerrada cuando se retiró el equipo."
                    )
        return attrs


class SolicitudCreditoSerializer(serializers.ModelSerializer):
    cliente_id = serializers.IntegerField(read_only=True)
    cliente_nombre = serializers.CharField(source="cliente.nombre", read_only=True)
    cliente_codigo = serializers.CharField(source="cliente.codigo", read_only=True)
    cliente_punto = serializers.CharField(source="cliente.punto.name", read_only=True)
    solicitado_por = VendedorBriefSerializer(read_only=True)
    resuelto_por = VendedorBriefSerializer(read_only=True)
    estado_label = serializers.CharField(source="get_estado_display", read_only=True)

    class Meta:
        model = SolicitudCredito
        fields = (
            "id",
            "cliente_id",
            "cliente_nombre",
            "cliente_codigo",
            "cliente_punto",
            "solicitado_por",
            "monto_solicitado",
            "motivo",
            "estado",
            "estado_label",
            "resuelto_por",
            "resuelto_en",
            "comentario_gerencia",
            "creado_en",
        )


class SolicitudCreditoCreateSerializer(serializers.ModelSerializer):
    cliente_id = serializers.PrimaryKeyRelatedField(source="cliente", queryset=Cliente.objects.select_related("punto"))

    class Meta:
        model = SolicitudCredito
        fields = ("cliente_id", "monto_solicitado", "motivo")

    def validate_monto_solicitado(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("El monto solicitado debe ser mayor que cero.")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        cliente = attrs["cliente"]
        if not cliente.activo:
            raise serializers.ValidationError("El cliente no está activo.")
        if cliente.punto.code == "ruta_foranea":
            raise serializers.ValidationError(
                "Ruta foránea solo permite ventas de contado; no se puede solicitar crédito."
            )
        if user.access_map().get("clientes.ver") == "own" and cliente.vendedor_id != user.id:
            raise serializers.ValidationError("Solo puedes solicitar crédito para tus propios clientes.")
        if SolicitudCredito.objects.filter(cliente=cliente, estado=EstadoSolicitudCredito.PENDIENTE).exists():
            raise serializers.ValidationError("Este cliente ya tiene una solicitud de crédito pendiente.")
        return attrs


class ClienteFavoritoVendedorSerializer(serializers.ModelSerializer):
    cliente_id = serializers.IntegerField(source="cliente.id", read_only=True)
    cliente_codigo = serializers.CharField(source="cliente.codigo", read_only=True)
    cliente_nombre = serializers.CharField(source="cliente.nombre", read_only=True)
    cliente_telefono = serializers.CharField(source="cliente.telefono", read_only=True)
    cliente_zona = serializers.CharField(source="cliente.zona", read_only=True)

    class Meta:
        model = ClienteFavoritoVendedor
        fields = (
            "id",
            "vendedor",
            "cliente",
            "cliente_id",
            "cliente_codigo",
            "cliente_nombre",
            "cliente_telefono",
            "cliente_zona",
            "creado_en",
        )
        read_only_fields = ("id", "vendedor", "creado_en")


class ListaZonaVendedorSerializer(serializers.ModelSerializer):
    zona_codigo = serializers.CharField(source="zona.codigo", read_only=True, default="")
    zona_nombre = serializers.CharField(source="zona.nombre", read_only=True, default="")
    clientes_ids = serializers.SerializerMethodField()
    clientes_detalle = serializers.SerializerMethodField()

    class Meta:
        model = ListaZonaVendedor
        fields = (
            "id",
            "vendedor",
            "nombre",
            "zona",
            "zona_codigo",
            "zona_nombre",
            "clientes",
            "clientes_ids",
            "clientes_detalle",
            "creado_en",
            "actualizado_en",
        )
        read_only_fields = ("id", "vendedor", "creado_en", "actualizado_en")

    def get_clientes_ids(self, obj: ListaZonaVendedor) -> list[int]:
        return list(obj.clientes.values_list("id", flat=True))

    def get_clientes_detalle(self, obj: ListaZonaVendedor) -> list[dict]:
        return [
            {
                "id": c.id,
                "codigo": c.codigo,
                "nombre": c.nombre,
                "zona": c.zona,
                "telefono": c.telefono,
            }
            for c in obj.clientes.all()
        ]
