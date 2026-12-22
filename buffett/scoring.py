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
from .sectors import (CYCLICAL, FINANCIAL_SCENARIOS, GENERAL, KIND_LABELS, UTILITY_SCENARIOS, classify, cycle_metrics,
                      financial_metrics, homebuilder_metrics, implied_roe, reit_metrics, roe_range, utility_metrics)
from .valuation import implied_growth, intrinsic_range, margin_of_safety, sensitivity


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


# Subir al cambiar pesos, umbrales o métodos: el historial avisa de que un cambio de
# veredicto puede deberse al método y no a la empresa.
METHOD_VERSION = 7
MIN_VALUATION = 45  # por debajo, el precio ya no es «justo»: esperar


def hidden_debt(latest: dict) -> bool:
    """Hay indicios de deuda (vencimientos, emisiones o intereses) pero no su saldo."""
    if latest.get("totalDebt") is not None:
        return False
    return (abs(latest.get("debtEvidence") or 0) > 0.01 * (latest.get("assets") or float("inf"))
            or abs(latest.get("interestExpense") or 0) > max(0.01 * abs(latest.get("ebit") or 0), 1e6))


def data_quality(metrics: dict, shares, per_share_unreliable: bool, kind: str,
                 special: dict | None = None) -> dict:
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
    if kind in ("bank", "insurer", "utility") and (special or {}).get("roeCommonMedian5") is None:
        critical.append("sin ROE calculable")
    if kind == "reit" and (special or {}).get("ffo") is None:
        critical.append("sin FFO (falta la amortización)")
    elif kind == "reit" and not special["gainsTagged"]:
        minor.append("plusvalías por ventas no etiquetadas: el FFO puede estar inflado")
    if kind in CYCLICAL and not special:
        minor.append("menos de 7 años de datos: no se puede normalizar por el ciclo")
    if kind in GENERAL:
        if latest.get("fcf") is None:
            critical.append("sin capex (no hay FCF ni owner earnings)" if latest.get("ocf") is not None
                            else "sin flujo de caja operativo")
        if latest.get("ebit") is None:
            critical.append("sin resultado operativo")
        elif latest.get("ebitDerived"):
            minor.append("EBIT estimado (antes de impuestos + intereses)")
        if latest.get("ebit") is not None and latest.get("ebitda") is None:
            minor.append("sin amortización: deuda/EBITDA no calculable")
        if latest.get("totalDebt") is None:
            if hidden_debt(latest):
                critical.append("tiene deuda, pero la SEC no da el saldo: revísala en el 10-K")
            else:
                minor.append("deuda no etiquetada (sin indicios de que la tenga)")
        if latest.get("interestExpense") is None:
            minor.append("sin gasto por intereses")
    if kind == "utility":
        if latest.get("ebitda") is None:
            minor.append("sin EBITDA del último ejercicio")
        if latest.get("totalDebt") is None:
            minor.append("deuda no etiquetada")
    if latest.get("debtIsPartial") and kind not in ("bank", "insurer"):
        minor.append("deuda parcial: solo hay cifra de una clase de deuda")
    if latest.get("sbc") is None:
        minor.append("sin retribución en acciones (se asume 0)")
    notes = metrics.get("notes") or {}  # avisos de emisores extranjeros (engine.py)
    critical += notes.get("critical", [])
    minor += notes.get("minor", [])
    return {"level": "baja" if critical else "media" if minor else "alta",
            "critical": critical, "minor": minor}


