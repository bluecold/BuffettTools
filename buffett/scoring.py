"""Puntuación Buffett (0-100) por sub-scores, con mapeo a las cartas.

Checklist (SKILL.md de hft.md / buffett-lens, CC0):
 1 Círculo de competencia        -> veredicto "too hard" si no se entiende / faltan datos
 2 Cómo gana dinero + clientes   -> calidad de márgenes/revenue (proxy cuantitativo)
 3 Foso (carta 2007)             -> ROIC/ROE persistente + márgenes bruto/operativo estables
 4 Capital, deuda sensata        -> balance (Manual del propietario)
 5 Dirección                     -> SBC y dilución como proxies de alineación
 6 Valor intrínseco + margen seguridad -> DCF de owner earnings (rango)
 7 Riesgo de pérdida permanente  -> apalancamiento, cobertura, volatilidad, FCF negativo
 8 Temple: ¿lo tendría 5-10 años cerrado el mercado? -> consistencia 5-10 años

Esto es un SCREENER educativo: puntúa proxies públicos, no sustituye leer el 10-K.
"""
from __future__ import annotations

import statistics as st

from .metrics import normalize_shares
from .valuation import intrinsic_range, margin_of_safety


def _clamp_score(x):
    return max(0.0, min(100.0, float(x)))


