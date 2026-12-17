from datetime import date

from django.db import migrations


def preload_fiscal_sar(apps, schema_editor):
    ConfiguracionFiscalEmisor = apps.get_model("facturacion", "ConfiguracionFiscalEmisor")
    RangoFiscal = apps.get_model("facturacion", "RangoFiscal")
    PuntoVenta = apps.get_model("clientes", "PuntoVenta")

    if not ConfiguracionFiscalEmisor.objects.exists():
        ConfiguracionFiscalEmisor.objects.create(
            nombre_emisor="DEPOSITO OLANCHITO",
            nombre_comercial="POLLO REY",
            propietario="PROP. ELICEO CASTRO Y FAMILIA",
            direccion="BO. EL CENTRO, CALLE PRINCIPAL, LOCAL DE ESQUINA, 1 CUADRA AL NORTE DE LA COTOL, OLANCHITO, YORO",
            telefono="2446-2493",
            rtn="07051954000776",
            correo="tamar_1963@yahoo.es",
        )

    punto = (
        PuntoVenta.objects.filter(code="sala_de_ventas").first()
        or PuntoVenta.objects.filter(activo=True).order_by("sort_order", "id").first()
    )
    if punto is not None:
        RangoFiscal.objects.filter(punto=punto, activo=True).update(activo=False)
        RangoFiscal.objects.create(
            punto=punto,
            tipo="FACTURA",
            serie="000-001-01",
            cai="47A6DD-53A082-4563E0-63BE03-090935-5B",
            fecha_limite=date(2027, 1, 5),
            desde=337851,
            hasta=387850,
            siguiente=337851,
            activo=True,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("facturacion", "0018_configuracion_fiscal_sar"),
        ("clientes", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(preload_fiscal_sar, migrations.RunPython.noop),
    ]
