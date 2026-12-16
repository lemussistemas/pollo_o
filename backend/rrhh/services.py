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


ZERO = Decimal("0.00")


def _d2(val) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calcular_monto_horas_extra(
    sueldo_base: Decimal,
    tipo_novedad: str,
    cantidad_horas: Decimal,
    config=None,
) -> Decimal:
    """Calcula el monto de horas extra según factores configurables (Honduras: 25% diurna, 50% mixta, 75% nocturna)."""
    if config is None:
        from .models import ConfiguracionRRHH

        config = ConfiguracionRRHH.get_solo()

    horas = Decimal(str(cantidad_horas or 0))
    sueldo = Decimal(str(sueldo_base or 0))
    if horas <= 0 or sueldo <= 0:
        return ZERO

    horas_base = Decimal(str(config.horas_mensuales_base or 240))
    if horas_base <= 0:
        horas_base = Decimal("240")
    valor_hora = sueldo / horas_base

    recargos = {
        "horas_extra_diurna": Decimal(str(config.recargo_hora_extra_diurna or 0)),
        "horas_extra_mixta": Decimal(str(config.recargo_hora_extra_mixta or 0)),
        "horas_extra_nocturna": Decimal(str(config.recargo_hora_extra_nocturna or 0)),
    }
    recargo_pct = recargos.get(tipo_novedad, ZERO)
    factor = Decimal("1.00") + (recargo_pct / Decimal("100.00"))
    return _d2(valor_hora * factor * horas)


def calcular_monto_ausencia_horas(
    sueldo_base: Decimal,
    cantidad_horas: Decimal,
    config=None,
) -> Decimal:
    """Calcula la deducción por ausencia en horas al valor hora ordinaria."""
    if config is None:
        from .models import ConfiguracionRRHH

        config = ConfiguracionRRHH.get_solo()

    horas = Decimal(str(cantidad_horas or 0))
    sueldo = Decimal(str(sueldo_base or 0))
    if horas <= 0 or sueldo <= 0:
        return ZERO

    horas_base = Decimal(str(config.horas_mensuales_base or 240))
    if horas_base <= 0:
        horas_base = Decimal("240")
    valor_hora = sueldo / horas_base
    return _d2(valor_hora * horas)


def calcular_ihss(
    sueldo_mensual: Decimal,
    config=None,
    factor_periodo: Decimal = Decimal("1.00"),
) -> dict:
    """Calcula aporte laboral y patronal IHSS aplicando el techo salarial configurable."""
    if config is None:
        from .models import ConfiguracionRRHH

        config = ConfiguracionRRHH.get_solo()

    sueldo = max(ZERO, Decimal(str(sueldo_mensual or 0)))
    techo = Decimal(str(config.ihss_techo_salarial or 0))
    base_mensual = min(sueldo, techo) if techo > 0 else sueldo

    tasa_lab = Decimal(str(config.ihss_tasa_laboral or 0)) / Decimal("100.00")
    tasa_pat = Decimal(str(config.ihss_tasa_patronal or 0)) / Decimal("100.00")

    laboral_mensual = _d2(base_mensual * tasa_lab)
    patronal_mensual = _d2(base_mensual * tasa_pat)

    return {
        "base_mensual": _d2(base_mensual),
        "laboral_mensual": laboral_mensual,
        "patronal_mensual": patronal_mensual,
        "laboral": _d2(laboral_mensual * factor_periodo),
        "patronal": _d2(patronal_mensual * factor_periodo),
    }


def calcular_rap(
    sueldo_mensual: Decimal,
    config=None,
    factor_periodo: Decimal = Decimal("1.00"),
) -> dict:
    """Calcula aporte laboral y patronal RAP configurable (sueldo total o excedente IHSS)."""
    if config is None:
        from .models import ConfiguracionRRHH

        config = ConfiguracionRRHH.get_solo()

    sueldo = max(ZERO, Decimal(str(sueldo_mensual or 0)))
    techo_ihss = Decimal(str(config.ihss_techo_salarial or 0))
    if getattr(config, "rap_aplicar_sobre_excedente_ihss", False) and techo_ihss > 0:
        base_mensual = max(ZERO, sueldo - techo_ihss)
    else:
        base_mensual = sueldo

    techo_rap = Decimal(str(config.rap_techo_salarial or 0))
    if techo_rap > 0:
        base_mensual = min(base_mensual, techo_rap)

    tasa_lab = Decimal(str(config.rap_tasa_laboral or 0)) / Decimal("100.00")
    tasa_pat = Decimal(str(config.rap_tasa_patronal or 0)) / Decimal("100.00")

    laboral_mensual = _d2(base_mensual * tasa_lab)
    patronal_mensual = _d2(base_mensual * tasa_pat)

    return {
        "base_mensual": _d2(base_mensual),
        "laboral_mensual": laboral_mensual,
        "patronal_mensual": patronal_mensual,
        "laboral": _d2(laboral_mensual * factor_periodo),
        "patronal": _d2(patronal_mensual * factor_periodo),
    }


