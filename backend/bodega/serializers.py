from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from productos.models import Producto

from .models import (
    AlertaStockMinimo,
    EstadoTemperatura,
    Existencia,
    ManifiestoBodegaSeca,
    ManifiestoBodegaSecaLinea,
    Movimiento,
    StockBodega,
    TipoMovimiento,
    TipoUbicacion,
    Ubicacion,
)
from .services import StockError, validar_regla_termica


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
    estado_temperatura_label = serializers.SerializerMethodField()
    diferencia_peso = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True, allow_null=True)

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
            "peso_etiqueta",
            "peso_real",
            "diferencia_peso",
            "estado_temperatura",
            "estado_temperatura_label",
            "nota",
            "creado_por_nombre",
            "creado_en",
        ]

    def get_creado_por_nombre(self, movimiento):
        user = movimiento.creado_por
        if user is None:
            return ""
        return user.get_full_name().strip() or user.username

    def get_estado_temperatura_label(self, movimiento):
        if not movimiento.estado_temperatura:
            return ""
        return movimiento.get_estado_temperatura_display()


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
        fields = [
            "tipo",
            "ubicacion_id",
            "producto_id",
            "lote",
            "fecha_vencimiento",
            "codigo_barra",
            "cantidad",
            "peso_etiqueta",
            "peso_real",
            "estado_temperatura",
            "nota",
        ]
        extra_kwargs = {
            "lote": {"required": False, "allow_blank": True},
            "fecha_vencimiento": {"required": False, "allow_null": True},
            "codigo_barra": {"required": False, "allow_blank": True},
            "peso_etiqueta": {"required": False, "allow_null": True},
            "peso_real": {"required": False, "allow_null": True},
            "estado_temperatura": {"required": False, "allow_null": True},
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
        tipo = attrs.get("tipo")
        lote = (attrs.get("lote") or "").strip()
        fecha = attrs.get("fecha_vencimiento")
        codigo_barra = (attrs.get("codigo_barra") or "").strip()
        nota = (attrs.get("nota") or "").strip()

        if tipo == TipoMovimiento.SALIDA_DANADO and len(nota) < 5:
            raise serializers.ValidationError(
                {"nota": "Indica un motivo obligatorio (mínimo 5 caracteres) para registrar merma o pérdida."}
            )

        es_salida_danado = tipo == TipoMovimiento.SALIDA_DANADO
        if producto.controla_lote:
            errors = {}
            if not lote:
                errors["lote"] = "Este producto lleva lote."
            if fecha is None:
                errors["fecha_vencimiento"] = "Indica el vencimiento."
            elif not es_salida_danado and fecha < timezone.localdate():
                errors["fecha_vencimiento"] = "El vencimiento ya pasó."
            if errors:
                raise serializers.ValidationError(errors)
        elif not es_salida_danado and fecha is not None and fecha < timezone.localdate():
            raise serializers.ValidationError({"fecha_vencimiento": "El vencimiento ya pasó."})

        if tipo == TipoMovimiento.INGRESO:
            try:
                validar_regla_termica(
                    producto,
                    attrs.get("ubicacion"),
                    estado_temperatura=attrs.get("estado_temperatura"),
                )
            except StockError as exc:
                raise serializers.ValidationError({"ubicacion_id": exc.message}) from exc

        attrs["lote"] = lote
        attrs["fecha_vencimiento"] = fecha
        attrs["codigo_barra"] = codigo_barra
        attrs["nota"] = nota
        return attrs


class IngresoRapidoItemSerializer(serializers.Serializer):
    codigo_barra = serializers.CharField(max_length=64, allow_blank=False)
    peso_etiqueta = serializers.DecimalField(max_digits=14, decimal_places=3, required=False, allow_null=True)
    peso_real = serializers.DecimalField(max_digits=14, decimal_places=3, required=False, allow_null=True)
    estado_temperatura = serializers.ChoiceField(
        choices=EstadoTemperatura.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )

    def validate_codigo_barra(self, value):
        limpio = (value or "").strip()
        if not limpio:
            raise serializers.ValidationError("El código de barra es obligatorio.")
        return limpio

    def validate_peso_etiqueta(self, value):
        if value is not None and value < Decimal("0"):
            raise serializers.ValidationError("El peso en etiqueta no puede ser negativo.")
        return value

    def validate_peso_real(self, value):
        if value is not None and value < Decimal("0"):
            raise serializers.ValidationError("El peso real no puede ser negativo.")
        return value

    def validate(self, attrs):
        peso_etiqueta = attrs.get("peso_etiqueta")
        peso_real = attrs.get("peso_real")
        cantidad = peso_real if peso_real is not None else peso_etiqueta
        if cantidad is None or cantidad <= Decimal("0"):
            raise serializers.ValidationError(
                "La cantidad efectiva (peso_real o peso_etiqueta) debe ser mayor a cero."
            )
        attrs["cantidad"] = cantidad
        return attrs


class IngresoRapidoLoteSerializer(serializers.Serializer):
    bodega_id = serializers.PrimaryKeyRelatedField(
        source="ubicacion",
        queryset=Ubicacion.objects.filter(activa=True),
        required=False,
        allow_null=True,
    )
    producto_id = serializers.PrimaryKeyRelatedField(
        source="producto",
        queryset=Producto.objects.filter(activo=True),
    )
    tipo_movimiento = serializers.ChoiceField(
        choices=TipoMovimiento.choices,
        required=False,
        default=TipoMovimiento.INGRESO,
    )
    estado_temperatura = serializers.ChoiceField(
        choices=EstadoTemperatura.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
    )
    lote = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    fecha_vencimiento = serializers.DateField(required=False, allow_null=True, default=None)
    nota = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    items = IngresoRapidoItemSerializer(many=True)

    def validate_tipo_movimiento(self, value):
        if value != TipoMovimiento.INGRESO:
            raise serializers.ValidationError("El ingreso rápido por lote solo permite tipo de movimiento 'ingreso'.")
        return value

    def validate_items(self, value):
        if not value:
            raise serializers.ValidationError("La lista de cajas (items) no puede estar vacía.")
        vistos = set()
        duplicados = []
        for item in value:
            codigo = item["codigo_barra"]
            if codigo in vistos and codigo not in duplicados:
                duplicados.append(codigo)
            vistos.add(codigo)
        if duplicados:
            raise serializers.ValidationError(
                f"Hay códigos de barra repetidos dentro del mismo lote: {', '.join(duplicados)}."
            )
        return value

    def validate(self, attrs):
        producto = attrs["producto"]
        lote = (attrs.get("lote") or "").strip()
        fecha = attrs.get("fecha_vencimiento")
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
        ubicacion = attrs.get("ubicacion")
        es_bodega_seca = bool(
            (ubicacion is not None and getattr(ubicacion, "tipo", None) == TipoUbicacion.BODEGA_SECA)
            or (
                getattr(producto, "bodega_asignada_id", None)
                and getattr(producto.bodega_asignada, "tipo", None) == TipoUbicacion.BODEGA_SECA
            )
        )
        raw_estado = (attrs.get("estado_temperatura") or "").strip()
        if not raw_estado:
            attrs["estado_temperatura"] = None if es_bodega_seca else EstadoTemperatura.CONGELADO
        else:
            attrs["estado_temperatura"] = raw_estado

        estado_default = attrs["estado_temperatura"]
        try:
            validar_regla_termica(producto, ubicacion, estado_temperatura=estado_default)
            for item in attrs.get("items") or []:
                item_estado = (item.get("estado_temperatura") or "").strip() or estado_default
                item["estado_temperatura"] = item_estado
                validar_regla_termica(
                    producto,
                    ubicacion,
                    estado_temperatura=item_estado,
                )
        except StockError as exc:
            raise serializers.ValidationError({"bodega_id": exc.message}) from exc

        attrs["lote"] = lote
        attrs["nota"] = (attrs.get("nota") or "").strip()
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
