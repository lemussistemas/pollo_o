from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.audit import registrar_auditoria
from distribucion.models import Carga, EstadoCarga, HistorialTransicion
from facturacion.caja_cxc_views import _totales_turno
from facturacion.models import EstadoFactura, EstadoTurnoCaja, Factura, TurnoCaja

from .accounting import registrar_trazabilidad
from .models import CierreDiario, EstadoCierreDiario
from .resumen_gerencia import calcular_metricas_ganancia_dia, capturar_snapshot_inventario_diario

ESTADOS_CARGA_NO_BLOQUEANTES = (
    EstadoCarga.CERRADA,
    EstadoCarga.CANCELADA,
    EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
)


def _inicio_dia_aware(dia):
    tz = timezone.get_current_timezone()
    return timezone.make_aware(datetime.combine(dia, time.min), tz)


@transaction.atomic
def ejecutar_cierre_automatico_jornada(*, hoy=None, usuario=None, origen="SISTEMA"):
    """
    Ejecuta el cierre automático de jornada para operaciones de días anteriores (fecha < hoy):
    - Camiones/rutas sin regreso (sin flag mantener_abierto_siguiente_dia) -> pendiente_confirmacion_regreso
    - Cajas abiertas (sin flag mantener_abierto_siguiente_dia) -> cierre_auto_pendiente con saldo teórico
    - CierreDiario faltante del día anterior (y fechas con cierres automáticos) -> automatico_pendiente
    """
    hoy = hoy or timezone.localdate()
    ahora = timezone.now()
    marca_tiempo = timezone.localtime(ahora).strftime("%Y-%m-%d %H:%M:%S")

    fechas_afectadas = set()
    cargas_cerradas = []
    cajas_cerradas = []
    cierres_generados = []

    # 1. Camiones / Rutas de días anteriores sin regreso
    cargas_pendientes = (
        Carga.objects.select_for_update()
        .select_related("vehiculo")
        .filter(
            fecha__lt=hoy,
            mantener_abierto_siguiente_dia=False,
            retorno__isnull=True,
        )
        .exclude(estado__in=ESTADOS_CARGA_NO_BLOQUEANTES)
        .order_by("fecha", "id")
    )
    for carga in cargas_pendientes:
        estado_anterior = carga.estado
        carga.estado = EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO
        carga.cierre_automatico = True
        carga.cierre_automatico_en = ahora
        carga.save(update_fields=["estado", "cierre_automatico", "cierre_automatico_en"])

        obs = (
            f"Cierre automático de jornada ({marca_tiempo}, origen={origen}). "
            f"Camión {carga.vehiculo.nombre} sin regreso registrado el {carga.fecha:%Y-%m-%d}. "
            f"Inventario en cola de revisión hasta confirmación física de bodega."
        )
        HistorialTransicion.objects.create(
            entidad="carga",
            entidad_id=carga.id,
            estado_anterior=estado_anterior or "",
            estado_nuevo=EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
            usuario=usuario if getattr(usuario, "is_authenticated", False) else None,
            origen="sistema",
            observaciones=obs,
        )
        registrar_trazabilidad(
            usuario=usuario,
            modulo="distribucion",
            accion="cierre_automatico_carga",
            referencia=f"CARGA-{carga.id}",
            detalle=obs,
            datos_anteriores={"estado": estado_anterior},
            datos_nuevos={
                "estado": EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
                "cierre_automatico": True,
                "fecha_cierre_automatico": marca_tiempo,
            },
        )
        registrar_auditoria(
            usuario=usuario,
            modulo="DISTRIBUCION",
            accion="CIERRE_AUTOMATICO_CARGA",
            detalle=obs,
            referencia=f"CARGA-{carga.id}",
            origen="WEB",
        )
        fechas_afectadas.add(carga.fecha)
        cargas_cerradas.append(carga.id)

    # 2. Cajas abiertas de días anteriores
    turnos_abiertos = (
        TurnoCaja.objects.select_for_update()
        .select_related("punto", "usuario_apertura")
        .prefetch_related("movimientos")
        .filter(
            estado=EstadoTurnoCaja.ABIERTA,
            mantener_abierto_siguiente_dia=False,
        )
        .order_by("fecha_apertura", "id")
    )
    for turno in turnos_abiertos:
        fecha_turno = timezone.localtime(turno.fecha_apertura).date()
        if fecha_turno >= hoy:
            continue

        _ing_ef, ing_tr, _egr_ef, esp_ef = _totales_turno(turno)
        turno.efectivo_esperado = esp_ef
        turno.efectivo_contado = esp_ef
        turno.transferencias_verificadas = ing_tr
        turno.diferencia_efectivo = Decimal("0.00")
        turno.estado = EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE
        turno.cierre_automatico = True
        turno.fecha_cierre = ahora
        nota_auto = (
            f"Cierre automático ejecutado por el sistema ({marca_tiempo}, origen={origen}) "
            f"con saldo teórico L {esp_ef:.2f}. Pendiente de arqueo/revisión."
        )
        turno.notas_cierre = f"{turno.notas_cierre}\n{nota_auto}".strip() if turno.notas_cierre else nota_auto
        turno.save(
            update_fields=[
                "efectivo_esperado",
                "efectivo_contado",
                "transferencias_verificadas",
                "diferencia_efectivo",
                "estado",
                "cierre_automatico",
                "fecha_cierre",
                "notas_cierre",
            ]
        )

        registrar_trazabilidad(
            usuario=usuario,
            modulo="caja",
            accion="cierre_automatico_caja",
            referencia=f"CAJA-{turno.id}",
            detalle=f"Cierre automático de caja en {turno.punto.name} ({fecha_turno:%Y-%m-%d}). Saldo teórico: L {esp_ef:.2f}.",
            datos_anteriores={"estado": EstadoTurnoCaja.ABIERTA},
            datos_nuevos={
                "estado": EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE,
                "efectivo_esperado": f"{esp_ef:.2f}",
                "transferencias_verificadas": f"{ing_tr:.2f}",
                "cierre_automatico": True,
                "fecha_cierre_automatico": marca_tiempo,
            },
        )
        registrar_auditoria(
            usuario=usuario,
            modulo="CAJA",
            accion="CIERRE_AUTOMATICO_CAJA",
            detalle=nota_auto,
            referencia=f"CAJA-{turno.id}",
            monto=esp_ef,
            origen="WEB",
        )
        fechas_afectadas.add(fecha_turno)
        cajas_cerradas.append(turno.id)

    # 3. Cierre del Día faltante (día anterior y fechas recién auto-cerradas)
    ayer = hoy - timedelta(days=1)
    fechas_a_cerrar = {d for d in fechas_afectadas if d < hoy}
    fechas_a_cerrar.add(ayer)

    for dia in sorted(fechas_a_cerrar):
        if CierreDiario.objects.filter(fecha=dia).exists():
            continue
        tot = Factura.objects.filter(fecha=dia, estado=EstadoFactura.VIGENTE).aggregate(
            total=Sum("total_documento"),
            exenta=Sum("exenta"),
            gravada=Sum("gravada_15"),
            impuesto=Sum("isv_15"),
        )
        motivo = (
            f"Cierre automático de jornada ejecutado el {marca_tiempo} ({origen}). "
            f"Camiones auto-cerrados: {len(cargas_cerradas)}; Cajas auto-cerradas: {len(cajas_cerradas)}."
        )[:240]
        metricas = calcular_metricas_ganancia_dia(dia)
        CierreDiario.objects.create(
            fecha=dia,
            concepto=f"Cierre Diario Automático {dia:%Y-%m-%d}",
            venta_libre=tot["exenta"] or Decimal("0.00"),
            venta_gravada=tot["gravada"] or Decimal("0.00"),
            impuesto=tot["impuesto"] or Decimal("0.00"),
            total=tot["total"] or Decimal("0.00"),
            estado=EstadoCierreDiario.AUTOMATICO_PENDIENTE,
            cierre_automatico=True,
            requiere_revision=True,
            motivo_revision=motivo,
            **metricas,
        )
        registrar_trazabilidad(
            usuario=usuario,
            modulo="contabilidad",
            accion="cierre_automatico_dia",
            referencia=f"CIERRE-{dia:%Y-%m-%d}",
            detalle=motivo,
            datos_nuevos={
                "fecha": dia.isoformat(),
                "estado": EstadoCierreDiario.AUTOMATICO_PENDIENTE,
                "cierre_automatico": True,
                "total": f"{(tot['total'] or Decimal('0.00')):.2f}",
            },
        )
        registrar_auditoria(
            usuario=usuario,
            modulo="CONTABILIDAD",
            accion="CIERRE_AUTOMATICO_DIA",
            detalle=motivo,
            referencia=f"CIERRE-{dia:%Y-%m-%d}",
            monto=tot["total"] or Decimal("0.00"),
            origen="WEB",
        )
        cierres_generados.append(dia.isoformat())

    capturar_snapshot_inventario_diario(hoy)

    return {
        "fecha_ejecucion": hoy.isoformat(),
        "cargas_cerradas": cargas_cerradas,
        "cajas_cerradas": cajas_cerradas,
        "cierres_diarios_generados": cierres_generados,
    }


