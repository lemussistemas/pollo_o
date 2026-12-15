from rest_framework import serializers

from .models import CierreDiario, DocumentoVenta


class DocumentoVentaSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentoVenta
        fields = [
            "id",
            "registro",
            "fecha",
            "caja",
            "tipo",
            "serie",
            "numero",
            "cai",
            "fecha_limite",
            "rtn",
            "cliente",
            "condicion",
            "forma_pago",
            "moneda",
            "exenta",
            "exonerada",
            "gravada_15",
            "isv_15",
            "gravada_18",
            "isv_18",
            "descuento",
            "total",
            "estado",
        ]


class CierreDiarioSerializer(serializers.ModelSerializer):
    estado_label = serializers.CharField(source="get_estado_display", read_only=True)

    class Meta:
        model = CierreDiario
        fields = [
            "id",
            "fecha",
            "numero",
            "factura_desde",
            "factura_hasta",
            "concepto",
            "venta_libre",
            "venta_gravada",
            "impuesto",
            "total",
            "estado",
            "estado_label",
            "cierre_automatico",
            "requiere_revision",
            "motivo_revision",
            "ventas_totales_netas",
            "costo_de_lo_vendido",
            "ganancia_bruta",
            "margen_bruto_porcentaje",
            "total_descuentos_otorgados",
        ]
