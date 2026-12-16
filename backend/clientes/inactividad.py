from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from accounts.audit import registrar_auditoria
from facturacion.models import EstadoFactura, Factura
from productos.models import PrecioCliente, PrecioEspecialCliente

from .models import (
    Cliente,
    ClienteHistorial,
    InactividadEjecucionDiaria,
    TipoHistorialCliente,
)


def evaluar_inactividad_clientes(*, dias=30, fecha_referencia=None, dry_run=False, usuario=None):
    """
    Evalúa clientes activos que llevan más de `dias` días sin compras vigentes.
    Si el cliente tiene precios especiales activos, precios por cliente o categoría > 1:
      - Desactiva sus PrecioEspecialCliente activos y elimina PrecioCliente.
      - Regresa su categoria_precio a 1 (Cat 1).
      - Registra entrada en ClienteHistorial ("Inactividad > 1 mes") con notificado_gerencia=True.
    """
    ref_date = fecha_referencia or timezone.localdate()
    cutoff_date = ref_date - timedelta(days=dias)

    ultima_compra_map = dict(
        Factura.objects.filter(estado=EstadoFactura.VIGENTE)
        .values("cliente_id")
        .annotate(ultima=Max("fecha"))
        .values_list("cliente_id", "ultima")
    )

    especiales_activos_ids = set(
        PrecioEspecialCliente.objects.filter(activo=True).values_list("cliente_id", flat=True)
    )
    precios_cliente_ids = set(PrecioCliente.objects.values_list("cliente_id", flat=True))

    candidatos = list(Cliente.objects.filter(activo=True).order_by("id"))
    afectados = []

    for cliente in candidatos:
        ultima = ultima_compra_map.get(cliente.id)
        if ultima is not None:
            inactivo = ultima < cutoff_date
        else:
            fecha_creacion = timezone.localdate(cliente.creado_en) if timezone.is_aware(cliente.creado_en) else cliente.creado_en.date()
            inactivo = fecha_creacion < cutoff_date

        if not inactivo:
            continue

        tiene_especiales = cliente.id in especiales_activos_ids
        tiene_precios_cli = cliente.id in precios_cliente_ids
        tiene_categoria_superior = (cliente.categoria_precio or 1) > 1

        if not (tiene_especiales or tiene_precios_cli or tiene_categoria_superior):
            continue

        if dry_run:
            afectados.append(
                {
                    "cliente_id": cliente.id,
                    "codigo": cliente.codigo,
                    "nombre": cliente.nombre,
                    "ultima_compra": ultima.isoformat() if ultima else None,
                    "categoria_anterior": cliente.categoria_precio,
                    "categoria_nueva": 1,
                }
            )
            continue

        with transaction.atomic():
            especiales_desactivados = PrecioEspecialCliente.objects.filter(
                cliente=cliente, activo=True
            ).update(activo=False)
            precios_cli_eliminados, _ = PrecioCliente.objects.filter(cliente=cliente).delete()
            total_desactivados = int(especiales_desactivados) + int(precios_cli_eliminados)

            cat_anterior = cliente.categoria_precio or 1
            if cat_anterior != 1:
                cliente.categoria_precio = 1
                cliente.save(update_fields=["categoria_precio", "actualizado_en"])

            ultima_txt = ultima.isoformat() if ultima else "sin compras registradas"
            detalle = (
                f"Cliente sin compras por más de {dias} días (última compra: {ultima_txt}). "
                f"Se desactivaron/eliminaron {total_desactivados} precio(s) especial(es)/descuento(s) "
                f"y regresó de Cat {cat_anterior} a Cat 1."
            )
            historial = ClienteHistorial.objects.create(
                cliente=cliente,
                tipo=TipoHistorialCliente.INACTIVIDAD,
                motivo="Inactividad > 1 mes",
                detalle=detalle,
                categoria_anterior=cat_anterior,
                categoria_nueva=1,
                descuentos_desactivados=total_desactivados,
                notificado_gerencia=True,
                creado_por=usuario,
            )
            registrar_auditoria(
                usuario=usuario,
                accion="cliente_inactividad_1_mes",
                modulo="clientes",
                detalle=f"{cliente.codigo} {cliente.nombre}: {detalle}",
                referencia=cliente.codigo,
            )
            afectados.append(
                {
                    "cliente_id": cliente.id,
                    "codigo": cliente.codigo,
                    "nombre": cliente.nombre,
                    "ultima_compra": ultima.isoformat() if ultima else None,
                    "categoria_anterior": cat_anterior,
                    "categoria_nueva": 1,
                    "descuentos_desactivados": total_desactivados,
                    "historial_id": historial.id,
                }
            )

    return {
        "fecha_referencia": ref_date.isoformat(),
        "cutoff_date": cutoff_date.isoformat(),
        "dias": dias,
        "evaluados": len(candidatos),
        "afectados_count": len(afectados),
        "afectados": afectados,
        "dry_run": dry_run,
    }


def asegurar_evaluacion_inactividad_al_dia(usuario=None, dias=30):
    """
    Validación programada diaria: garantiza que la regla de inactividad de 30 días
    se ejecute automáticamente una vez por día al consultar Gerencia.
    """
    hoy = timezone.localdate()
    if InactividadEjecucionDiaria.objects.filter(fecha=hoy).exists():
        return None
    resultado = evaluar_inactividad_clientes(dias=dias, fecha_referencia=hoy, usuario=usuario)
    try:
        with transaction.atomic():
            InactividadEjecucionDiaria.objects.get_or_create(
                fecha=hoy,
                defaults={
                    "clientes_evaluados": resultado["evaluados"],
                    "clientes_afectados": resultado["afectados_count"],
                },
            )
    except IntegrityError:
        pass
    return resultado
