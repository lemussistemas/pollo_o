import re

from django.db import migrations


SAR_LOOSE_RE = re.compile(r"^(\d{3})-(\d{3})-(\d{2})\d+$")


def fix_cai_series(apps, schema_editor):
    RangoFiscal = apps.get_model("facturacion", "RangoFiscal")
    Factura = apps.get_model("facturacion", "Factura")

    for rango in RangoFiscal.objects.exclude(serie=""):
        match = SAR_LOOSE_RE.match((rango.serie or "").strip())
        if match:
            rango.serie = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
            rango.save(update_fields=["serie"])

    for fac in Factura.objects.exclude(serie=""):
        match = SAR_LOOSE_RE.match((fac.serie or "").strip())
        if match:
            fac.serie = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
            fac.save(update_fields=["serie"])


class Migration(migrations.Migration):
    dependencies = [
        ("facturacion", "0008_factura_linea_existencia_pos"),
    ]

    operations = [
        migrations.RunPython(fix_cai_series, migrations.RunPython.noop),
    ]
