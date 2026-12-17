from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import AlertaSistema, CategoriaAlerta, SeveridadAlerta


_SEVERIDAD_RANK = {
    SeveridadAlerta.INFO: 1,
    SeveridadAlerta.ADVERTENCIA: 2,
    SeveridadAlerta.CRITICA: 3,
}

_AUTO_PREFIXES = (
    "stock_min:",
    "stock_offline:",
    "lote_vence:",
    "temperatura:",
    "cxc:",
    "cxp:",
    "ruta_plazo:",
    "vehiculo_mant_24h:",
    "mant_prev:",
    "vacacion:",
)


def _upsert_alerta(
    *,
    clave_unica: str,
    categoria: str,
    severidad: str,
    titulo: str,
    mensaje: str,
    referencia_tipo: str,
    referencia_id: int | None,
    enlace: str,
    metadata: dict,
    existentes: dict[str, AlertaSistema],
    now,
    stats: dict[str, int],
) -> None:
    actual = existentes.get(clave_unica)
    titulo_limpio = titulo[:160]
    if actual is None:
        AlertaSistema.objects.create(
            clave_unica=clave_unica,
            categoria=categoria,
            severidad=severidad,
            titulo=titulo_limpio,
            mensaje=mensaje,
            referencia_tipo=referencia_tipo,
            referencia_id=referencia_id,
            enlace=enlace,
            metadata=metadata,
        )
        stats["creadas"] += 1
        return

    empeoro = _SEVERIDAD_RANK.get(severidad, 0) > _SEVERIDAD_RANK.get(actual.severidad, 0)
    if actual.resuelta and not empeoro:
        return

    cambios = []
    if actual.resuelta and empeoro:
        actual.resuelta = False
        actual.resuelta_por = None
        actual.resuelta_en = None
        actual.nota_resolucion = ""
        actual.leida = False
        actual.leida_por = None
        actual.leida_en = None
        cambios.extend(
            ["resuelta", "resuelta_por", "resuelta_en", "nota_resolucion", "leida", "leida_por", "leida_en"]
        )

    for field, val in (
        ("categoria", categoria),
        ("severidad", severidad),
        ("titulo", titulo_limpio),
        ("mensaje", mensaje),
        ("referencia_tipo", referencia_tipo),
        ("referencia_id", referencia_id),
        ("enlace", enlace),
        ("metadata", metadata),
    ):
        if getattr(actual, field) != val:
            setattr(actual, field, val)
            cambios.append(field)

    if cambios:
        actual.save(update_fields=[*cambios, "actualizada_en"])
        stats["actualizadas"] += 1


