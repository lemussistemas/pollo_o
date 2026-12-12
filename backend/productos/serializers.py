from decimal import Decimal

from rest_framework import serializers

from clientes.models import Cliente

from .models import Categoria, PrecioCliente, Producto, UnidadMedida


def precios_visibles(user, producto):
    precios = producto.precios.all()
    level = user.access_map().get("productos.ver", "none")
    if level == "own" and not user.has_access("productos.precios", "operate"):
        return [precio for precio in precios if precio.cliente.vendedor_id == user.id]
    return list(precios)


class CategoriaSerializer(serializers.ModelSerializer):
    productos_confirmados = serializers.IntegerField(source="confirmados_count", read_only=True, default=0)
    productos_sugeridos = serializers.IntegerField(source="sugeridos_count", read_only=True, default=0)

    class Meta:
        model = Categoria
        fields = [
            "id",
            "nombre",
            "activa",
            "pendiente_revision",
            "notas",
            "productos_confirmados",
            "productos_sugeridos",
            "creado_en",
            "actualizado_en",
        ]


class CategoriaWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categoria
        fields = ["nombre", "activa", "pendiente_revision", "notas"]

    def validate_nombre(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("El nombre de la categoría es obligatorio.")
        qs = Categoria.objects.filter(nombre__iexact=cleaned)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Ya existe una categoría con ese nombre.")
        return cleaned


class PrecioClienteSerializer(serializers.ModelSerializer):
    cliente_nombre = serializers.CharField(source="cliente.nombre", read_only=True)
    cliente_codigo = serializers.CharField(source="cliente.codigo", read_only=True)

    class Meta:
        model = PrecioCliente
        fields = ["id", "cliente", "cliente_nombre", "cliente_codigo", "precio", "actualizado_en"]


class ProductoSerializer(serializers.ModelSerializer):
    unidad_label = serializers.CharField(source="get_unidad_display", read_only=True)
    unidad_codigo = serializers.CharField(read_only=True)
    tipo_impuesto_label = serializers.CharField(source="get_tipo_impuesto_display", read_only=True)
    tasa_impuesto = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True)
    categoria_id = serializers.IntegerField(read_only=True)
    categoria_nombre = serializers.CharField(source="categoria.nombre", read_only=True, default="")
    categoria_sugerida_id = serializers.IntegerField(read_only=True)
    categoria_sugerida_nombre = serializers.CharField(source="categoria_sugerida.nombre", read_only=True, default="")
    precios = serializers.SerializerMethodField()

    class Meta:
        model = Producto
        fields = [
            "id",
            "codigo",
            "codigo_barra",
            "nombre",
            "categoria_id",
            "categoria_nombre",
            "categoria_sugerida_id",
            "categoria_sugerida_nombre",
            "categoria_confirmada",
            "unidad",
            "unidad_codigo",
            "unidad_label",
            "tipo_impuesto",
            "tipo_impuesto_label",
            "tasa_impuesto",
            "costo_ultimo",
            "costo_promedio",
            "precio_base",
            "minima",
            "controla_lote",
            "usa_decimales",
            "es_servicio",
            "es_especial",
            "departamento",
            "marca",
            "requiere_revision",
            "motivo_revision",
            "activo",
            "notas",
            "precios",
        ]

    def get_precios(self, producto):
        visibles = precios_visibles(self.context["request"].user, producto)
        return PrecioClienteSerializer(visibles, many=True).data


class ProductoWriteSerializer(serializers.ModelSerializer):
    categoria_id = serializers.PrimaryKeyRelatedField(
        source="categoria",
        queryset=Categoria.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Producto
        fields = [
            "codigo",
            "codigo_barra",
            "nombre",
            "categoria_id",
            "categoria_confirmada",
            "unidad",
            "tipo_impuesto",
            "precio_base",
            "minima",
            "controla_lote",
            "usa_decimales",
            "es_servicio",
            "es_especial",
            "departamento",
            "marca",
            "requiere_revision",
            "motivo_revision",
            "activo",
            "notas",
        ]

    def validate_codigo(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            return ""
        qs = Producto.objects.filter(codigo=cleaned)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Ya existe un producto con ese código exacto.")
        return cleaned

    def validate_unidad(self, value):
        if value not in UnidadMedida.values:
            raise serializers.ValidationError("La unidad es unidad o libra.")
        return value

    def validate_precio_base(self, value):
        if value < 0:
            raise serializers.ValidationError("El precio de venta no puede ser negativo.")
        return value

    def validate_minima(self, value):
        if value < 0:
            raise serializers.ValidationError("La cantidad mínima no puede ser negativa.")
        return value

    def update(self, instance, validated_data):
        if "categoria" in validated_data:
            cat = validated_data["categoria"]
            if cat is not None and "categoria_confirmada" not in validated_data:
                validated_data["categoria_confirmada"] = True
            elif cat is None:
                validated_data["categoria_confirmada"] = False
        return super().update(instance, validated_data)

    def create(self, validated_data):
        if validated_data.get("categoria") is not None and "categoria_confirmada" not in validated_data:
            validated_data["categoria_confirmada"] = True
        return super().create(validated_data)


class PrecioWriteSerializer(serializers.ModelSerializer):
    cliente_id = serializers.PrimaryKeyRelatedField(source="cliente", queryset=Cliente.objects.all())

    class Meta:
        model = PrecioCliente
        fields = ["cliente_id", "precio"]

    def validate_precio(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("El precio del cliente tiene que ser mayor que cero.")
        return value
