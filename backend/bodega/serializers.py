from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from productos.models import Producto

from .models import (
    AlertaStockMinimo,
    Existencia,
    ManifiestoBodegaSeca,
    ManifiestoBodegaSecaLinea,
    Movimiento,
    StockBodega,
    TipoMovimiento,
    Ubicacion,
)


class ExistenciaSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    producto_codigo = serializers.CharField(source="producto.codigo", read_only=True)
    unidad = serializers.CharField(source="producto.unidad", read_only=True)
    unidad_label = serializers.CharField(source="producto.get_unidad_display", read_only=True)
    ubicacion_id = serializers.IntegerField(read_only=True)
    ubicacion_nombre = serializers.CharField(source="ubicacion.nombre", read_only=True, default="Bodega Normal")
    ubicacion_tipo = serializers.CharField(source="ubicacion.tipo", read_only=True, default="bodega_principal")
    stock_minimo = serializers.SerializerMethodField()
    bajo_stock_minimo = serializers.SerializerMethodField()
    stock_maximo = serializers.SerializerMethodField()
    sobre_stock_maximo = serializers.SerializerMethodField()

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
            "stock_minimo",
            "bajo_stock_minimo",
            "stock_maximo",
            "sobre_stock_maximo",
        ]

    def _stock_minimo_val(self, obj):
        stock_map = self.context.get("stock_minimo_map")
        if stock_map is not None:
            val = stock_map.get((obj.producto_id, obj.ubicacion_id))
            if val is not None and val > Decimal("0"):
                return val
        else:
            sb = StockBodega.objects.filter(producto_id=obj.producto_id, ubicacion_id=obj.ubicacion_id).first()
            if sb is not None and sb.stock_minimo > Decimal("0"):
                return sb.stock_minimo
        if obj.producto.stock_minimo and obj.producto.stock_minimo > Decimal("0"):
            return obj.producto.stock_minimo
        if obj.producto.minima and obj.producto.minima > Decimal("0"):
            return obj.producto.minima
        return Decimal("0.000")

    def _stock_maximo_val(self, obj):
        max_map = self.context.get("stock_maximo_map")
        if max_map is not None:
            val = max_map.get((obj.producto_id, obj.ubicacion_id))
            if val is not None:
                return val
        else:
            sb = StockBodega.objects.filter(producto_id=obj.producto_id, ubicacion_id=obj.ubicacion_id).first()
            if sb is not None and sb.stock_maximo is not None:
                return sb.stock_maximo
        return obj.producto.stock_maximo

    def get_stock_minimo(self, obj):
        return f"{self._stock_minimo_val(obj):.3f}"

    def get_bajo_stock_minimo(self, obj):
        minimo = self._stock_minimo_val(obj)
        if minimo <= Decimal("0"):
            return False
        total_map = self.context.get("total_ubicacion_map")
        if total_map is not None:
            total = total_map.get((obj.producto_id, obj.ubicacion_id), obj.cantidad)
        else:
            total = obj.cantidad
        return total < minimo

    def get_stock_maximo(self, obj):
        val = self._stock_maximo_val(obj)
        return f"{val:.3f}" if val is not None else None

    def get_sobre_stock_maximo(self, obj):
        maximo = self._stock_maximo_val(obj)
        if maximo is None or maximo <= Decimal("0"):
            return False
        total_map = self.context.get("total_ubicacion_map")
        if total_map is not None:
            total = total_map.get((obj.producto_id, obj.ubicacion_id), obj.cantidad)
        else:
            total = obj.cantidad
        return total > maximo


class MovimientoSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    unidad_label = serializers.CharField(source="producto.get_unidad_display", read_only=True)
    tipo_label = serializers.CharField(source="get_tipo_display", read_only=True)
    ubicacion_id = serializers.IntegerField(read_only=True)
    ubicacion_nombre = serializers.CharField(source="ubicacion.nombre", read_only=True, default="Bodega Normal")
    ubicacion_tipo = serializers.CharField(source="ubicacion.tipo", read_only=True, default="bodega_principal")
    creado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = Movimiento
        fields = [
            "id",
            "tipo",
            "tipo_label",
            "ubicacion_id",
            "ubicacion_nombre",
            "ubicacion_tipo",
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
    ubicacion_id = serializers.PrimaryKeyRelatedField(
        source="ubicacion",
        queryset=Ubicacion.objects.filter(activa=True),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Movimiento
        fields = ["tipo", "ubicacion_id", "producto_id", "lote", "fecha_vencimiento", "codigo_barra", "cantidad", "nota"]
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


class StockBodegaSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    producto_codigo = serializers.CharField(source="producto.codigo", read_only=True)
    ubicacion_nombre = serializers.CharField(source="ubicacion.nombre", read_only=True)
    ubicacion_tipo = serializers.CharField(source="ubicacion.tipo", read_only=True)

    class Meta:
        model = StockBodega
        fields = [
            "id",
            "producto",
            "producto_nombre",
            "producto_codigo",
            "ubicacion",
            "ubicacion_nombre",
            "ubicacion_tipo",
            "stock_minimo",
            "stock_maximo",
            "actualizado_en",
        ]


class ManifiestoBodegaSecaLineaSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    producto_codigo = serializers.CharField(source="producto.codigo", read_only=True)
    unidad_label = serializers.CharField(source="producto.get_unidad_display", read_only=True)

    class Meta:
        model = ManifiestoBodegaSecaLinea
        fields = [
            "id",
            "producto",
            "producto_nombre",
            "producto_codigo",
            "unidad_label",
            "cantidad",
            "costo_unitario",
            "lote",
            "fecha_vencimiento",
        ]


class ManifiestoBodegaSecaSerializer(serializers.ModelSerializer):
    ubicacion_nombre = serializers.CharField(source="ubicacion.nombre", read_only=True)
    creado_por_nombre = serializers.SerializerMethodField()
    lineas = ManifiestoBodegaSecaLineaSerializer(many=True, read_only=True)

    class Meta:
        model = ManifiestoBodegaSeca
        fields = [
            "id",
            "numero_manifiesto",
            "fecha",
            "proveedor_origen",
            "ubicacion",
            "ubicacion_nombre",
            "nota",
            "creado_por_nombre",
            "creado_en",
            "lineas",
        ]

    def get_creado_por_nombre(self, obj):
        user = obj.creado_por
        if user is None:
            return ""
        return user.get_full_name().strip() or user.username


class AlertaStockMinimoSerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    producto_codigo = serializers.CharField(source="producto.codigo", read_only=True)
    ubicacion_nombre = serializers.CharField(source="ubicacion.nombre", read_only=True)
    ubicacion_tipo = serializers.CharField(source="ubicacion.tipo", read_only=True)

    class Meta:
        model = AlertaStockMinimo
        fields = [
            "id",
            "producto",
            "producto_nombre",
            "producto_codigo",
            "ubicacion",
            "ubicacion_nombre",
            "ubicacion_tipo",
            "existencia_actual",
            "stock_minimo",
            "origen",
            "referencia",
            "mensaje",
            "resuelta",
            "creado_en",
        ]
