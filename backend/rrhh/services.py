import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone


def _safe_anniversary_date(fecha_ingreso: date, target_year: int) -> date:
    """Devuelve la fecha de aniversario en target_year (maneja 29 de febrero)."""
    try:
        return fecha_ingreso.replace(year=target_year)
    except ValueError:
        # 29 de febrero en año no bisiesto -> 28 de febrero
        return date(target_year, 2, 28)


def calcular_antiguedad(fecha_ingreso: date, fecha_referencia: date | None = None) -> dict:
    """Calcula la antigüedad exacta en años, meses y días desde fecha_ingreso."""
    ref = fecha_referencia or timezone.localdate()
    if ref <= fecha_ingreso:
        return {
            "anios": 0,
            "meses": 0,
            "dias": 0,
            "total_dias": 0,
            "texto": "0 años, 0 meses, 0 días",
        }

    anios = ref.year - fecha_ingreso.year
    meses = ref.month - fecha_ingreso.month
    dias = ref.day - fecha_ingreso.day

    if dias < 0:
        meses -= 1
        if ref.month == 1:
            prev_year, prev_month = ref.year - 1, 12
        else:
            prev_year, prev_month = ref.year, ref.month - 1
        days_in_prev = calendar.monthrange(prev_year, prev_month)[1]
        dias = days_in_prev - min(fecha_ingreso.day, days_in_prev) + ref.day

    if meses < 0:
        anios -= 1
        meses += 12

    total_dias = (ref - fecha_ingreso).days

    partes = [
        f"{anios} {'año' if anios == 1 else 'años'}",
        f"{meses} {'mes' if meses == 1 else 'meses'}",
        f"{dias} {'día' if dias == 1 else 'días'}",
    ]
    return {
        "anios": anios,
        "meses": meses,
        "dias": dias,
        "total_dias": total_dias,
        "texto": ", ".join(partes),
    }


def dias_vacaciones_segun_antiguedad(anios_completos: int) -> int:
    """Días de vacaciones según Código de Trabajo de Honduras (Art. 346):
    - < 1 año: 0 días
    - 1er año cumplido: 10 días
    - 2do año cumplido: 12 días
    - 3er año cumplido: 15 días
    - 4to año en adelante: 20 días
    """
    if anios_completos <= 0:
        return 0
    if anios_completos == 1:
        return 10
    if anios_completos == 2:
        return 12
    if anios_completos == 3:
        return 15
    return 20


def calcular_cesantia_referencial(
    sueldo_base: Decimal,
    fecha_ingreso: date,
    tope_meses: Decimal | None = Decimal("25.00"),
    fecha_referencia: date | None = None,
) -> dict:
    """Cálculo referencial de auxilio de cesantía (Honduras: 1 mes de sueldo por año trabajado,
    proporcional por fracción, con tope configurable en meses/años).
    """
    ref = fecha_referencia or timezone.localdate()
    ant = calcular_antiguedad(fecha_ingreso, ref)
    sueldo = Decimal(sueldo_base or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if ant["total_dias"] <= 0 or sueldo <= 0:
        return {
            "etiqueta": "Cálculo referencial",
            "sueldo_base": sueldo,
            "antiguedad_anios": ant["anios"],
            "antiguedad_meses": ant["meses"],
            "antiguedad_dias": ant["dias"],
            "anios_equivalentes": Decimal("0.0000"),
            "tope_meses": tope_meses if tope_meses is not None else Decimal("0.00"),
            "tope_aplicado": False,
            "anios_computables": Decimal("0.0000"),
            "monto_estimado": Decimal("0.00"),
            "nota": "Cálculo referencial: 1 mes de sueldo por año trabajado (proporcional por fracción).",
        }

    # Año comercial de 360 días (12 meses de 30 días) alineado al desglose años/meses/días
    dias_comerciales = Decimal(ant["anios"] * 360 + ant["meses"] * 30 + ant["dias"])
    anios_equivalentes = (dias_comerciales / Decimal("360")).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )

    tope = Decimal(tope_meses) if tope_meses is not None else Decimal("0.00")
    tope_aplicado = False
    anios_computables = anios_equivalentes
    if tope > 0 and anios_equivalentes > tope:
        anios_computables = tope.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        tope_aplicado = True

    monto_estimado = (sueldo * anios_computables).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "etiqueta": "Cálculo referencial",
        "sueldo_base": sueldo,
        "antiguedad_anios": ant["anios"],
        "antiguedad_meses": ant["meses"],
        "antiguedad_dias": ant["dias"],
        "anios_equivalentes": anios_equivalentes,
        "tope_meses": tope,
        "tope_aplicado": tope_aplicado,
        "anios_computables": anios_computables,
        "monto_estimado": monto_estimado,
        "nota": "Cálculo referencial: 1 mes de sueldo por año trabajado (proporcional por fracción).",
    }


def calcular_proximo_aniversario(fecha_ingreso: date, fecha_referencia: date | None = None) -> dict:
    """Calcula la fecha del próximo aniversario laboral (o el de hoy si coincide) y los días restantes."""
    ref = fecha_referencia or timezone.localdate()
    if ref < fecha_ingreso:
        proximo = _safe_anniversary_date(fecha_ingreso, fecha_ingreso.year + 1)
        return {
            "fecha_aniversario": proximo,
            "dias_restantes": (proximo - ref).days,
            "anios_que_cumple": 1,
            "es_hoy": False,
        }

    aniversario_este_anio = _safe_anniversary_date(fecha_ingreso, ref.year)
    if aniversario_este_anio == ref and ref.year > fecha_ingreso.year:
        return {
            "fecha_aniversario": aniversario_este_anio,
            "dias_restantes": 0,
            "anios_que_cumple": ref.year - fecha_ingreso.year,
            "es_hoy": True,
        }

    if aniversario_este_anio > ref and ref.year > fecha_ingreso.year:
        proximo = aniversario_este_anio
    elif aniversario_este_anio > ref and ref.year == fecha_ingreso.year:
        # El primer aniversario es el año siguiente al ingreso
        proximo = _safe_anniversary_date(fecha_ingreso, fecha_ingreso.year + 1)
    else:
        proximo = _safe_anniversary_date(fecha_ingreso, ref.year + 1)

    return {
        "fecha_aniversario": proximo,
        "dias_restantes": (proximo - ref).days,
        "anios_que_cumple": proximo.year - fecha_ingreso.year,
        "es_hoy": False,
    }


def rango_anio_servicio_actual(fecha_ingreso: date, fecha_referencia: date | None = None) -> tuple[date, date]:
    """Devuelve (inicio, fin) del año de servicio en curso para contar vacaciones del período."""
    ref = fecha_referencia or timezone.localdate()
    if ref <= fecha_ingreso:
        return fecha_ingreso, _safe_anniversary_date(fecha_ingreso, fecha_ingreso.year + 1) - timedelta(days=1)

    aniv_actual = _safe_anniversary_date(fecha_ingreso, ref.year)
    if ref >= aniv_actual:
        inicio = aniv_actual
        fin = _safe_anniversary_date(fecha_ingreso, ref.year + 1) - timedelta(days=1)
    else:
        inicio = _safe_anniversary_date(fecha_ingreso, ref.year - 1)
        fin = aniv_actual - timedelta(days=1)
    return inicio, fin