def scale(x, points):
    """Interpolación lineal por tramos. points: [(x, score), ...] ascendente en x."""
    if x is None:
        return None
    if x <= points[0][0]:
        return _clamp_score(points[0][1])
    if x >= points[-1][0]:
        return _clamp_score(points[-1][1])
    for (x0, s0), (x1, s1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return _clamp_score(s0)
            return _clamp_score(s0 + (s1 - s0) * (x - x0) / (x1 - x0))
    return _clamp_score(points[-1][1])


def _wavg(pairs):
    """Media ponderada ignorando None; devuelve (valor, peso_usado)."""
    tot, val = 0.0, 0.0
    for score, w in pairs:
        if score is not None:
            val += score * w
            tot += w
    return (val / tot if tot else None), tot


MIN_VALUATION = 45  # por debajo, el precio ya no es «justo»: esperar


def data_quality(metrics: dict, shares, per_share_unreliable: bool, is_financial: bool) -> dict:
    """Huecos en los datos del último ejercicio. «baja» impide el veredicto «excelente»."""
    latest = metrics["agg"].get("latest") or {}
    critical, minor = [], []
    if latest.get("revenue") is None:
        critical.append("sin ingresos")
    if latest.get("netIncome") is None:
        critical.append("sin beneficio neto")
    if not shares:
        critical.append("sin recuento de acciones")
    elif per_share_unreliable:
        critical.append("métricas por acción no fiables")
    annual = latest.get("sharesDiluted") or latest.get("sharesBasic")
    recent = (metrics["agg"].get("sharesLatest") or {}).get("value")
    if annual and recent and not 0.75 < recent / annual < 1.3:
        critical.append(f"las acciones han variado un {(recent / annual - 1) * 100:+.0f} % desde el último "
                        "ejercicio (fusión, conversión…): el beneficio anual no es comparable")
    if not is_financial:
        if latest.get("fcf") is None:
            critical.append("sin capex (no hay FCF ni owner earnings)" if latest.get("ocf") is not None
                            else "sin flujo de caja operativo")
        if latest.get("ebitda") is None:
            critical.append("sin resultado operativo")
        elif latest.get("ebitDerived"):
            minor.append("EBIT estimado (antes de impuestos + intereses)")
        if latest.get("totalDebt") is None:
            minor.append("deuda no etiquetada (puede no tenerla)")
        if latest.get("interestExpense") is None:
            minor.append("sin gasto por intereses")
    if latest.get("sbc") is None:
        minor.append("sin retribución en acciones (se asume 0)")
    return {"level": "baja" if critical else "media" if minor else "alta",
            "critical": critical, "minor": minor}


def score_company(metrics: dict, price, sector: str | None = None, split_factor: float = 1.0) -> dict:
    """split_factor: splits posteriores al último informe de la SEC (el precio ya los refleja)."""
    agg = metrics["agg"]
    latest = agg.get("latest") or {}
    s_low = (sector or "").lower()
    is_financial = any(k in s_low for k in ("financial", "financier", "banc", "insurance", "seguro"))

    # ---------- Calidad / foso ----------
    roic_s = scale(agg.get("roicMedian5"), [(-0.05, 0), (0.03, 15), (0.08, 40), (0.12, 65), (0.18, 85), (0.25, 100)])
    roe_s = scale(agg.get("roeMedian5"), [(-0.05, 0), (0.03, 15), (0.08, 38), (0.13, 62), (0.20, 85), (0.30, 100)])
    gm_s = scale(agg.get("grossMarginMedian5"), [(0, 5), (0.20, 30), (0.35, 55), (0.50, 75), (0.65, 92), (0.80, 100)])
    om_s = scale(agg.get("operatingMarginMedian5"), [(-0.05, 0), (0.02, 20), (0.08, 45), (0.15, 70), (0.22, 88), (0.30, 100)])
    quality, qw = _wavg([(roic_s, 3), (roe_s, 2), (gm_s, 1.5), (om_s, 2)])
    if is_financial:
        # En bancos/aseguradoras el margen bruto y el ROIC industrial no aplican igual.
        quality, qw = _wavg([(roe_s, 3), (om_s, 1)])
    moat = ("ancho (proxy)" if (quality or 0) >= 75 else
            "estrecho (proxy)" if (quality or 0) >= 55 else
            "débil / sin evidencia (proxy)" if quality is not None else "sin datos")

    # ---------- Consistencia / owner earnings ----------
    fcf_pos = scale(agg.get("fcfPositiveRatio5"), [(0, 0), (0.4, 25), (0.6, 50), (0.8, 75), (1.0, 100)])
    conv = agg.get("fcfConversionMedian5")
    conv_s = scale(conv, [(-0.5, 0), (0.2, 25), (0.5, 50), (0.8, 75), (1.0, 90), (1.5, 100)]) if conv is not None else None
    ni_pos = scale(agg.get("niPositiveRatio5"), [(0, 0), (0.4, 25), (0.6, 50), (0.8, 75), (1.0, 100)])
    rev_pos = scale(agg.get("revGrowthPositiveRatio5"), [(0, 5), (0.4, 30), (0.6, 55), (0.8, 80), (1.0, 100)])
    vol_s = scale(agg.get("netMarginStd5"), [(0.0, 100), (0.03, 80), (0.07, 55), (0.12, 30), (0.20, 10)]) \
        if agg.get("netMarginStd5") is not None else None
    consistency, _ = _wavg([(fcf_pos, 3), (conv_s, 2), (ni_pos, 2), (rev_pos, 1.5), (vol_s, 1.5)])

    # ---------- Balance ----------
    dte = agg.get("debtToEbitdaMedian5") if agg.get("debtToEbitdaMedian5") is not None else agg.get("debtToEbitdaLast")
    ebitda_neg_with_debt = (
        not is_financial and dte is None
        and agg.get("ebitdaMedian5") is not None and agg["ebitdaMedian5"] <= 0
        and (latest.get("totalDebt") or 0) > 0
    )
    if ebitda_neg_with_debt:
        lev_s = 0.0
    else:
        lev_s = scale(dte, [(-1, 100), (0.5, 95), (1.5, 82), (2.5, 68), (3.5, 52), (5, 32), (7, 12), (10, 0)]) \
            if dte is not None else None
    cov_s = scale(agg.get("interestCoverageMedian5"), [(0, 0), (1, 15), (2, 40), (4, 65), (6, 82), (10, 100)]) \
        if agg.get("interestCoverageMedian5") is not None else None
    d_eq = agg.get("debtToEquityLast")
    deq_s = scale(d_eq, [(0, 95), (0.5, 80), (1, 62), (2, 40), (4, 15), (8, 0)]) if d_eq is not None else None
    if is_financial:
        # La deuda es la materia prima de un banco: estos ratios industriales
        # no son comparables. No se puntúa balance (None = peso redistribuido)
        # y se marca como "requiere análisis especial".
        balance = None
        balance_note = "Sector financiero: el apalancamiento no se puntúa como industrial; requiere análisis bancario específico."
    else:
        balance, _ = _wavg([(lev_s, 3), (cov_s, 2), (deq_s, 1.5)])
        balance_note = None

    # ---------- Valoración ----------
    shares = ((agg.get("sharesLatest") or {}).get("value")
              or latest.get("sharesDiluted") or latest.get("sharesBasic"))
    # Solo años recientes: un dato de acciones de hace >3 años (p. ej. un DEI
    # antiguo) no representa la estructura actual tras splits/recompras.
    if not shares:
        for r in reversed(metrics["years"][-3:]):
            shares = r.get("sharesDiluted") or r.get("sharesBasic")
            if shares:
                break
    # Normalización: hay emisores que reportan acciones en miles/millones en XBRL
    # (p. ej. McDonald's: 716,4 = 716,4 millones).
    shares = normalize_shares(shares)
    if shares:
        shares *= split_factor
    # Las normalizaciones a 3 años solo admiten ejercicios recientes (margen de un hueco).
    since = (agg.get("lastYear") or 0) - 3
    rng = intrinsic_range([p for p in agg.get("ownerEarningsSeries") or [] if p[0] >= since], shares, agg.get("revenueCagr5"))
    mos_low = margin_of_safety(price, rng.get("low")) if rng and rng.get("valid") else None
    mos_base = margin_of_safety(price, rng.get("base")) if rng and rng.get("valid") else None
    per_share_unreliable = False

    fcf_yield = None
    if price and shares and agg.get("fcfSeries"):
        f = [v for y, v in agg["fcfSeries"] if v is not None and y >= since]
        if f:
            fcf_yield = ((sum(f[-3:]) / len(f[-3:])) / shares) / price
    # Guardas de cordura: clases múltiples de acciones o unidades XBRL raras
    # pueden producir métricas por acción absurdas; mejor s/d que inventar.
    if fcf_yield is not None and abs(fcf_yield) > 1.0:
        fcf_yield = None
        per_share_unreliable = True
    if rng and rng.get("valid") and price and rng.get("low") and rng["low"] / price > 25:
        rng = {**rng, "valid": False, "reason": "Valor por acción no fiable (clases de acciones/unidades XBRL)"}
        per_share_unreliable = True
        mos_low = mos_base = None
    fy_s = scale(fcf_yield, [(-0.05, 0), (0, 10), (0.015, 30), (0.03, 52), (0.05, 72), (0.08, 90), (0.12, 100)]) \
        if fcf_yield is not None else None
    pe = None
    normalized_loss = False
    if price and shares:
        ni_vals = [r.get("netIncome") for r in metrics["years"]
                   if r.get("netIncome") is not None and r["year"] >= since]
        ni_norm = st.median(ni_vals[-3:]) if ni_vals else None
        normalized_loss = ni_norm is not None and ni_norm <= 0
        eps = (ni_norm / shares) if ni_norm else None
        pe = (price / eps) if eps and eps > 0 else None
        if pe is not None and pe < 2:  # un P/E enorme es beneficio casi nulo, no un error
            pe = None
            per_share_unreliable = True
    if per_share_unreliable:
        # Si el recuento de acciones no cuadra, ninguna métrica por acción vale.
        fcf_yield = pe = mos_low = mos_base = fy_s = None
        if rng and rng.get("valid"):
            rng = {**rng, "valid": False, "reason": "Valor por acción no fiable (clases de acciones/unidades XBRL)"}
    # Sin beneficio o sin owner earnings no hay múltiplo ni valor que calcular, pero eso
    # es una mala noticia, no un dato que falte: puntúa 0 en vez de redistribuir el peso.
    pe_s = 0.0 if normalized_loss and not per_share_unreliable else scale(pe, [(5, 100), (10, 88), (15, 72), (20, 55), (28, 35), (40, 15), (60, 0)]) if pe else None
    mos_s = scale(mos_low, [(-0.6, 0), (-0.3, 12), (-0.1, 30), (0, 48), (0.2, 72), (0.4, 90), (0.6, 100)]) \
        if mos_low is not None else None
    if rng and rng.get("normalizedOE") is not None and rng["normalizedOE"] <= 0 and price and not per_share_unreliable:
        mos_s = 0.0
    valuation, _ = _wavg([(mos_s, 3), (fy_s, 2), (pe_s, 2)])

    # ---------- Gestión (proxies) ----------
    sbc_s = scale(agg.get("sbcToRevenueMedian5"), [(0, 100), (0.01, 88), (0.03, 68), (0.06, 42), (0.10, 18), (0.20, 0)]) \
        if agg.get("sbcToRevenueMedian5") is not None else None
    dil_s = scale(agg.get("sharesCagr"), [(-0.06, 100), (-0.02, 92), (0, 78), (0.015, 55), (0.03, 32), (0.06, 8)])
    management, _ = _wavg([(sbc_s, 2), (dil_s, 1.5)])

    # ---------- Crecimiento ----------
    g_rev_s = scale(agg.get("revenueCagr5"), [(-0.05, 0), (0, 30), (0.03, 52), (0.06, 68), (0.10, 85), (0.15, 100)])
    g_ni_s = scale(agg.get("netIncomeCagr5"), [(-0.10, 0), (0, 30), (0.05, 55), (0.10, 75), (0.18, 100)]) \
        if agg.get("netIncomeCagr5") is not None else None
    if agg.get("netIncomeLast") is not None and agg["netIncomeLast"] <= 0:
        g_ni_s = 0.0  # el último ejercicio cerró en pérdidas
    growth, _ = _wavg([(g_rev_s, 2), (g_ni_s, 1.5)])

    subs = {
        "calidadMoat": quality, "consistenciaOwner": consistency, "balance": balance,
        "valoracion": valuation, "gestion": management, "crecimiento": growth,
    }
    weights = {"calidadMoat": 0.25, "consistenciaOwner": 0.20, "balance": 0.15,
               "valoracion": 0.20, "gestion": 0.10, "crecimiento": 0.10}
    total_w = sum(weights[k] for k, v in subs.items() if v is not None)
    total = (sum(subs[k] * weights[k] for k in subs if subs[k] is not None) / total_w) if total_w else None
    total = _clamp_score(total) if total is not None else None

    quality_info = data_quality(metrics, shares, per_share_unreliable, is_financial)

    # ---------- Riesgos de pérdida permanente ----------
    risks = []
    if quality_info["critical"]:
        risks.append("Datos incompletos: " + "; ".join(quality_info["critical"]) + ". La puntuación es orientativa.")
    if normalized_loss:
        risks.append("Beneficio normalizado (mediana de 3 años) negativo.")
    if dte is not None and dte > 5 and not is_financial:
        risks.append(f"Apalancamiento alto: deuda/EBITDA ≈ {dte:.1f}× (mediana 5 años).")
    if ebitda_neg_with_debt:
        risks.append("EBITDA mediano negativo con deuda activa: apalancamiento crítico.")
    cov_med = agg.get("interestCoverageMedian5")
    if cov_med is not None and cov_med < 2 and not is_financial:
        risks.append(f"Cobertura de intereses débil ≈ {cov_med:.1f}×.")
    if agg.get("fcfPositiveRatio5") is not None and agg["fcfPositiveRatio5"] < 0.6:
        risks.append("El flujo de caja libre no aparece de forma consistente en 5 años.")
    if agg.get("netMarginStd5") is not None and agg["netMarginStd5"] > 0.10:
        risks.append("Beneficio volátil: desviación del margen neto elevada.")
    if is_financial:
        risks.append("Sector financiero: la deuda y los derivados exigen un análisis específico (carta 2002).")
    if balance_note:
        risks.append(balance_note)
    if per_share_unreliable:
        risks.append("Métricas por acción (P/E, FCF yield, rango DCF) no fiables por clases de acciones o unidades XBRL atípicas: se muestran como s/d.")
    if not shares and price:
        risks.append("Sin recuento de acciones fiable en XBRL para los últimos 3 años: valoración por acción s/d.")

    # ---------- Veredicto estilo Buffett ----------
    too_hard = []
    if agg.get("nYears", 0) < 4:
        too_hard.append(f"Solo {agg.get('nYears',0)} años de datos anuales fiables en la SEC.")
    if is_financial:
        too_hard.append("Financiera: fuera del método industrial estándar; estudiar con ratios bancarios/aseguradores.")
    if agg.get("roicMedian5") is not None and agg["roicMedian5"] < 0 and not is_financial:
        too_hard.append("Rentabilidad sobre el capital negativa en mediana de 5 años.")
    if not price:
        too_hard.append("Sin precio de mercado disponible: no se puede calcular el margen de seguridad.")

    if too_hard and agg.get("nYears", 0) < 4:
        verdict, bucket = "Demasiado difícil (too hard pile)", "too_hard"
    elif (total is not None and total >= 75 and (quality or 0) >= 60
          and (balance is None or balance >= 50) and (valuation or 0) >= MIN_VALUATION
          and quality_info["level"] != "baja"):
        # «Maravilloso a precio justo» (1989): sin valoración razonable no hay excelente.
        verdict, bucket = "Excelente para seguir de cerca", "excelente"
    elif total is not None and total >= 62 and (quality or 0) >= 50 and (valuation or 0) >= MIN_VALUATION:
        # Un buen negocio caro no es «interesante» todavía: pasa a «esperar mejor precio».
        verdict, bucket = "Interesante para seguir", "interesante"
    elif total is not None and total >= 50:
        verdict, bucket = ("Observar: esperar mejor precio" if (valuation is not None and valuation < MIN_VALUATION)
                           else "Observar / estudiar"), "observar"
    elif total is not None and total >= 38:
        verdict, bucket = "Poco atractivo según Buffett", "poco"
    else:
        verdict, bucket = "Descartar por ahora", "descartar"
    if is_financial and bucket in ("excelente",):
        verdict, bucket = "Interesante (análisis financiero especial)", "interesante"

    return {
        "score": round(total, 1) if total is not None else None,
        "subs": {k: (round(v, 1) if v is not None else None) for k, v in subs.items()},
        "moatProxy": moat, "verdict": verdict, "bucket": bucket,
        "risks": risks, "tooHardReasons": too_hard, "dataQuality": quality_info,
        "valuation": {
            "range": rng, "marginOfSafetyLow": mos_low, "marginOfSafetyBase": mos_base,
            "fcfYieldNorm": fcf_yield, "pe": pe, "sharesUsed": shares,
            "perShareUnreliable": per_share_unreliable,
        },
    }
