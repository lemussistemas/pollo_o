from decimal import Decimal, ROUND_HALF_UP

from rest_framework import serializers

from .models import ActivoFijo, BajaActivoFijo, CategoriaActivo, DepreciacionMensual


def _nombre_usuario(user):
    if not user:
        return ""
    full = f"{user.first_name} {user.last_name}".strip()
    return full or user.username


class CategoriaActivoSerializer(serializers.ModelSerializer):
    cuenta_activo_codigo = serializers.CharField(source="cuenta_activo.codigo", read_only=True)
    cuenta_activo_nombre = serializers.CharField(source="cuenta_activo.nombre", read_only=True)
    cuenta_dep_acum_codigo = serializers.CharField(
        source="cuenta_depreciacion_acumulada.codigo", read_only=True
    )
    cuenta_dep_acum_nombre = serializers.CharField(
        source="cuenta_depreciacion_acumulada.nombre", read_only=True
    )
    cuenta_gasto_dep_codigo = serializers.CharField(
        source="cuenta_gasto_depreciacion.codigo", read_only=True
    )
    cuenta_gasto_dep_nombre = serializers.CharField(
        source="cuenta_gasto_depreciacion.nombre", read_only=True
    )

    class Meta:
        model = CategoriaActivo
        fields = [
            "id",
            "nombre",
            "vida_util_meses",
            "valor_residual_porcentaje",
            "cuenta_activo",
            "cuenta_activo_codigo",
            "cuenta_activo_nombre",
            "cuenta_depreciacion_acumulada",
            "cuenta_dep_acum_codigo",
            "cuenta_dep_acum_nombre",
            "cuenta_gasto_depreciacion",
            "cuenta_gasto_dep_codigo",
            "cuenta_gasto_dep_nombre",
            "activo",
            "creado_en",
            "actualizado_en",
        ]
        read_only_fields = ["creado_en", "actualizado_en"]

    def validate_vida_util_meses(self, value):
        if value <= 0:
            raise serializers.ValidationError("La vida útil debe ser mayor a 0 meses.")
        return value

    def validate_valor_residual_porcentaje(self, value):
        if value < Decimal("0.00") or value >= Decimal("100.00"):
            raise serializers.ValidationError("El porcentaje residual debe estar entre 0 y 99.99%.")
        return value


class DepreciacionMensualSerializer(serializers.ModelSerializer):
    activo_codigo = serializers.CharField(source="activo.codigo", read_only=True)
    activo_nombre = serializers.CharField(source="activo.nombre", read_only=True)
    categoria_nombre = serializers.CharField(source="activo.categoria.nombre", read_only=True)
    partida_numero = serializers.CharField(
        source="partida_contable.numero", read_only=True, default=""
    )
    ejecutado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = DepreciacionMensual
        fields = [
            "id",
            "activo",
            "activo_codigo",
            "activo_nombre",
            "categoria_nombre",
            "anio",
            "mes",
            "monto_depreciado",
            "partida_contable",
            "partida_numero",
            "ejecutado_por",
            "ejecutado_por_nombre",
            "creado_en",
        ]

    def get_ejecutado_por_nombre(self, obj):
        return _nombre_usuario(obj.ejecutado_por)


class BajaActivoFijoSerializer(serializers.ModelSerializer):
    activo_codigo = serializers.CharField(source="activo.codigo", read_only=True)
    activo_nombre = serializers.CharField(source="activo.nombre", read_only=True)
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)
    partida_numero = serializers.CharField(
        source="partida_contable.numero", read_only=True, default=""
    )
    solicitado_por_nombre = serializers.SerializerMethodField()
    aprobado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = BajaActivoFijo
        fields = [
            "id",
            "activo",
            "activo_codigo",
            "activo_nombre",
            "fecha",
            "motivo",
            "valor_venta",
            "ganancia_perdida",
            "estado",
            "estado_display",
            "solicitado_por",
            "solicitado_por_nombre",
            "aprobado_por",
            "aprobado_por_nombre",
            "aprobado_en",
            "partida_contable",
            "partida_numero",
            "creado_en",
            "actualizado_en",
        ]
        read_only_fields = [
            "ganancia_perdida",
            "estado",
            "solicitado_por",
            "aprobado_por",
            "aprobado_en",
            "partida_contable",
            "creado_en",
            "actualizado_en",
        ]

    def get_solicitado_por_nombre(self, obj):
        return _nombre_usuario(obj.solicitado_por)

    def get_aprobado_por_nombre(self, obj):
        return _nombre_usuario(obj.aprobado_por)


class ActivoFijoSerializer(serializers.ModelSerializer):
    categoria_nombre = serializers.CharField(source="categoria.nombre", read_only=True)
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)
    compra_codigo = serializers.CharField(
        source="compra_origen.codigo", read_only=True, default=""
    )
    depreciacion_mensual_estimada = serializers.SerializerMethodField()
    creado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = ActivoFijo
        fields = [
            "id",
            "codigo",
            "nombre",
            "descripcion",
            "categoria",
            "categoria_nombre",
            "fecha_adquisicion",
            "costo_adquisicion",
            "valor_residual",
            "vida_util_meses",
            "depreciacion_acumulada",
            "valor_en_libros",
            "depreciacion_mensual_estimada",
            "ubicacion",
            "responsable",
            "compra_origen",
            "compra_codigo",
            "estado",
            "estado_display",
            "creado_por",
            "creado_por_nombre",
            "creado_en",
            "actualizado_en",
        ]
        read_only_fields = [
            "codigo",
            "depreciacion_acumulada",
            "valor_en_libros",
            "estado",
            "creado_por",
            "creado_en",
            "actualizado_en",
        ]

    def get_depreciacion_mensual_estimada(self, obj):
        if obj.vida_util_meses <= 0:
            return "0.00"
        base = max(Decimal("0.00"), Decimal(obj.costo_adquisicion) - Decimal(obj.valor_residual))
        cuota = (base / Decimal(obj.vida_util_meses)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return f"{cuota:.2f}"

    def get_creado_por_nombre(self, obj):
        return _nombre_usuario(obj.creado_por)

    def validate(self, attrs):
        categoria = attrs.get("categoria") or getattr(self.instance, "categoria", None)
        costo = attrs.get("costo_adquisicion", getattr(self.instance, "costo_adquisicion", None))
        residual = attrs.get("valor_residual", getattr(self.instance, "valor_residual", None))
        vida = attrs.get("vida_util_meses", getattr(self.instance, "vida_util_meses", None))

        if costo is not None and Decimal(costo) <= Decimal("0.00"):
            raise serializers.ValidationError(
                {"costo_adquisicion": "El costo de adquisición debe ser mayor a 0."}
            )
        if vida is None and categoria is not None:
            attrs["vida_util_meses"] = categoria.vida_util_meses
            vida = categoria.vida_util_meses
        if vida is not None and int(vida) <= 0:
            raise serializers.ValidationError(
                {"vida_util_meses": "La vida útil debe ser mayor a 0 meses."}
            )

        if residual is None and categoria is not None and costo is not None:
            pct = Decimal(categoria.valor_residual_porcentaje or 0)
            attrs["valor_residual"] = (Decimal(costo) * pct / Decimal("100.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            residual = attrs["valor_residual"]

        if residual is not None and Decimal(residual) < Decimal("0.00"):
            raise serializers.ValidationError(
                {"valor_residual": "El valor residual no puede ser negativo."}
            )
        if costo is not None and residual is not None and Decimal(residual) > Decimal(costo):
            raise serializers.ValidationError(
                {"valor_residual": "El valor residual no puede superar el costo de adquisición."}
            )
        return attrs
