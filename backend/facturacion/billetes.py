from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from rest_framework.exceptions import ValidationError

from .models import (
    DEFAULT_UMBRALES_SENCILLO,
    DENOMINACIONES_BILLETES,
    EstadoTurnoCaja,
    TurnoCaja,
    UmbralDenominacion,
    desglose_vacio,
)


def _d2(val):
    try:
        return Decimal(str(val if val not in (None, "") else "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Monto inválido en desglose: {val}"}) from exc


def normalizar_desglose(raw):
    if not raw or not isinstance(raw, dict):
        return desglose_vacio()
    out = {}
    for denom in DENOMINACIONES_BILLETES:
        val = raw.get(denom, 0)
        if val in (None, ""):
            qty = 0
        else:
            try:
                qty = int(val)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"desglose": f"Cantidad inválida para billete de L {denom}."}) from exc
        if qty < 0:
            raise ValidationError({"desglose": f"La cantidad de billetes de L {denom} no puede ser negativa."})
        out[denom] = qty
    monedas = _d2(raw.get("monedas", "0.00"))
    if monedas < 0:
        raise ValidationError({"desglose": "El monto en monedas no puede ser negativo."})
    out["monedas"] = f"{monedas:.2f}"
    return out


def tiene_desglose(raw):
    if not raw or not isinstance(raw, dict):
        return False
    norm = normalizar_desglose(raw)
    if Decimal(norm["monedas"]) > 0:
        return True
    return any(norm[d] > 0 for d in DENOMINACIONES_BILLETES)


def total_desglose(desglose):
    norm = normalizar_desglose(desglose)
    total = Decimal(norm["monedas"])
    for denom in DENOMINACIONES_BILLETES:
        total += Decimal(denom) * Decimal(norm[denom])
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def aplicar_movimiento_desglose(actual, entrada=None, salida=None):
    base = normalizar_desglose(actual)
    ent = normalizar_desglose(entrada) if entrada else desglose_vacio()
    sal = normalizar_desglose(salida) if salida else desglose_vacio()

    nuevo = {}
    for denom in DENOMINACIONES_BILLETES:
        qty = base[denom] + ent[denom] - sal[denom]
        nuevo[denom] = max(0, qty)
    monedas = Decimal(base["monedas"]) + Decimal(ent["monedas"]) - Decimal(sal["monedas"])
    nuevo["monedas"] = f"{max(Decimal('0.00'), monedas):.2f}"
    return nuevo


def umbrales_para_punto(punto_id=None):
    umbrales = dict(DEFAULT_UMBRALES_SENCILLO)
    for row in UmbralDenominacion.objects.filter(punto__isnull=True):
        if row.denominacion in umbrales:
            umbrales[row.denominacion] = row.cantidad_minima
    if punto_id:
        for row in UmbralDenominacion.objects.filter(punto_id=punto_id):
            if row.denominacion in umbrales:
                umbrales[row.denominacion] = row.cantidad_minima
    return umbrales


def alertas_sencillo_turno(turno):
    if turno.estado != EstadoTurnoCaja.ABIERTA:
        return []
    actual = normalizar_desglose(turno.desglose_actual)
    umbrales = umbrales_para_punto(turno.punto_id)
    alertas = []
    for denom in DENOMINACIONES_BILLETES:
        minimo = int(umbrales.get(denom, 0))
        if minimo <= 0:
            continue
        cant = int(actual.get(denom, 0))
        if cant < minimo:
            alertas.append(
                {
                    "denominacion": denom,
                    "etiqueta": f"L {denom}",
                    "cantidad_actual": cant,
                    "cantidad_minima": minimo,
                    "faltante": minimo - cant,
                }
            )
    return alertas


def alertas_sencillo_globales():
    turnos = TurnoCaja.objects.filter(estado=EstadoTurnoCaja.ABIERTA).select_related("punto")
    resumen = []
    for turno in turnos:
        alertas = alertas_sencillo_turno(turno)
        if alertas:
            resumen.append(
                {
                    "turno_id": turno.id,
                    "punto_id": turno.punto_id,
                    "punto_nombre": turno.punto.name,
                    "total_alertas": len(alertas),
                    "alertas": alertas,
                }
            )
    return resumen
