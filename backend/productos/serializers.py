from decimal import Decimal, ROUND_HALF_UP

from rest_framework import serializers

from clientes.models import Cliente

from .models import Categoria, NivelPrecio, PrecioCliente, PrecioEspecialCliente, Producto, UnidadMedida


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


class PrecioEspecialClienteSerializer(serializers.ModelSerializer):
    cliente_id = serializers.IntegerField(read_only=True)
    cliente_nombre = serializers.CharField(source="cliente.nombre", read_only=True)
    cliente_codigo = serializers.CharField(source="cliente.codigo", read_only=True)
    producto_id = serializers.IntegerField(read_only=True)
    producto_codigo = serializers.CharField(source="producto.codigo", read_only=True)
    producto_nombre = serializers.CharField(source="producto.nombre", read_only=True)
    precio_base = serializers.DecimalField(source="producto.precio_base", max_digits=12, decimal_places=2, read_only=True)
    precio_minimo = serializers.DecimalField(source="producto.precio_piso", max_digits=12, decimal_places=2, read_only=True)
    precio_minimo_ganancia = serializers.DecimalField(
        source="producto.precio_minimo_ganancia_efectivo",
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )
    actualizado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = PrecioEspecialCliente
        fields = [
            "id",
            "cliente_id",
            "cliente_nombre",
            "cliente_codigo",
            "producto_id",
            "producto_codigo",
            "producto_nombre",
            "precio_base",
            "precio_minimo",
            "precio_minimo_ganancia",
            "precio_especial",
            "activo",
            "autorizado_bajo_minimo",
            "motivo_autorizacion",
            "actualizado_por",
            "actualizado_por_nombre",
            "creado_en",
            "actualizado_en",
        ]

    def get_actualizado_por_nombre(self, obj):
        if not obj.actualizado_por_id:
            return ""
        return obj.actualizado_por.get_full_name().strip() or obj.actualizado_por.username


