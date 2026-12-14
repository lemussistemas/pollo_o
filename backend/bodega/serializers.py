from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from productos.models import Producto

from .models import Existencia, Movimiento, TipoMovimiento


class ExistenciaSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    producto_codigo = serializers.CharField(source="producto.codigo", read_only=True)
    unidad = serializers.CharField(source="producto.unidad", read_only=True)
    unidad_label = serializers.CharField(source="producto.get_unidad_display", read_only=True)
    ubicacion_id = serializers.IntegerField(read_only=True)
    ubicacion_nombre = serializers.CharField(source="ubicacion.nombre", read_only=True, default="Bodega Principal")
    ubicacion_tipo = serializers.CharField(source="ubicacion.tipo", read_only=True, default="bodega_principal")

    class Meta:
        model = Existencia
        fields = [
            "id",
            "ubicacion_id",
            "ubicacion_nombre",
            "ubicacion_tipo",
            "producto",
            "producto_nombre",
            "producto_codigo",
            "unidad",
            "unidad_label",
            "lote",
            "fecha_vencimiento",
            "codigo_barra",
            "cantidad",
        ]


class MovimientoSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    unidad_label = serializers.CharField(source="producto.get_unidad_display", read_only=True)
    tipo_label = serializers.CharField(source="get_tipo_display", read_only=True)
    creado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = Movimiento
        fields = [
            "id",
            "tipo",
            "tipo_label",
            "producto",
            "producto_nombre",
            "unidad_label",
            "lote",
            "fecha_vencimiento",
            "codigo_barra",
            "cantidad",
            "nota",
            "creado_por_nombre",
            "creado_en",
        ]

    def get_creado_por_nombre(self, movimiento):
        user = movimiento.creado_por
        if user is None:
            return ""
        return user.get_full_name().strip() or user.username


class MovimientoWriteSerializer(serializers.ModelSerializer):
    producto_id = serializers.PrimaryKeyRelatedField(
        source="producto",
        queryset=Producto.objects.filter(activo=True),
    )

    class Meta:
        model = Movimiento
        fields = ["tipo", "producto_id", "lote", "fecha_vencimiento", "codigo_barra", "cantidad", "nota"]
        extra_kwargs = {
            "lote": {"required": False, "allow_blank": True},
            "fecha_vencimiento": {"required": False, "allow_null": True},
            "codigo_barra": {"required": False, "allow_blank": True},
            "nota": {"required": False, "allow_blank": True},
        }

    def validate_tipo(self, value):
        if value not in (TipoMovimiento.INGRESO, TipoMovimiento.SALIDA_DANADO):
            raise serializers.ValidationError("El movimiento es un ingreso o una salida por dañado.")
        return value

    def validate_cantidad(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("La cantidad tiene que ser mayor que cero.")
        return value

    def validate(self, attrs):
        producto = attrs["producto"]
        lote = (attrs.get("lote") or "").strip()
        fecha = attrs.get("fecha_vencimiento")
        codigo_barra = (attrs.get("codigo_barra") or "").strip()
        if producto.controla_lote:
            errors = {}
            if not lote:
                errors["lote"] = "Este producto lleva lote."
            if fecha is None:
                errors["fecha_vencimiento"] = "Indica el vencimiento."
            elif fecha < timezone.localdate():
                errors["fecha_vencimiento"] = "El vencimiento ya pasó."
            if errors:
                raise serializers.ValidationError(errors)
        elif fecha is not None and fecha < timezone.localdate():
            raise serializers.ValidationError({"fecha_vencimiento": "El vencimiento ya pasó."})
        attrs["lote"] = lote
        attrs["fecha_vencimiento"] = fecha
        attrs["codigo_barra"] = codigo_barra
        return attrs
