"""Indicadores complementarios de Buffett. SOLO informativos: no entran en la nota ni en el veredicto.

Cada uno devuelve {"status", ...cifras, "note"}; status = None significa «no aplica o sin datos»
y `note` explica por qué. Los umbrales son criterio propio, sin validar contra rentabilidades.
"""
from __future__ import annotations

import statistics as st

from .scoring import GENERAL

CYCLICAL = ("cyclical", "homebuilder")
ROE_KINDS = ("bank", "insurer", "utility")
MAINTENANCE_MIN = 0.2   # amortización < 20 % del capex: probablemente está incompleta


def _med(vals):
    vals = [v for v in vals if v is not None]
    return st.median(vals) if vals else None


def _na(note):
    return {"status": None, "note": note}


def moat_trend(years, kind) -> dict:
    """¿El foso se ensancha o se estrecha? (carta 2007): últimos 3 años frente a los 4-7 anteriores."""
    if kind == "reit":
        return _na("No aplica a REIT: la amortización contable distorsiona su rentabilidad.")
    if kind in CYCLICAL:
        return _na("No concluyente en cíclicas: reflejaría el momento del ciclo, no el foso.")
    last = years[-1]["year"] if years else 0
    recent = [r for r in years if r["year"] > last - 3]
    before = [r for r in years if last - 10 < r["year"] <= last - 3]
    # (campo, etiqueta, cambio mínimo absoluto, cambio mínimo relativo)
    fields = [("roe", "ROE", 0.015, 0.12)] if kind in ROE_KINDS else [
        ("roic", "ROIC", 0.02, 0.15), ("operatingMargin", "margen operativo", 0.01, 0.08),
        ("grossMargin", "margen bruto", 0.01, 0.03)]
    items = []
    for field, label, abs_min, rel_min in fields:
        a = [r[field] for r in before if r.get(field) is not None]
        b = [r[field] for r in recent if r.get(field) is not None]
        if len(a) < 4 or len(b) < 2:
            continue
        old, new = st.median(a), st.median(b)
        limit = max(abs_min, rel_min * abs(old))
        items.append({"field": field, "label": label, "before": old, "now": new,
                      "sign": 1 if new - old > limit else -1 if new - old < -limit else 0})
    if not items or (kind not in ROE_KINDS and len(items) < 2):
        return _na("Historial insuficiente para comparar dos periodos.")
    up, down = sum(i["sign"] > 0 for i in items), sum(i["sign"] < 0 for i in items)
    need = 1 if kind in ROE_KINDS else 2
    status = ("mixta" if up and down else "se ensancha" if up >= need
              else "se estrecha" if down >= need else "estable")
    return {"status": status, "items": items,
            "note": "Mediana de los últimos 3 años frente a los anteriores (hasta 10). Una compra grande o una crisis también mueven estas cifras."}


