from django.db import migrations


def forwards_seed(apps, schema_editor):
    from libros.motor_contable import CATALOGO_BASE_HONDURAS, REGLAS_BASE

    CuentaContable = apps.get_model("libros", "CuentaContable")
    ReglaContable = apps.get_model("libros", "ReglaContable")

    cuentas = {}
    for codigo, nombre, tipo, naturaleza, es_movimiento, padre_codigo, nivel in CATALOGO_BASE_HONDURAS:
        padre = cuentas.get(padre_codigo) if padre_codigo else None
        cuenta, _ = CuentaContable.objects.get_or_create(
            codigo=codigo,
            defaults={
                "nombre": nombre,
                "tipo": tipo,
                "naturaleza": naturaleza,
                "es_movimiento": es_movimiento,
                "padre": padre,
                "nivel": nivel,
                "activo": True,
            },
        )
        cuentas[codigo] = cuenta

    for clave, nombre, categoria, descripcion, cod_debe, cod_haber in REGLAS_BASE:
        c_debe = cuentas.get(cod_debe) or CuentaContable.objects.filter(codigo=cod_debe).first()
        c_haber = cuentas.get(cod_haber) or CuentaContable.objects.filter(codigo=cod_haber).first()
        ReglaContable.objects.get_or_create(
            clave=clave,
            defaults={
                "nombre": nombre,
                "categoria": categoria,
                "descripcion": descripcion,
                "cuenta_debe": c_debe,
                "cuenta_haber": c_haber,
                "activo": True,
            },
        )


def backwards_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("libros", "0006_cuentacontable_partidacontable_partidalinea_and_more"),
    ]

    operations = [
        migrations.RunPython(forwards_seed, backwards_noop),
    ]