def calcular_infop(base_periodo: Decimal, config=None) -> Decimal:
    """Calcula aporte patronal INFOP (por defecto 1% sobre total devengado)."""
    if config is None:
        from .models import ConfiguracionRRHH

        config = ConfiguracionRRHH.get_solo()

    base = max(ZERO, Decimal(str(base_periodo or 0)))
    tasa = Decimal(str(config.infop_tasa_patronal or 0)) / Decimal("100.00")
    return _d2(base * tasa)


def calcular_isr_mensual(
    ingreso_mensual_gravable: Decimal,
    ihss_laboral_mensual: Decimal = ZERO,
    rap_laboral_mensual: Decimal = ZERO,
    config=None,
) -> dict:
    """Calcula retención mensual de ISR según tabla progresiva anual configurable (SAR Honduras)."""
    if config is None:
        from .models import ConfiguracionRRHH

        config = ConfiguracionRRHH.get_solo()

    ingreso_mensual = max(ZERO, Decimal(str(ingreso_mensual_gravable or 0)))
    ingreso_anual = ingreso_mensual * Decimal("12")
    gastos_medicos = Decimal(str(config.isr_gastos_medicos_anual or 0))
    ihss_rap_anual = (Decimal(str(ihss_laboral_mensual or 0)) + Decimal(str(rap_laboral_mensual or 0))) * Decimal("12")
    deducciones_anuales = gastos_medicos + ihss_rap_anual
    renta_neta = max(ZERO, ingreso_anual - deducciones_anuales)

    tabla = getattr(config, "isr_tabla_progresiva", None) or []
    isr_anual = ZERO
    for tramo in tabla:
        desde = Decimal(str(tramo.get("desde") or 0))
        hasta_raw = tramo.get("hasta")
        hasta = Decimal(str(hasta_raw)) if hasta_raw not in (None, "", "null") else None
        tasa = Decimal(str(tramo.get("tasa") or 0)) / Decimal("100.00")
        if renta_neta > desde:
            tope_tramo = min(renta_neta, hasta) if hasta is not None else renta_neta
            base_tramo = max(ZERO, tope_tramo - desde)
            isr_anual += base_tramo * tasa

    isr_anual = _d2(isr_anual)
    isr_mensual = _d2(isr_anual / Decimal("12"))
    return {
        "ingreso_anual": _d2(ingreso_anual),
        "deducciones_anuales": _d2(deducciones_anuales),
        "renta_neta_gravable": _d2(renta_neta),
        "isr_anual": isr_anual,
        "isr_mensual": isr_mensual,
    }


def calcular_prestacion_anual(
    sueldo_base: Decimal,
    fecha_ingreso: date,
    tipo: str,
    anio: int,
    fecha_corte: date | None = None,
) -> dict:
    """Calcula Aguinaldo (13vo: 01-Ene a 31-Dic) o Décimo Cuarto Mes (14vo: 01-Jul a 30-Jun) proporcional."""
    if tipo == "aguinaldo":
        periodo_inicio = date(anio, 1, 1)
        periodo_fin = date(anio, 12, 31)
    elif tipo == "decimocuarto":
        periodo_inicio = date(anio - 1, 7, 1)
        periodo_fin = date(anio, 6, 30)
    else:
        raise ValueError("Tipo de prestación inválido; use 'aguinaldo' o 'decimocuarto'.")

    fin_efectivo = min(periodo_fin, fecha_corte) if fecha_corte else periodo_fin
    sueldo = max(ZERO, _d2(sueldo_base))

    if fecha_ingreso > fin_efectivo or sueldo <= ZERO:
        return {
            "periodo_inicio": periodo_inicio,
            "periodo_fin": periodo_fin,
            "fecha_corte": fin_efectivo,
            "dias_trabajados": 0,
            "monto": ZERO,
            "completo": False,
        }

    if fecha_ingreso <= periodo_inicio and fin_efectivo >= periodo_fin:
        dias = 360
        monto = sueldo
        completo = True
    else:
        inicio_efectivo = max(fecha_ingreso, periodo_inicio)
        dias_calendario = (fin_efectivo - inicio_efectivo).days + 1
        dias = min(360, max(0, dias_calendario))
        monto = _d2(sueldo * Decimal(dias) / Decimal("360"))
        completo = dias >= 360

    return {
        "periodo_inicio": periodo_inicio,
        "periodo_fin": periodo_fin,
        "fecha_corte": fin_efectivo,
        "dias_trabajados": dias,
        "monto": monto,
        "completo": completo,
    }