def asegurar_cierre_automatico_al_dia(usuario=None):
    """
    Validación automática al iniciar jornada o cargar el dashboard por si el cron no corrió.
    Realiza una comprobación rápida y solo ejecuta la transacción si hay pendientes de días anteriores.
    """
    hoy = timezone.localdate()
    ayer = hoy - timedelta(days=1)
    inicio_hoy = _inicio_dia_aware(hoy)

    hay_cargas = (
        Carga.objects.filter(
            fecha__lt=hoy,
            mantener_abierto_siguiente_dia=False,
            retorno__isnull=True,
        )
        .exclude(estado__in=ESTADOS_CARGA_NO_BLOQUEANTES)
        .exists()
    )
    hay_cajas = TurnoCaja.objects.filter(
        estado=EstadoTurnoCaja.ABIERTA,
        mantener_abierto_siguiente_dia=False,
        fecha_apertura__lt=inicio_hoy,
    ).exists()
    falta_cierre_ayer = not CierreDiario.objects.filter(fecha=ayer).exists()

    if hay_cargas or hay_cajas or falta_cierre_ayer:
        return ejecutar_cierre_automatico_jornada(hoy=hoy, usuario=usuario, origen="AUTO_DASHBOARD")
    capturar_snapshot_inventario_diario(hoy)
    return None