class ProductoSerializer(serializers.ModelSerializer):
    unidad_label = serializers.CharField(source="get_unidad_display", read_only=True)
    unidad_codigo = serializers.CharField(read_only=True)
    tipo_impuesto_label = serializers.CharField(source="get_tipo_impuesto_display", read_only=True)
    tasa_impuesto = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True)
    categoria_id = serializers.IntegerField(read_only=True)
    categoria_nombre = serializers.CharField(source="categoria.nombre", read_only=True, default="")
    categoria_sugerida_id = serializers.IntegerField(read_only=True)
    categoria_sugerida_nombre = serializers.CharField(source="categoria_sugerida.nombre", read_only=True, default="")
    costo_referencia = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    piso_rentabilidad = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    precio_minimo_ganancia_efectivo = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    bodega_asignada_id = serializers.IntegerField(read_only=True)
    bodega_asignada_nombre = serializers.CharField(source="bodega_asignada.nombre", read_only=True, default="")
    bodega_asignada_tipo = serializers.CharField(source="bodega_asignada.tipo", read_only=True, default="")
    ganancia_base = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)
    margen_base_porcentaje = serializers.DecimalField(max_digits=7, decimal_places=2, read_only=True, allow_null=True)
    precio_piso = serializers.SerializerMethodField()
    descuento_maximo_porcentaje = serializers.SerializerMethodField()
    precios_niveles = serializers.SerializerMethodField()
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
            "costo_referencia",
            "precio_base",
            "margen_minimo_porcentaje",
            "piso_rentabilidad",
            "ganancia_base",
            "margen_base_porcentaje",
            "precio_minimo",
            "precio_minimo_ganancia",
            "precio_minimo_ganancia_efectivo",
            "bodega_asignada_id",
            "bodega_asignada_nombre",
            "bodega_asignada_tipo",
            "precio_piso",
            "descuento_maximo_porcentaje",
            "precios_niveles",
            "minima",
            "stock_minimo",
            "stock_maximo",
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

    def _niveles(self):
        niveles = self.context.get("niveles_precio")
        if niveles is None:
            niveles = list(NivelPrecio.objects.all().order_by("nivel"))
            self.context["niveles_precio"] = niveles
        return niveles

    def get_precio_piso(self, producto):
        return f"{producto.calcular_precio_piso(self._niveles()):.2f}"

    def get_descuento_maximo_porcentaje(self, producto):
        base = producto.precio_base or Decimal("0.00")
        piso = producto.calcular_precio_piso(self._niveles())
        if base <= 0 or piso >= base:
            return "0.00"
        pct = (((base - piso) / base) * Decimal("100.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return f"{pct:.2f}"

    def get_precios_niveles(self, producto):
        return producto.calcular_niveles_protegidos(self._niveles())

    def get_precios(self, producto):
        visibles = precios_visibles(self.context["request"].user, producto)
        return PrecioClienteSerializer(visibles, many=True).data


class ProductoWriteSerializer(serializers.ModelSerializer):
    from bodega.models import Ubicacion as _Ubicacion

    categoria_id = serializers.PrimaryKeyRelatedField(
        source="categoria",
        queryset=Categoria.objects.all(),
        required=False,
        allow_null=True,
    )
    bodega_asignada_id = serializers.PrimaryKeyRelatedField(
        source="bodega_asignada",
        queryset=_Ubicacion.objects.filter(activa=True),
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
            "bodega_asignada_id",
            "unidad",
            "tipo_impuesto",
            "costo_ultimo",
            "costo_promedio",
            "precio_base",
            "margen_minimo_porcentaje",
            "precio_minimo",
            "precio_minimo_ganancia",
            "minima",
            "stock_minimo",
            "stock_maximo",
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

    def validate_costo_ultimo(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("El costo de compra no puede ser negativo.")
        return value

    def validate_costo_promedio(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("El costo promedio no puede ser negativo.")
        return value

    def validate_margen_minimo_porcentaje(self, value):
        if value is not None and (value < 0 or value > 500):
            raise serializers.ValidationError("El margen mínimo debe estar entre 0% y 500%.")
        return value

    def validate_precio_base(self, value):
        if value < 0:
            raise serializers.ValidationError("El precio de venta no puede ser negativo.")
        return value

    def validate_precio_minimo(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("El precio mínimo no puede ser negativo.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        precio_base = attrs.get("precio_base", self.instance.precio_base if self.instance else Decimal("0"))
        precio_minimo = attrs.get("precio_minimo", self.instance.precio_minimo if self.instance else None)
        costo_ultimo = attrs.get("costo_ultimo", self.instance.costo_ultimo if self.instance else Decimal("0"))
        costo_promedio = attrs.get("costo_promedio", self.instance.costo_promedio if self.instance else Decimal("0"))
        margen_min = attrs.get(
            "margen_minimo_porcentaje",
            self.instance.margen_minimo_porcentaje if self.instance else Decimal("5.00"),
        )
        # Si Gerencia actualiza costo_ultimo manualmente sin enviar costo_promedio, sincronizar costo_promedio
        if "costo_ultimo" in attrs and "costo_promedio" not in attrs:
            attrs["costo_promedio"] = costo_ultimo
            costo_promedio = costo_ultimo

        costo_ref = costo_promedio if (costo_promedio and costo_promedio > 0) else (costo_ultimo or Decimal("0"))
        if precio_minimo is not None and precio_minimo > 0 and precio_base is not None and precio_base > 0:
            if precio_minimo > precio_base:
                raise serializers.ValidationError(
                    {"precio_minimo": f"El precio mínimo (L {precio_minimo:.2f}) no puede ser mayor al precio de venta (L {precio_base:.2f})."}
                )
        if precio_minimo is not None and precio_minimo > 0 and costo_ref > 0:
            piso_costo = (costo_ref * (Decimal("100.00") + (margen_min or Decimal("0"))) / Decimal("100.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if precio_base > costo_ref and piso_costo > precio_base:
                piso_costo = precio_base
            if precio_minimo < piso_costo:
                raise serializers.ValidationError(
                    {
                        "precio_minimo": (
                            f"El precio mínimo (L {precio_minimo:.2f}) generaría menos del margen mínimo protegido "
                            f"({margen_min:.2f}% sobre costo L {costo_ref:.2f} → piso seguro L {piso_costo:.2f})."
                        )
                    }
                )
        # Sincronizar stock_minimo y minima
        if "stock_minimo" in attrs and "minima" not in attrs:
            attrs["minima"] = attrs["stock_minimo"]
        elif "minima" in attrs and "stock_minimo" not in attrs:
            attrs["stock_minimo"] = attrs["minima"]

        stock_min = attrs.get(
            "stock_minimo",
            self.instance.stock_minimo if self.instance else Decimal("0.00"),
        )
        if stock_min is None:
            stock_min = Decimal("0.00")
        stock_max = attrs.get(
            "stock_maximo",
            self.instance.stock_maximo if self.instance else None,
        )
        if stock_max is not None and stock_max < stock_min:
            raise serializers.ValidationError(
                {"stock_maximo": "El stock máximo debe ser mayor o igual al stock mínimo."}
            )
        return attrs

    def validate_minima(self, value):
        if value < 0:
            raise serializers.ValidationError("La cantidad mínima no puede ser negativa.")
        return value

    def validate_stock_minimo(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("El stock mínimo no puede ser negativo.")
        return value

    def validate_stock_maximo(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("El stock máximo no puede ser negativo.")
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