def retained_dollar(years, kind) -> dict:
    """Test del dólar retenido (Owner's Manual), medido en beneficio: no hay precios de hace 10 años."""
    if kind == "reit":
        return _na("No aplica a REIT: reparten casi todo y su beneficio contable no refleja la caja.")
    if kind in CYCLICAL:
        return _na("No concluyente en cíclicas: el resultado depende de los años elegidos.")
    rows = years[-10:]
    if len(rows) < 8 or rows[-1]["year"] - rows[0]["year"] != len(rows) - 1 or any(r.get("netIncome") is None for r in rows):
        return _na("Hacen falta al menos 8 años seguidos de beneficio.")
    # Beneficio típico al principio y al final; lo retenido en medio es lo que debía producir la mejora.
    first, final = _med(r["netIncome"] for r in rows[:3]), _med(r["netIncome"] for r in rows[-3:])
    span = rows[1:-2]
    paid = [r["dividendsPaid"] if r.get("dividendsPaid") is not None else r.get("dividendsOther") for r in rows]
    start = next((i for i, d in enumerate(paid) if d), None)
    if start is not None and any(d is None for d in paid[start:]):
        return _na("Faltan dividendos de algún año: no se puede saber cuánto retuvo.")
    assumed = (["dividendos"] if start is None else []) + (["recompras"] if all(r.get("buybacks") is None for r in rows) else [])
    earned = sum(r["netIncome"] for r in span)
    out = sum(abs(d or 0) for d in paid[1:-2]) + sum(abs(r.get("buybacks") or 0) for r in span)
    retained = earned - out
    base = {"from": rows[0]["year"], "to": rows[-1]["year"], "spanFrom": span[0]["year"], "spanTo": span[-1]["year"], "earned": earned, "distributed": out,
            "retained": retained, "earningsFirst": first, "earningsLast": final}
    note = "Beneficio extra (mediana de 3 años) por cada dólar no repartido en dividendos ni recompras."
    if assumed:
        note += f" No constan {' ni '.join(assumed)}: se suponen 0."
    if earned <= 0:
        return {**base, "status": None, "note": "Perdió dinero en el periodo: no hubo beneficio que retener."}
    if retained < 0.25 * earned:
        return {**base, "status": "reparte casi todo", "note": "Retuvo menos de una cuarta parte de lo ganado: con tan poco, el test no mide nada."}
    ret = (final - first) / retained
    return {**base, "return": ret, "note": note,
            "status": "alto" if ret >= 0.15 else "suficiente" if ret >= 0.09 else "bajo" if ret >= 0 else "negativo"}


def maintenance_earnings(years, kind, market_cap) -> dict:
    """Owner earnings (carta 1986) restando solo la inversión de mantenimiento ≈ min(capex, amortización)."""
    if kind not in GENERAL:
        return _na("No aplica: este negocio no se valora con owner earnings.")
    rows = []
    for r in [r for r in years if r["year"] > years[-1]["year"] - 3]:
        capex, dep = r.get("capex"), r.get("depreciation")
        if r.get("ownerEarnings") is None or capex is None or dep is None:
            continue
        maint = min(capex, dep)
        rows.append((r["ownerEarnings"], r["ownerEarnings"] + capex - maint, capex, dep))
    if len(rows) < 2:
        return _na("Falta la inversión o la amortización.")
    strict, maint_oe, capex, dep = (_med(x[i] for x in rows) for i in range(4))
    if capex > 0 and dep < MAINTENANCE_MIN * capex:
        return _na("La amortización publicada parece incompleta: no sirve para estimar el mantenimiento.")
    growth_share = 1 - min(capex, dep) / capex if capex > 0 else 0.0
    cap = market_cap or None
    return {"status": "invierte para crecer" if growth_share >= 0.25 else "sin diferencia relevante",
            "strict": strict, "maintenance": maint_oe, "growthShare": growth_share,
            "strictYield": strict / cap if cap else None, "maintenanceYield": maint_oe / cap if cap else None,
            "note": "Mantenimiento ≈ amortización, sin pasar de la inversión real. Es una estimación optimista si reponer cuesta "
                    "más que lo amortizado. No se usa en el DCF: sumaría dos veces el crecimiento."}


def buyback_price(years, kind, valuation, closes, shares_cagr, market_cap) -> dict:
    """¿Recompra por debajo del valor? Precio medio del último año frente al rango estimado."""
    rows = [r for r in years if r["year"] > years[-1]["year"] - 5]
    spent = sum(abs(r.get("buybacks") or 0) for r in rows)
    last = abs(years[-1].get("buybacks") or 0)
    base = {"spent5": spent, "spentLast": last, "sharesCagr": shares_cagr}
    if not spent:
        return {**base, **_na("No constan recompras en 5 años.")}
    if not market_cap or last < 0.005 * market_cap:
        return {**base, **_na("Recompras del último año inapreciables (menos del 0,5 % de la capitalización)."
                              if market_cap else "Sin capitalización fiable para comparar.")}
    rng = (valuation or {}).get("range") or {}
    prices = [c for c in closes or [] if c]
    offsets = shares_cagr is not None and shares_cagr > -0.002
    extra = " Además, las acciones no bajan: solo compensan la dilución." if offsets else ""
    if not rng.get("valid") or len(prices) < 20:
        return {**base, "offsetsDilution": offsets, **_na("Sin rango de valor con el que comparar el precio." + extra)}
    avg = sum(prices) / len(prices)
    status = "por encima del valor optimista" if avg > rng["high"] else \
        "entre el valor central y el optimista" if avg > rng["base"] else "por debajo del valor central"
    return {**base, "status": status, "avgPrice": avg, "offsetsDilution": offsets,
            "note": "Compara el precio medio de los últimos 12 meses, no el que pagó la empresa, con un rango prudente." + extra}