def calcular_preview_planilla(
    tipo: str,
    fecha_inicio: date,
    fecha_fin: date,
    empleados_ids: list[int] | None = None,
) -> dict:
    """Calcula el detalle completo de una planilla sin persistir en BD."""
    from .models import ConfiguracionRRHH, Empleado, NovedadPlanilla, TipoNovedad, TipoPlanilla

    config = ConfiguracionRRHH.get_solo()
    qs = Empleado.objects.filter(activo=True).order_by("nombre_completo")
    if empleados_ids:
        qs = qs.filter(id__in=empleados_ids)
    empleados = list(qs)

    es_prestacion = tipo in (TipoPlanilla.AGUINALDO, TipoPlanilla.DECIMOCUARTO)
    factor_periodo = Decimal("0.50") if tipo == TipoPlanilla.QUINCENAL else Decimal("1.00")
    dias_base = 15 if tipo == TipoPlanilla.QUINCENAL else 30

    novedades_por_emp: dict[int, list] = {}
    novedades_ids: list[int] = []
    if not es_prestacion:
        novs = (
            NovedadPlanilla.objects.filter(
                empleado__in=empleados,
                planilla__isnull=True,
                fecha__gte=fecha_inicio,
                fecha__lte=fecha_fin,
            )
            .select_related("empleado")
            .order_by("fecha", "id")
        )
        for n in novs:
            novedades_por_emp.setdefault(n.empleado_id, []).append(n)
            novedades_ids.append(n.id)

    detalles = []
    totales = {
        "total_sueldo_base": ZERO,
        "total_horas_extra": ZERO,
        "total_bonos_comisiones": ZERO,
        "total_ingresos_brutos": ZERO,
        "total_ihss_laboral": ZERO,
        "total_rap_laboral": ZERO,
        "total_isr": ZERO,
        "total_prestamos": ZERO,
        "total_ausencias": ZERO,
        "total_deducciones": ZERO,
        "total_neto_pagar": ZERO,
        "total_ihss_patronal": ZERO,
        "total_rap_patronal": ZERO,
        "total_infop_patronal": ZERO,
        "total_aportes_patronales": ZERO,
    }

    for emp in empleados:
        sueldo_mensual = _d2(emp.sueldo_base)
        if es_prestacion:
            prest = calcular_prestacion_anual(
                sueldo_base=sueldo_mensual,
                fecha_ingreso=emp.fecha_ingreso,
                tipo=tipo,
                anio=fecha_fin.year,
                fecha_corte=fecha_fin,
            )
            sueldo_periodo = prest["monto"]
            dias_trabajados = prest["dias_trabajados"]
            he_diurna_hrs = ZERO
            he_mixta_hrs = ZERO
            he_nocturna_hrs = ZERO
            he_monto = ZERO
            comisiones = ZERO
            bonos = ZERO
            total_ingresos = sueldo_periodo
            ihss_lab = ZERO
            ihss_pat = ZERO
            rap_lab = ZERO
            rap_pat = ZERO
            infop_pat = ZERO
            isr_ret = ZERO
            prestamos = ZERO
            ausencias = ZERO
            total_ded = ZERO
            neto = sueldo_periodo
            total_pat = ZERO
            notas = f"Proporcional {dias_trabajados}/360 días ({prest['periodo_inicio']} a {prest['fecha_corte']})"
        else:
            dias_trabajados = dias_base
            sueldo_periodo = _d2(sueldo_mensual * factor_periodo)
            he_diurna_hrs = ZERO
            he_mixta_hrs = ZERO
            he_nocturna_hrs = ZERO
            he_monto = ZERO
            comisiones = ZERO
            bonos = ZERO
            prestamos = ZERO
            ausencias = ZERO

            for n in novedades_por_emp.get(emp.id, []):
                if n.tipo == TipoNovedad.HORAS_EXTRA_DIURNA:
                    he_diurna_hrs += _d2(n.cantidad_horas)
                    he_monto += _d2(n.monto)
                elif n.tipo == TipoNovedad.HORAS_EXTRA_MIXTA:
                    he_mixta_hrs += _d2(n.cantidad_horas)
                    he_monto += _d2(n.monto)
                elif n.tipo == TipoNovedad.HORAS_EXTRA_NOCTURNA:
                    he_nocturna_hrs += _d2(n.cantidad_horas)
                    he_monto += _d2(n.monto)
                elif n.tipo == TipoNovedad.COMISION:
                    comisiones += _d2(n.monto)
                elif n.tipo == TipoNovedad.BONO:
                    bonos += _d2(n.monto)
                elif n.tipo == TipoNovedad.DEDUCCION_PRESTAMO:
                    prestamos += _d2(n.monto)
                elif n.tipo == TipoNovedad.AUSENCIA:
                    ausencias += _d2(n.monto)

            ausencias = min(ausencias, sueldo_periodo)
            total_ingresos = _d2(sueldo_periodo + he_monto + comisiones + bonos)

            ihss = calcular_ihss(sueldo_mensual, config, factor_periodo)
            rap = calcular_rap(sueldo_mensual, config, factor_periodo)
            ihss_lab = ihss["laboral"]
            ihss_pat = ihss["patronal"]
            rap_lab = rap["laboral"]
            rap_pat = rap["patronal"]

            base_infop = max(ZERO, total_ingresos - ausencias)
            infop_pat = calcular_infop(base_infop, config)

            # ISR proyectado sobre sueldo mensual neto de ausencias + extras del período
            base_mensual_sin_extras = max(ZERO, (sueldo_periodo - ausencias) / factor_periodo)
            extras_periodo = he_monto + comisiones + bonos
            isr_base = calcular_isr_mensual(
                base_mensual_sin_extras,
                ihss["laboral_mensual"],
                rap["laboral_mensual"],
                config,
            )["isr_mensual"]
            isr_con_extras = calcular_isr_mensual(
                base_mensual_sin_extras + extras_periodo,
                ihss["laboral_mensual"],
                rap["laboral_mensual"],
                config,
            )["isr_mensual"]
            isr_ret = _d2(isr_base * factor_periodo + max(ZERO, isr_con_extras - isr_base))

            disponible_para_prestamo = max(ZERO, total_ingresos - (ihss_lab + rap_lab + isr_ret + ausencias))
            prestamos = min(prestamos, disponible_para_prestamo)

            total_ded = _d2(ihss_lab + rap_lab + isr_ret + prestamos + ausencias)
            neto = _d2(total_ingresos - total_ded)
            total_pat = _d2(ihss_pat + rap_pat + infop_pat)
            notas = ""

        detalles.append(
            {
                "empleado_id": emp.id,
                "empleado_nombre": emp.nombre_completo,
                "empleado_identidad": emp.identidad,
                "empleado_puesto": emp.puesto,
                "fecha_ingreso": emp.fecha_ingreso.isoformat(),
                "dias_trabajados": dias_trabajados,
                "sueldo_base_mensual": sueldo_mensual,
                "sueldo_periodo": sueldo_periodo,
                "horas_extra_diurna_horas": _d2(he_diurna_hrs),
                "horas_extra_mixta_horas": _d2(he_mixta_hrs),
                "horas_extra_nocturna_horas": _d2(he_nocturna_hrs),
                "horas_extra_monto": _d2(he_monto),
                "comisiones": _d2(comisiones),
                "bonos": _d2(bonos),
                "total_ingresos": total_ingresos,
                "ihss_laboral": ihss_lab,
                "rap_laboral": rap_lab,
                "isr_retenido": isr_ret,
                "deduccion_prestamos": _d2(prestamos),
                "deduccion_ausencias": _d2(ausencias),
                "total_deducciones": total_ded,
                "neto_pagar": neto,
                "ihss_patronal": ihss_pat,
                "rap_patronal": rap_pat,
                "infop_patronal": infop_pat,
                "total_aportes_patronales": total_pat,
                "notas": notas,
            }
        )

        totales["total_sueldo_base"] += sueldo_periodo
        totales["total_horas_extra"] += _d2(he_monto)
        totales["total_bonos_comisiones"] += _d2(comisiones + bonos)
        totales["total_ingresos_brutos"] += total_ingresos
        totales["total_ihss_laboral"] += ihss_lab
        totales["total_rap_laboral"] += rap_lab
        totales["total_isr"] += isr_ret
        totales["total_prestamos"] += _d2(prestamos)
        totales["total_ausencias"] += _d2(ausencias)
        totales["total_deducciones"] += total_ded
        totales["total_neto_pagar"] += neto
        totales["total_ihss_patronal"] += ihss_pat
        totales["total_rap_patronal"] += rap_pat
        totales["total_infop_patronal"] += infop_pat
        totales["total_aportes_patronales"] += total_pat

    return {
        "tipo": tipo,
        "fecha_inicio": fecha_inicio.isoformat(),
        "fecha_fin": fecha_fin.isoformat(),
        "empleados_count": len(detalles),
        "novedades_incluidas_ids": novedades_ids,
        "totales": {k: _d2(v) for k, v in totales.items()},
        "detalles": detalles,
    }


