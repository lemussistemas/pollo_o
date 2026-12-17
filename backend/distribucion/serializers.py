from django.contrib.auth import get_user_model
from django.utils.text import slugify
from rest_framework import serializers

from .models import Carga, CargaLinea, TipoVehiculo, Vehiculo

User = get_user_model()


def tipo_vehiculo_label(tipo: str) -> str:
    cleaned = (tipo or "").strip()
    if not cleaned:
        return "Otro"
    return dict(TipoVehiculo.choices).get(cleaned, cleaned.replace("_", " ").strip().title())


def vehiculo_tiene_historial(vehiculo: Vehiculo) -> bool:
    for rel in vehiculo._meta.related_objects:
        if rel.related_model is User:
            continue
        accessor = rel.get_accessor_name()
        if not accessor:
            continue
        if rel.one_to_one:
            try:
                if getattr(vehiculo, accessor) is not None:
                    return True
            except rel.related_model.DoesNotExist:
                continue
        else:
            if getattr(vehiculo, accessor).exists():
                return True
    return False


class VehiculoSerializer(serializers.ModelSerializer):
    tipo_label = serializers.SerializerMethodField()
    ruta_predeterminada_label = serializers.SerializerMethodField()
    vendedor_nombre = serializers.SerializerMethodField()
    tiene_historial = serializers.SerializerMethodField()

    class Meta:
        model = Vehiculo
        fields = [
            "id",
            "codigo",
            "nombre",
            "tipo",
            "tipo_label",
            "placa",
            "ruta_predeterminada",
            "ruta_predeterminada_label",
            "vendedor",
            "vendedor_nombre",
            "activo",
            "kilometraje_actual",
            "en_mantenimiento",
            "motivo_mantenimiento",
            "mantenimiento_desde",
            "tiene_historial",
        ]

    def get_tipo_label(self, vehiculo):
        return tipo_vehiculo_label(vehiculo.tipo)

    def get_ruta_predeterminada_label(self, vehiculo):
        code = (vehiculo.ruta_predeterminada or "").strip()
        if not code:
            return "Sin ruta"
        label_map = self.context.get("ruta_label_map") or {}
        return label_map.get(code, code.replace("_", " ").strip().title())

    def get_tiene_historial(self, vehiculo):
        return vehiculo_tiene_historial(vehiculo)

    def get_vendedor_nombre(self, vehiculo):
        seller = vehiculo.vendedor
        if seller is None:
            return ""
        return seller.get_full_name().strip() or seller.username


class VehiculoCreateSerializer(serializers.Serializer):
    nombre = serializers.CharField(max_length=80)
    tipo = serializers.CharField(max_length=32, required=False, default=TipoVehiculo.CAMION)
    tipo_personalizado = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    placa = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    codigo = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    ruta_predeterminada = serializers.CharField(max_length=32, required=False, allow_blank=True, default="olanchito")
    vendedor_id = serializers.PrimaryKeyRelatedField(
        source="vendedor",
        queryset=User.objects.filter(role__code="vendedor", is_active=True),
        allow_null=True,
        required=False,
    )

    def validate_nombre(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("El nombre del vehículo es obligatorio.")
        return cleaned

    def validate(self, attrs):
        raw_tipo = (attrs.get("tipo") or TipoVehiculo.CAMION).strip()
        custom = (attrs.pop("tipo_personalizado", "") or "").strip()
        if raw_tipo.lower() == "otro" and custom:
            attrs["tipo"] = custom[:32]
        else:
            attrs["tipo"] = raw_tipo[:32] or TipoVehiculo.CAMION

        attrs["placa"] = (attrs.get("placa") or "").strip()[:32]
        attrs["ruta_predeterminada"] = (attrs.get("ruta_predeterminada") or "olanchito").strip()[:32] or "olanchito"

        codigo = (attrs.get("codigo") or "").strip()
        if codigo:
            if Vehiculo.objects.filter(codigo__iexact=codigo).exists():
                raise serializers.ValidationError({"codigo": f"Ya existe un vehículo con el código '{codigo}'."})
            attrs["codigo"] = codigo[:32]
        else:
            base = slugify(attrs["nombre"])[:24] or "vehiculo"
            candidate = base
            idx = 2
            while Vehiculo.objects.filter(codigo__iexact=candidate).exists():
                suffix = f"-{idx}"
                candidate = f"{base[: 32 - len(suffix)]}{suffix}"
                idx += 1
            attrs["codigo"] = candidate
        return attrs

    def create(self, validated_data):
        return Vehiculo.objects.create(**validated_data)


class VehiculoAssignSerializer(serializers.ModelSerializer):
    vendedor_id = serializers.PrimaryKeyRelatedField(
        source="vendedor",
        queryset=User.objects.filter(role__code="vendedor", is_active=True),
        allow_null=True,
        required=False,
    )

    class Meta:
        model = Vehiculo
        fields = ["vendedor_id", "ruta_predeterminada"]


class CargaLineaSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    unidad = serializers.CharField(source="producto.unidad", read_only=True)
    unidad_label = serializers.CharField(source="producto.get_unidad_display", read_only=True)

    class Meta:
        model = CargaLinea
        fields = [
            "id",
            "producto",
            "producto_nombre",
            "unidad",
            "unidad_label",
            "lote",
            "fecha_vencimiento",
            "cantidad",
        ]


class CargaSerializer(serializers.ModelSerializer):
    vehiculo_nombre = serializers.CharField(source="vehiculo.nombre", read_only=True)
    lineas = CargaLineaSerializer(many=True, read_only=True)
    tiene_retorno = serializers.SerializerMethodField()

    class Meta:
        model = Carga
        fields = ["id", "vehiculo", "vehiculo_nombre", "fecha", "estado", "tiene_retorno", "nota", "lineas", "creado_en"]

    def get_tiene_retorno(self, obj):
        return hasattr(obj, "retorno") and obj.retorno is not None


class CargaWriteSerializer(serializers.Serializer):
    vehiculo_id = serializers.PrimaryKeyRelatedField(source="vehiculo", queryset=Vehiculo.objects.filter(activo=True))
    fecha = serializers.DateField()
    nota = serializers.CharField(required=False, allow_blank=True, max_length=200)


class LineaWriteSerializer(serializers.Serializer):
    existencia_id = serializers.IntegerField()
    cantidad = serializers.DecimalField(max_digits=14, decimal_places=3)