def evaluar_alertas_sistema(hoy=None, now=None) -> dict[str, int]:
    """Evalúa todas las fuentes operativas y consolida alertas en AlertaSistema."""
    from bodega.models import (
        AlertaStockMinimo,
        AlertaStockOffline,
        Compra,
        CondicionCompra,
        EstadoCompra,
        Existencia,
        RegistroTemperatura,
    )
    from distribucion.models import Carga, EstadoCarga, PlanMantenimientoPreventivo, Vehiculo
    from facturacion.models import CondicionDocumento, EstadoFactura, Factura
    from rrhh.models import ConfiguracionRRHH, EstadoVacacion, Vacacion

    hoy = hoy or timezone.localdate()
    now = now or timezone.now()

    stats = {"creadas": 0, "actualizadas": 0, "autoresueltas": 0, "activas_total": 0}
    claves_vigentes: set[str] = set()
    existentes = {a.clave_unica: a for a in AlertaSistema.objects.all()}

    def registrar(clave_unica, **kwargs):
        claves_vigentes.add(clave_unica)
        _upsert_alerta(
            clave_unica=clave_unica,
            existentes=existentes,
            now=now,
            stats=stats,
            **kwargs,
        )

    with transaction.atomic():
        # 1. Stock mínimo
        for a in AlertaStockMinimo.objects.filter(resuelta=False).select_related("producto", "ubicacion"):
            sev = SeveridadAlerta.CRITICA if a.existencia_actual <= 0 else SeveridadAlerta.ADVERTENCIA
            registrar(
                f"stock_min:{a.id}",
                categoria=CategoriaAlerta.INVENTARIO,
                severidad=sev,
                titulo=f"Stock bajo: {a.producto.nombre}",
                mensaje=a.mensaje,
                referencia_tipo="AlertaStockMinimo",
                referencia_id=a.id,
                enlace="/bodega",
                metadata={
                    "producto_id": a.producto_id,
                    "ubicacion_id": a.ubicacion_id,
                    "ubicacion": a.ubicacion.nombre,
                    "existencia": str(a.existencia_actual),
                    "stock_minimo": str(a.stock_minimo),
                    "roles_destino": ["inventario", "bodega", "gerencia", "admin"],
                },
            )

        # 2. Diferencias de stock offline
        for a in AlertaStockOffline.objects.filter(resuelta=False).select_related("producto", "factura"):
            registrar(
                f"stock_offline:{a.id}",
                categoria=CategoriaAlerta.INVENTARIO,
                severidad=SeveridadAlerta.CRITICA,
                titulo=f"Diferencia offline: {a.producto.nombre}",
                mensaje=a.mensaje,
                referencia_tipo="AlertaStockOffline",
                referencia_id=a.id,
                enlace="/bodega",
                metadata={
                    "producto_id": a.producto_id,
                    "factura_id": a.factura_id,
                    "diferencia": str(a.diferencia),
                },
            )

        # 3. Lotes próximos a vencer (<= 15 días) o vencidos
        limite_vence = hoy + timedelta(days=15)
        lotes_qs = (
            Existencia.objects.filter(
                cantidad__gt=0,
                fecha_vencimiento__isnull=False,
                fecha_vencimiento__lte=limite_vence,
            )
            .select_related("producto", "ubicacion")
        )
        for ex in lotes_qs:
            dias = (ex.fecha_vencimiento - hoy).days
            ubic_nombre = ex.ubicacion.nombre if ex.ubicacion_id else "Bodega Principal"
            lote_txt = ex.lote or "Sin lote"
            if dias < 0:
                sev = SeveridadAlerta.CRITICA
                titulo = f"Lote vencido: {ex.producto.nombre}"
                msg = (
                    f"El lote '{lote_txt}' en {ubic_nombre} venció hace {abs(dias)} día(s) "
                    f"({ex.fecha_vencimiento:%Y-%m-%d}). Cantidad: {ex.cantidad}."
                )
            elif dias <= 7:
                sev = SeveridadAlerta.CRITICA
                titulo = f"Lote vence en {dias} día(s): {ex.producto.nombre}"
                msg = (
                    f"El lote '{lote_txt}' en {ubic_nombre} vence el {ex.fecha_vencimiento:%Y-%m-%d} "
                    f"({dias} días). Cantidad: {ex.cantidad}."
                )
            else:
                sev = SeveridadAlerta.ADVERTENCIA
                titulo = f"Lote próximo a vencer ({dias} días): {ex.producto.nombre}"
                msg = (
                    f"El lote '{lote_txt}' en {ubic_nombre} vence el {ex.fecha_vencimiento:%Y-%m-%d} "
                    f"(en {dias} días). Cantidad: {ex.cantidad}."
                )
            registrar(
                f"lote_vence:{ex.id}",
                categoria=CategoriaAlerta.VENCIMIENTO,
                severidad=sev,
                titulo=titulo,
                mensaje=msg,
                referencia_tipo="Existencia",
                referencia_id=ex.id,
                enlace="/bodega",
                metadata={
                    "producto_id": ex.producto_id,
                    "ubicacion_id": ex.ubicacion_id,
                    "lote": lote_txt,
                    "fecha_vencimiento": ex.fecha_vencimiento.isoformat(),
                    "dias_restantes": dias,
                },
            )

        # 4. Temperaturas fuera de rango (último registro por ubicación)
        ultimos_ids = (
            RegistroTemperatura.objects.values("ubicacion_id")
            .annotate(max_id=Max("id"))
            .values_list("max_id", flat=True)
        )
        for reg in RegistroTemperatura.objects.filter(id__in=list(ultimos_ids), fuera_de_rango=True).select_related("ubicacion"):
            registrar(
                f"temperatura:{reg.ubicacion_id}:{reg.id}",
                categoria=CategoriaAlerta.TEMPERATURA,
                severidad=SeveridadAlerta.CRITICA,
                titulo=f"Temperatura fuera de rango en {reg.ubicacion.nombre}",
                mensaje=(
                    f"Lectura de {reg.temperatura_c}°C fuera del rango permitido "
                    f"({reg.rango_min}°C a {reg.rango_max}°C). {reg.observacion}".strip()
                ),
                referencia_tipo="RegistroTemperatura",
                referencia_id=reg.id,
                enlace="/bodega",
                metadata={
                    "ubicacion_id": reg.ubicacion_id,
                    "temperatura_c": str(reg.temperatura_c),
                    "rango_min": str(reg.rango_min),
                    "rango_max": str(reg.rango_max),
                },
            )

        # 5. Facturas CxC vencidas o próximas a vencer (<= 7 días)
        limite_cxc = hoy + timedelta(days=7)
        cxc_qs = (
            Factura.objects.filter(
                estado=EstadoFactura.VIGENTE,
                condicion=CondicionDocumento.CREDITO,
                fecha_vencimiento__isnull=False,
                fecha_vencimiento__lte=limite_cxc,
            )
            .select_related("cliente", "punto")
            .prefetch_related("lineas", "notas", "pagos")
        )
        for fac in cxc_qs:
            saldo = fac.saldo()
            if saldo <= Decimal("0.00"):
                continue
            dias = (fac.fecha_vencimiento - hoy).days
            cliente_nombre = fac.cliente.nombre if fac.cliente_id else "Cliente"
            if dias < 0:
                sev = SeveridadAlerta.CRITICA
                titulo = f"CxC vencida: {fac.codigo} ({cliente_nombre})"
                msg = (
                    f"Factura {fac.codigo} de {cliente_nombre} vencida hace {abs(dias)} día(s) "
                    f"({fac.fecha_vencimiento:%Y-%m-%d}). Saldo pendiente: L {saldo:.2f}."
                )
            else:
                sev = SeveridadAlerta.ADVERTENCIA
                titulo = f"CxC próxima a vencer: {fac.codigo}"
                msg = (
                    f"Factura {fac.codigo} de {cliente_nombre} vence en {dias} día(s) "
                    f"({fac.fecha_vencimiento:%Y-%m-%d}). Saldo pendiente: L {saldo:.2f}."
                )
            registrar(
                f"cxc:{fac.id}",
                categoria=CategoriaAlerta.CXC,
                severidad=sev,
                titulo=titulo,
                mensaje=msg,
                referencia_tipo="Factura",
                referencia_id=fac.id,
                enlace="/caja",
                metadata={
                    "factura_codigo": fac.codigo,
                    "cliente_id": fac.cliente_id,
                    "saldo": f"{saldo:.2f}",
                    "fecha_vencimiento": fac.fecha_vencimiento.isoformat(),
                    "dias": dias,
                },
            )

        # 6. Facturas CxP vencidas o próximas a vencer (<= 7 días)
        cxp_qs = (
            Compra.objects.filter(
                estado__in=[EstadoCompra.CONFIRMADA, EstadoCompra.PENDIENTE_BODEGA],
                condicion_pago=CondicionCompra.CREDITO,
                fecha_vencimiento__isnull=False,
                fecha_vencimiento__lte=limite_cxc,
            )
            .select_related("proveedor")
            .prefetch_related("pagos", "devoluciones")
        )
        for compra in cxp_qs:
            saldo = compra.saldo_pendiente()
            if saldo <= Decimal("0.00"):
                continue
            dias = (compra.fecha_vencimiento - hoy).days
            prov_nombre = compra.proveedor.nombre if compra.proveedor_id else "Proveedor"
            if dias < 0:
                sev = SeveridadAlerta.CRITICA
                titulo = f"CxP vencida: {compra.codigo} ({prov_nombre})"
                msg = (
                    f"Compra {compra.codigo} (Factura {compra.numero_factura}) a {prov_nombre} "
                    f"vencida hace {abs(dias)} día(s). Saldo pendiente: L {saldo:.2f}."
                )
            else:
                sev = SeveridadAlerta.ADVERTENCIA
                titulo = f"CxP próxima a vencer: {compra.codigo}"
                msg = (
                    f"Compra {compra.codigo} (Factura {compra.numero_factura}) a {prov_nombre} "
                    f"vence en {dias} día(s). Saldo pendiente: L {saldo:.2f}."
                )
            registrar(
                f"cxp:{compra.id}",
                categoria=CategoriaAlerta.CXP,
                severidad=sev,
                titulo=titulo,
                mensaje=msg,
                referencia_tipo="Compra",
                referencia_id=compra.id,
                enlace="/compras",
                metadata={
                    "compra_codigo": compra.codigo,
                    "proveedor_id": compra.proveedor_id,
                    "saldo": f"{saldo:.2f}",
                    "fecha_vencimiento": compra.fecha_vencimiento.isoformat(),
                    "dias": dias,
                },
            )

        # 7. Rutas abiertas fuera de plazo
        cargas_abiertas = (
            Carga.objects.exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
            .filter(fecha__lt=hoy)
            .select_related("vehiculo")
        )
        ayer = hoy - timedelta(days=1)
        for carga in cargas_abiertas:
            if carga.mantener_abierto_siguiente_dia and carga.fecha == ayer:
                continue
            dias_abierta = (hoy - carga.fecha).days
            registrar(
                f"ruta_plazo:{carga.id}",
                categoria=CategoriaAlerta.RUTAS,
                severidad=SeveridadAlerta.CRITICA,
                titulo=f"Ruta abierta fuera de plazo: {carga.vehiculo.nombre}",
                mensaje=(
                    f"La carga #{carga.id} ({carga.vehiculo.nombre}) del {carga.fecha:%Y-%m-%d} "
                    f"sigue en estado '{carga.get_estado_display()}' ({dias_abierta} día(s) de atraso)."
                ),
                referencia_tipo="Carga",
                referencia_id=carga.id,
                enlace="/regreso",
                metadata={
                    "vehiculo_id": carga.vehiculo_id,
                    "estado": carga.estado,
                    "fecha": carga.fecha.isoformat(),
                    "dias_atraso": dias_abierta,
                },
            )

        # 8a. Vehículos en mantenimiento > 24h
        for v in Vehiculo.objects.filter(activo=True, en_mantenimiento=True, mantenimiento_desde__isnull=False):
            horas = (now - v.mantenimiento_desde).total_seconds() / 3600.0
            if horas < 24:
                continue
            sev = SeveridadAlerta.CRITICA if horas >= 72 else SeveridadAlerta.ADVERTENCIA
            registrar(
                f"vehiculo_mant_24h:{v.id}",
                categoria=CategoriaAlerta.RUTAS,
                severidad=sev,
                titulo=f"Vehículo en taller >24h: {v.nombre}",
                mensaje=(
                    f"{v.nombre} lleva {int(horas)} hora(s) en mantenimiento "
                    f"({v.motivo_mantenimiento or 'sin motivo registrado'})."
                ),
                referencia_tipo="Vehiculo",
                referencia_id=v.id,
                enlace="/mantenimiento-flota",
                metadata={"vehiculo_id": v.id, "horas": round(horas, 1)},
            )

        # 8b. Planes de mantenimiento preventivo vencidos o próximos
        for plan in PlanMantenimientoPreventivo.objects.filter(activo=True, vehiculo__activo=True).select_related("vehiculo"):
            km_actual = plan.vehiculo.kilometraje_actual or 0
            vencido_km = plan.proximo_km is not None and km_actual >= plan.proximo_km
            vencido_fecha = plan.proxima_fecha is not None and plan.proxima_fecha <= hoy
            proximo_km = (
                plan.proximo_km is not None
                and not vencido_km
                and (plan.proximo_km - km_actual) <= (plan.alerta_km_previo or 0)
            )
            proximo_fecha = (
                plan.proxima_fecha is not None
                and not vencido_fecha
                and (plan.proxima_fecha - hoy).days <= (plan.alerta_dias_previo or 0)
            )
            if not (vencido_km or vencido_fecha or proximo_km or proximo_fecha):
                continue
            if vencido_km or vencido_fecha:
                sev = SeveridadAlerta.CRITICA
                titulo = f"Mantenimiento vencido: {plan.vehiculo.nombre}"
                msg = f"Servicio '{plan.nombre_servicio}' vencido (km actual: {km_actual}, próximo: {plan.proximo_km or '-'})."
            else:
                sev = SeveridadAlerta.ADVERTENCIA
                titulo = f"Mantenimiento próximo: {plan.vehiculo.nombre}"
                msg = f"Servicio '{plan.nombre_servicio}' próximo a vencer (km actual: {km_actual}, próximo: {plan.proximo_km or '-'})."
            registrar(
                f"mant_prev:{plan.id}",
                categoria=CategoriaAlerta.RUTAS,
                severidad=sev,
                titulo=titulo,
                mensaje=msg,
                referencia_tipo="PlanMantenimientoPreventivo",
                referencia_id=plan.id,
                enlace="/mantenimiento-flota",
                metadata={"vehiculo_id": plan.vehiculo_id, "plan_id": plan.id},
            )

        # 9. Vacaciones próximas de empleados
        config_rrhh = ConfiguracionRRHH.get_solo()
        dias_anticipada = config_rrhh.dias_alerta_vacaciones_anticipada or 15
        dias_urgente = config_rrhh.dias_alerta_vacaciones_urgente or 3
        vac_qs = Vacacion.objects.filter(
            estado=EstadoVacacion.PROGRAMADA,
            empleado__activo=True,
            fecha_inicio__gte=hoy,
            fecha_inicio__lte=hoy + timedelta(days=dias_anticipada),
        ).select_related("empleado")
        for vac in vac_qs:
            dias = (vac.fecha_inicio - hoy).days
            sev = SeveridadAlerta.ADVERTENCIA if dias <= dias_urgente else SeveridadAlerta.INFO
            registrar(
                f"vacacion:{vac.id}",
                categoria=CategoriaAlerta.RRHH,
                severidad=sev,
                titulo=f"Vacaciones próximas: {vac.empleado.nombre_completo}",
                mensaje=(
                    f"{vac.empleado.nombre_completo} inicia vacaciones en {dias} día(s) "
                    f"({vac.fecha_inicio:%Y-%m-%d} al {vac.fecha_fin:%Y-%m-%d})."
                ),
                referencia_tipo="Vacacion",
                referencia_id=vac.id,
                enlace="/rrhh",
                metadata={"empleado_id": vac.empleado_id, "dias_restantes": dias},
            )

        # Auto-resolver alertas automáticas cuya condición desapareció
        for clave, alerta in existentes.items():
            if alerta.resuelta:
                continue
            if clave.startswith(_AUTO_PREFIXES) and clave not in claves_vigentes:
                alerta.resuelta = True
                alerta.resuelta_en = now
                alerta.nota_resolucion = "Resuelta automáticamente al normalizarse la condición."
                alerta.save(update_fields=["resuelta", "resuelta_en", "nota_resolucion", "actualizada_en"])
                stats["autoresueltas"] += 1

    stats["activas_total"] = AlertaSistema.objects.filter(resuelta=False).count()
    return stats