def score_company(metrics: dict, price, sector: str | None = None, split_factor: float = 1.0,
                  kind: str | None = None) -> dict:
    """split_factor: splits posteriores al último informe de la SEC (el precio ya los refleja)."""
    agg = metrics["agg"]
    latest = agg.get("latest") or {}
    kind = kind or classify(sector=sector)
    is_financial = kind in ("bank", "insurer")
    special = (financial_metrics(metrics, split_factor) if is_financial
               else reit_metrics(metrics, split_factor) if kind == "reit"
               else utility_metrics(metrics, split_factor) if kind == "utility"
               else homebuilder_metrics(metrics, split_factor) or {} if kind == "homebuilder"
               else cycle_metrics(metrics) or {} if kind == "cyclical" else {})
    cycle = special if kind in CYCLICAL else {}
    builder = special if kind == "homebuilder" else {}
    if cycle:
        agg = {**agg, **cycle["agg"]}  # a partir de aquí, los agregados «5» son de 10 años
    span = "10 años" if cycle else "5 años"

    # ---------- Calidad / foso ----------
    roic_s = scale(agg.get("roicMedian5"), [(-0.05, 0), (0.03, 15), (0.08, 40), (0.12, 65), (0.18, 85), (0.25, 100)])
    roe_s = scale(agg.get("roeMedian5"), [(-0.05, 0), (0.03, 15), (0.08, 38), (0.13, 62), (0.20, 85), (0.30, 100)])
    gm_s = scale(agg.get("grossMarginMedian5"), [(0, 5), (0.20, 30), (0.35, 55), (0.50, 75), (0.65, 92), (0.80, 100)])
    om_s = scale(agg.get("operatingMarginMedian5"), [(-0.05, 0), (0.02, 20), (0.08, 45), (0.15, 70), (0.22, 88), (0.30, 100)])
    quality, qw = _wavg([(roic_s, 3), (roe_s, 2), (gm_s, 1.5), (om_s, 2)])
    if is_financial:
        roe_s = scale(special["roeCommonMedian5"], [(0, 0), (0.05, 20), (0.08, 40), (0.11, 60), (0.15, 80), (0.20, 95), (0.25, 100)])
        roa_s = scale(special["roaMedian5"], [(0, 0), (0.005, 35), (0.010, 65), (0.013, 80), (0.02, 100)]) if kind == "bank" else None
        nm_s = scale(agg.get("netMarginMedian5"), [(0, 0), (0.04, 35), (0.08, 60), (0.13, 80), (0.20, 100)]) if kind == "insurer" else None
        quality, qw = _wavg([(roe_s, 3), (roa_s, 1), (nm_s, 1)])
    elif kind == "reit":
        quality, qw = _wavg([
            (scale(special["ffoToAssetsMedian5"], [(0, 0), (0.02, 20), (0.04, 45), (0.06, 70), (0.08, 88), (0.10, 100)]), 3),
            (scale(special["ffoMarginMedian5"], [(0, 0), (0.15, 25), (0.30, 55), (0.45, 80), (0.60, 100)]), 2)])
    elif kind == "utility":
        # Un ROE del 9-11 % es lo que suele autorizar el regulador: bueno, pero con techo.
        quality, qw = _wavg([
            (scale(special["roeCommonMedian5"], [(0.03, 0), (0.06, 25), (0.08, 45), (0.095, 60), (0.11, 75), (0.13, 90), (0.15, 100)]), 3),
            (scale(agg.get("operatingMarginMedian5"), [(0.05, 0), (0.12, 35), (0.20, 65), (0.28, 88), (0.35, 100)]), 1)])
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
    if cycle:
        worst_s = scale(cycle["worstNetMargin"], [(-0.20, 0), (-0.05, 25), (0, 50), (0.05, 80), (0.10, 100)])
        if builder:
            # El FCF baja al comprar suelo: pesa menos que el peor año de toda la historia.
            worst_s = scale(builder["worstRoe"], [(-0.50, 0), (-0.20, 20), (0, 55), (0.08, 80), (0.15, 100)])
        consistency, _ = _wavg([(fcf_pos, 3), (conv_s, 2), (ni_pos, 2), (worst_s, 4 if builder else 2)])
    if is_financial:
        std_s = scale(special["roeStd5"], [(0, 100), (0.02, 85), (0.04, 60), (0.08, 30), (0.15, 5)])
        bv_up = scale(special["bvpsUpRatio5"], [(0, 5), (0.4, 35), (0.6, 60), (0.8, 85), (1.0, 100)])
        consistency, _ = _wavg([(ni_pos, 3), (std_s, 2), (bv_up, 2), (rev_pos, 1)])
    elif kind == "utility":
        # Los ingresos suben y bajan con el coste del combustible, que se traslada: no puntúan.
        std_s = scale(special["roeStd5"], [(0, 100), (0.01, 88), (0.02, 70), (0.04, 40), (0.08, 10), (0.12, 0)])
        bv_up = scale(special["bvpsUpRatio5"], [(0, 5), (0.4, 35), (0.6, 60), (0.8, 85), (1.0, 100)])
        consistency, _ = _wavg([(ni_pos, 3), (std_s, 3), (bv_up, 2)])
    elif kind == "reit":
        ffo_pos = scale(special["ffoPositiveRatio5"], [(0, 0), (0.6, 40), (0.8, 70), (1.0, 100)])
        ffo_up = scale(special["ffoPerShareUpRatio5"], [(0, 5), (0.4, 35), (0.6, 60), (0.8, 85), (1.0, 100)])
        consistency, _ = _wavg([(ffo_pos, 3), (ffo_up, 2.5), (rev_pos, 1.5)])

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
        # La deuda es la materia prima de un banco: solo se mira el colchón de capital.
        points = ([(0.03, 0), (0.05, 20), (0.07, 45), (0.09, 65), (0.12, 85), (0.16, 100)] if kind == "bank"
                  else [(0.03, 5), (0.06, 30), (0.10, 50), (0.20, 75), (0.35, 100)])
        balance = scale(special["equityToAssets"], points)
    elif kind == "reit":
        balance, _ = _wavg([
            (scale(dte, [(3, 100), (5, 82), (6, 65), (7.5, 40), (10, 10), (12, 0)]), 3),
            (scale(agg.get("interestCoverageMedian5"), [(0, 0), (1, 20), (1.5, 45), (2.5, 72), (4, 100)]), 2),
            (scale(special["debtToAssets"], [(0.15, 100), (0.30, 80), (0.45, 55), (0.60, 25), (0.80, 0)]), 1.5)])
    elif kind == "utility":
        balance, _ = _wavg([
            (scale(dte, [(3, 100), (4, 85), (5, 68), (6, 45), (7, 22), (9, 0)]), 3),
            (scale(agg.get("interestCoverageMedian5"), [(1, 0), (1.5, 15), (2, 38), (2.5, 58), (3.5, 82), (5, 100)]), 2),
            (scale(special["debtToCapital"], [(0.40, 100), (0.50, 80), (0.60, 52), (0.70, 20), (0.80, 0)]), 1.5)])
    else:
        balance, _ = _wavg([(lev_s, 3), (cov_s, 2), (deq_s, 1.5)])

    if kind in GENERAL and hidden_debt(latest) and latest.get("interestExpense") is None:
        balance = None  # ni saldo ni intereses actuales: una cobertura antigua no prueba nada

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
    if is_financial:
        rng = roe_range(special["bookValuePerShare"], special["roeCommonMedian5"])
    elif kind == "utility":
        rng = roe_range(special["bookValuePerShare"], special["roeCommonMedian5"], UTILITY_SCENARIOS)
    elif kind == "reit":
        rng = {"valid": False, "method": "ffo", "reason": "los REIT se valoran aquí por P/FFO, no por DCF"}
    else:
        rng = intrinsic_range([p for p in agg.get("ownerEarningsSeries") or [] if p[0] >= since], shares, agg.get("revenueCagr5"),
                              cycle.get("ownerEarningsNormal"), 0.03 if kind in CYCLICAL else 0.07)
    mos_low = margin_of_safety(price, rng.get("low")) if rng and rng.get("valid") else None
    mos_base = margin_of_safety(price, rng.get("base")) if rng and rng.get("valid") else None
    per_share_unreliable = False

    fcf_yield = None
    if kind in GENERAL and price and shares and agg.get("fcfSeries"):
        f = [v for y, v in agg["fcfSeries"] if v is not None and y >= since]
        if f:
            fcf_norm = sum(f[-3:]) / len(f[-3:])
            if cycle.get("fcfNormal") is not None:
                fcf_norm = min(fcf_norm, cycle["fcfNormal"])
            fcf_yield = (fcf_norm / shares) / price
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
        if ni_norm is not None and cycle.get("netIncomeNormal") is not None:
            ni_norm = min(ni_norm, cycle["netIncomeNormal"])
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
    mos_points = [(-0.6, 0), (-0.3, 12), (-0.1, 30), (0, 48), (0.2, 72), (0.4, 90), (0.6, 100)]
    mos_s = scale(mos_low, mos_points) \
        if mos_low is not None else None
    if rng and rng.get("normalizedOE") is not None and rng["normalizedOE"] <= 0 and price and not per_share_unreliable:
        mos_s = 0.0
    p_ffo = pb = None
    if is_financial or kind == "utility":
        if rng and not rng.get("valid") and not per_share_unreliable:
            mos_s = 0.0
        if price and special["bookValuePerShare"] and not per_share_unreliable:
            pb = price / special["bookValuePerShare"]
        valuation, _ = _wavg([(mos_s, 3), (pe_s, 3)])
    elif kind == "reit":
        if price and shares and special["ffo"] is not None and not per_share_unreliable:
            p_ffo = price * shares / special["ffo"] if special["ffo"] > 0 else None
            valuation = scale(p_ffo, [(8, 100), (12, 80), (15, 62), (18, 45), (22, 28), (30, 8), (38, 0)]) if p_ffo else 0.0
        else:
            valuation = None
    else:
        book_s = None
        if builder and price and builder["bookValuePerShare"] and not per_share_unreliable:
            pb = price / builder["bookValuePerShare"]
            book = builder["bookRange"] or {}
            book_s = scale(margin_of_safety(price, book["base"]), mos_points) if book.get("valid") else 0.0 if book else None
        valuation, _ = _wavg([(mos_s, 3), (fy_s, 2), (pe_s, 2), (book_s, 3)])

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
    per_share_growth = [(-0.05, 0), (0, 30), (0.03, 52), (0.06, 70), (0.10, 88), (0.15, 100)]
    if is_financial:
        growth, _ = _wavg([(scale(special["bvpsCagr5"], per_share_growth), 2), (g_ni_s, 1.5)])
    elif kind == "utility":
        growth, _ = _wavg([(scale(special["epsCagr"], per_share_growth), 2), (scale(special["bvpsCagr5"], per_share_growth), 1.5)])
        payout_s = scale(special["payoutMedian5"], [(0.45, 100), (0.60, 90), (0.75, 68), (0.90, 35), (1.10, 0)])
        management, _ = _wavg([(payout_s, 2), (dil_s, 1.5), (sbc_s, 0.5)])
    elif kind == "reit":
        # Un REIT crece emitiendo acciones: solo cuenta el FFO por acción.
        growth = scale(special["ffoPerShareCagr5"], per_share_growth)
        payout_s = scale(special["payoutFfoMedian5"], [(0.5, 100), (0.7, 85), (0.85, 60), (1.0, 30), (1.2, 0)])
        management, _ = _wavg([(payout_s, 2), (sbc_s, 1)])

    subs = {
        "calidadMoat": quality, "consistenciaOwner": consistency, "balance": balance,
        "valoracion": valuation, "gestion": management, "crecimiento": growth,
    }
    weights = {"calidadMoat": 0.25, "consistenciaOwner": 0.20, "balance": 0.15,
               "valoracion": 0.20, "gestion": 0.10, "crecimiento": 0.10}
    total_w = sum(weights[k] for k, v in subs.items() if v is not None)
    total = (sum(subs[k] * weights[k] for k in subs if subs[k] is not None) / total_w) if total_w else None
    total = _clamp_score(total) if total is not None else None

    quality_info = data_quality(metrics, shares, per_share_unreliable, kind, special)

    # ---------- Riesgos de pérdida permanente ----------
    risks = []
    if quality_info["critical"]:
        risks.append("Datos incompletos: " + "; ".join(quality_info["critical"]) + ". La puntuación es orientativa.")
    if normalized_loss:
        risks.append("Beneficio normalizado negativo.")
    if cycle.get("phase") == "alta":
        risks.append(f"Parte alta del ciclo: margen operativo {cycle['operatingMarginNow'] * 100:.0f} % frente a "
                     f"{cycle['operatingMarginMid'] * 100:.0f} % de mediana en {cycle['years']} años. El P/E con el beneficio actual engaña.")
    elif cycle.get("phase") == "baja":
        risks.append(f"Parte baja del ciclo: margen operativo {cycle['operatingMarginNow'] * 100:.0f} % frente a "
                     f"{cycle['operatingMarginMid'] * 100:.0f} % de mediana. ¿Valle pasajero o deterioro permanente?")
    if builder:
        if (builder["worstRoe"] or 0) < 0:
            risks.append(f"Su ROE cayó al {builder['worstRoe'] * 100:.0f} % en {builder['worstRoeYear']}: "
                         "una crisis inmobiliaria destruye valor contable, no solo beneficio.")
        if not builder["coversBust"]:
            risks.append("Su historial no incluye la crisis de 2008: el peor caso real no se ve aquí.")
    if dte is not None and dte > {"reit": 8, "utility": 7}.get(kind, 5) and not is_financial:
        risks.append(f"Apalancamiento alto: deuda/EBITDA ≈ {dte:.1f}× ({"a mitad de ciclo" if cycle else "mediana 5 años"}).")
    if ebitda_neg_with_debt:
        risks.append("EBITDA mediano negativo con deuda activa: apalancamiento crítico.")
    cov_med = agg.get("interestCoverageMedian5")
    if cov_med is not None and cov_med < 2 and not is_financial:
        risks.append(f"Cobertura de intereses débil ≈ {cov_med:.1f}×.")
    if kind in GENERAL and agg.get("fcfPositiveRatio5") is not None and agg["fcfPositiveRatio5"] < 0.6:
        risks.append(f"El flujo de caja libre no aparece de forma consistente en {span}.")
    if agg.get("netMarginStd5") is not None and agg["netMarginStd5"] > 0.10:
        risks.append("Beneficio volátil: desviación del margen neto elevada.")
    if is_financial:
        risks.append("Sector financiero: la deuda y los derivados exigen un análisis específico (carta 2002).")
        if special["equityToAssets"] is not None and special["equityToAssets"] < (0.06 if kind == "bank" else 0.05):
            risks.append(f"Capital ajustado: patrimonio/activos ≈ {special['equityToAssets'] * 100:.1f} %.")
    if kind == "utility" and (special["payoutMedian5"] or 0) > 1:
        risks.append("Reparte más dividendo que beneficio (mediana 5 años): depende de deuda o ampliaciones.")
    if kind == "reit" and (special["payoutFfoMedian5"] or 0) > 1:
        risks.append("Reparte más dividendo que FFO genera (mediana 5 años).")
    if per_share_unreliable:
        risks.append("Métricas por acción (P/E, FCF yield, rango DCF) no fiables por clases de acciones o unidades XBRL atípicas: se muestran como s/d.")
    if not shares and price:
        risks.append("Sin recuento de acciones fiable en XBRL para los últimos 3 años: valoración por acción s/d.")

    # ---------- Veredicto estilo Buffett ----------
    too_hard = []
    if agg.get("nYears", 0) < 4:
        too_hard.append(f"Solo {agg.get('nYears',0)} años de datos anuales fiables en la SEC.")
    if is_financial:
        too_hard.append("Financiera: se puntúa con ROE y valor contable; la calidad de los créditos o de las reservas no se ve aquí.")
    if agg.get("roicMedian5") is not None and agg["roicMedian5"] < 0 and kind in GENERAL:
        too_hard.append(f"Rentabilidad sobre el capital negativa en mediana de {span}.")
    if not price and not (metrics.get("notes") or {}).get("critical"):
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
    # Métodos aproximados (sin ver créditos, reservas ni inmuebles): nunca «excelente».
    if kind not in GENERAL and bucket == "excelente":
        verdict, bucket = ("Interesante (análisis financiero especial)" if is_financial
                           else "Interesante (análisis de utility regulada)" if kind == "utility"
                           else "Interesante (análisis REIT especial)"), "interesante"
    # En un valle, la mediana de 10 años aún no refleja un posible deterioro permanente.
    if cycle.get("phase") == "baja" and bucket == "excelente":
        verdict, bucket = "Interesante (parte baja del ciclo)", "interesante"

    book = builder.get("bookRange") or {}
    if builder and bucket == "excelente" and not (builder["coversBust"] and pb and book.get("valid") and price <= book["high"]):
        verdict, bucket = "Interesante (cara frente a su valor contable)" if builder["coversBust"] else \
            "Interesante (sin historia de 2008)", "interesante"

    show_dcf = kind in GENERAL and rng and rng.get("valid")
    return {
        "kind": kind, "kindLabel": KIND_LABELS[kind], "sectorMetrics": {k: v for k, v in special.items() if k != "agg"},
        "score": round(total, 1) if total is not None else None,
        "subs": {k: (round(v, 1) if v is not None else None) for k, v in subs.items()},
        "moatProxy": moat, "verdict": verdict, "bucket": bucket,
        "risks": risks, "tooHardReasons": too_hard, "dataQuality": quality_info,
        "valuation": {
            "range": rng, "marginOfSafetyLow": mos_low, "marginOfSafetyBase": mos_base,
            "priceToBook": pb, "priceToFfo": p_ffo,
            "impliedRoe": implied_roe(price, special.get("bookValuePerShare"),
                                      UTILITY_SCENARIOS if kind == "utility" else FINANCIAL_SCENARIOS) if pb else None,
            "impliedGrowth": implied_growth(price, rng["normalizedOE"], shares) if show_dcf else None,
            "sensitivity": sensitivity(rng["normalizedOE"], shares) if show_dcf else None,
            "fcfYieldNorm": fcf_yield, "pe": pe, "sharesUsed": shares,
            "perShareUnreliable": per_share_unreliable,
        },
    }