def generar_planilla(
    tipo: str,
    fecha_inicio: date,
    fecha_fin: date,
    usuario=None,
    descripcion: str = "",
    empleados_ids: list[int] | None = None,
):
    """Genera y persiste una Planilla en borrador con su detalle por empleado y enlaza novedades."""
    from django.db import transaction

    from .models import EstadoPlanilla, NovedadPlanilla, Planilla, PlanillaDetalle

    preview = calcular_preview_planilla(tipo, fecha_inicio, fecha_fin, empleados_ids=empleados_ids)
    if not preview["detalles"]:
        raise ValueError("No hay empleados activos para generar la planilla.")

    tot = preview["totales"]
    with transaction.atomic():
        planilla = Planilla.objects.create(
            tipo=tipo,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            descripcion=(descripcion or "").strip()[:200],
            estado=EstadoPlanilla.BORRADOR,
            total_sueldo_base=tot["total_sueldo_base"],
            total_horas_extra=tot["total_horas_extra"],
            total_bonos_comisiones=tot["total_bonos_comisiones"],
            total_ingresos_brutos=tot["total_ingresos_brutos"],
            total_ihss_laboral=tot["total_ihss_laboral"],
            total_rap_laboral=tot["total_rap_laboral"],
            total_isr=tot["total_isr"],
            total_prestamos=tot["total_prestamos"],
            total_ausencias=tot["total_ausencias"],
            total_deducciones=tot["total_deducciones"],
            total_neto_pagar=tot["total_neto_pagar"],
            total_ihss_patronal=tot["total_ihss_patronal"],
            total_rap_patronal=tot["total_rap_patronal"],
            total_infop_patronal=tot["total_infop_patronal"],
            total_aportes_patronales=tot["total_aportes_patronales"],
            creado_por=usuario if getattr(usuario, "is_authenticated", False) else None,
        )

        PlanillaDetalle.objects.bulk_create(
            [
                PlanillaDetalle(
                    planilla=planilla,
                    empleado_id=d["empleado_id"],
                    dias_trabajados=d["dias_trabajados"],
                    sueldo_base_mensual=d["sueldo_base_mensual"],
                    sueldo_periodo=d["sueldo_periodo"],
                    horas_extra_diurna_horas=d["horas_extra_diurna_horas"],
                    horas_extra_mixta_horas=d["horas_extra_mixta_horas"],
                    horas_extra_nocturna_horas=d["horas_extra_nocturna_horas"],
                    horas_extra_monto=d["horas_extra_monto"],
                    comisiones=d["comisiones"],
                    bonos=d["bonos"],
                    total_ingresos=d["total_ingresos"],
                    ihss_laboral=d["ihss_laboral"],
                    rap_laboral=d["rap_laboral"],
                    isr_retenido=d["isr_retenido"],
                    deduccion_prestamos=d["deduccion_prestamos"],
                    deduccion_ausencias=d["deduccion_ausencias"],
                    total_deducciones=d["total_deducciones"],
                    neto_pagar=d["neto_pagar"],
                    ihss_patronal=d["ihss_patronal"],
                    rap_patronal=d["rap_patronal"],
                    infop_patronal=d["infop_patronal"],
                    total_aportes_patronales=d["total_aportes_patronales"],
                    notas=d["notas"],
                )
                for d in preview["detalles"]
            ]
        )

        nov_ids = preview["novedades_incluidas_ids"]
        if nov_ids:
            NovedadPlanilla.objects.filter(id__in=nov_ids, planilla__isnull=True).update(planilla=planilla)

    return planilla