def accounting_flags(years, kind) -> dict:
    """Señales de que el beneficio puede ser de peor calidad de lo que parece. Son preguntas para el 10-K, no acusaciones."""
    if kind == "homebuilder":
        return _na("No aplica a constructoras: su caja y su inventario se mueven con la compra de suelo.")
    if kind not in GENERAL:
        return _na("No aplica: el balance de este negocio se lee de otra forma.")
    last = years[-1]["year"]
    recent = [r for r in years if r["year"] > last - 2]
    before = [r for r in years if last - 5 < r["year"] <= last - 2]
    checked, flags = [], []

    def weight(rows, field):
        return [r[field] / r["revenue"] for r in rows if r.get(field) is not None and r.get("revenue")]

    for field, label in (("receivables", "cobros pendientes"), ("inventory", "inventario")):
        a, b = weight(before, field), weight(recent, field)
        if len(a) < 3 or len(b) < 2:
            continue
        checked.append(label)
        old, new = st.mean(a), st.mean(b)
        # Los dos últimos años por encima, no un cierre suelto.
        if new > 1.25 * old and new - old >= 0.015 and min(b) > max(a):
            flags.append({"key": field, "text": f"{label} crecen más que las ventas" if field == "receivables" else f"{label} crece más que las ventas",
                          "before": old, "now": new, "unit": "de los ingresos"})
    five = [r for r in years if r["year"] > last - 5 and r.get("ocf") is not None and r.get("netIncome") is not None]
    if len(five) == 5 and sum(r["netIncome"] for r in five) > 0:
        checked.append("caja frente a beneficio")
        ratio = sum(r["ocf"] for r in five) / sum(r["netIncome"] for r in five)
        if ratio < 0.8:
            flags.append({"key": "cash", "text": "el beneficio no llega a caja", "now": ratio, "unit": "del beneficio de 5 años entró como flujo operativo"})
    end = years[-1]
    roic = _med(r.get("roic") for r in years if r["year"] > last - 5)
    if end.get("goodwill") is not None and end.get("assets") and roic is not None:
        checked.append("fondo de comercio")
        share = end["goodwill"] / end["assets"]
        if share >= 0.30 and roic < 0.08:
            flags.append({"key": "goodwill", "text": "mucho fondo de comercio y poca rentabilidad", "now": share, "roic": roic, "unit": "de los activos"})
    if len(checked) < 2:
        return _na("Faltan datos de cobros, inventario, caja o fondo de comercio.")
    n = len(flags)
    return {"status": f"{n} alerta{'s' if n > 1 else ''}" if n else "sin alertas", "flags": flags, "checked": checked,
            "note": "Revisado: " + ", ".join(checked) + ". Una compra o un cambio de negocio también las activan: la explicación está en el 10-K."}


def compute(metrics, scored, price, closes) -> dict:
    years, agg, kind = metrics["years"], metrics["agg"], scored["kind"]
    if not years:
        return {}
    v = scored["valuation"]
    ok = price and v.get("sharesUsed") and not v.get("perShareUnreliable")
    cap = price * v["sharesUsed"] if ok else None
    return {"moatTrend": moat_trend(years, kind), "retainedDollar": retained_dollar(years, kind),
            "ownerEarnings": maintenance_earnings(years, kind, cap),
            "buybacks": buyback_price(years, kind, v, closes, agg.get("sharesCagr"), cap),
            "accounting": accounting_flags(years, kind)}
