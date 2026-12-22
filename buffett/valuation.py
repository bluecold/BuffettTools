"""Valor intrínseco como RANGO (Manual del propietario de Berkshire).

Descuento de owner earnings a 10 años + valor terminal. Nunca un precio
objetivo: tres escenarios (conservador / central / optimista) y margen de
seguridad contra el precio actual. Principio: «valor es la caja que un
negocio puede entregar durante su vida, descontada» (Owner's Manual).
"""
from __future__ import annotations

import statistics as st


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def dcf_per_share(normalized_oe, shares, growth, discount, terminal_growth, years=10):
    if not normalized_oe or normalized_oe <= 0 or not shares or shares <= 0:
        return None
    pv = 0.0
    oe = float(normalized_oe)
    for t in range(1, years + 1):
        oe *= (1 + growth)
        pv += oe / (1 + discount) ** t
    terminal = oe * (1 + terminal_growth) / max(discount - terminal_growth, 0.005)
    pv += terminal / (1 + discount) ** years
    return pv / shares


def intrinsic_range(oe_series, shares, revenue_cagr, cycle_oe=None, max_growth=0.07):
    """oe_series: lista (año, owner earnings). Devuelve dict de escenarios.

    cycle_oe: owner earnings a mitad de ciclo. Se usa el menor de los dos: ni extrapolar un
    pico ni dar por hecha la recuperación de un valle."""
    vals = [v for _, v in oe_series if v is not None]
    if len(vals) < 3 or not shares:
        return None
    recent = vals[-3:]
    normalized = st.median(recent)
    if cycle_oe is not None:
        normalized = min(normalized, cycle_oe)
    if normalized <= 0:
        return {"normalizedOE": normalized, "low": None, "base": None, "high": None,
                "valid": False, "reason": "Owner earnings normalizados ≤ 0"}
    g_hist = revenue_cagr if revenue_cagr is not None else 0.03
    g_base = _clamp(g_hist, 0.0, max_growth)
    scenarios = {
        "low": (_clamp(g_base * 0.5, 0.0, 0.03), 0.10, 0.020),
        "base": (g_base, 0.09, 0.025),
        "high": (_clamp(g_base * 1.2 + 0.01, 0.0, 0.10), 0.08, 0.030),
    }
    out = {"normalizedOE": normalized, "growthUsed": g_base, "valid": True}
    for name, (g, r, tg) in scenarios.items():
        out[name] = dcf_per_share(normalized, shares, g, r, tg)
        out[name + "Params"] = {"g": g, "discount": r, "terminalGrowth": tg}
    return out


def sensitivity(normalized_oe, shares) -> dict | None:
    """Valor por acción según crecimiento (filas) y tasa de descuento (columnas)."""
    if not normalized_oe or normalized_oe <= 0 or not shares:
        return None
    growths, discounts = [0.0, 0.03, 0.05, 0.07, 0.10], [0.08, 0.09, 0.10, 0.11]
    return {"growth": growths, "discount": discounts, "terminalGrowth": 0.025,
            "values": [[dcf_per_share(normalized_oe, shares, g, r, 0.025) for r in discounts] for g in growths]}


def implied_growth(price, normalized_oe, shares, discount=0.09, terminal_growth=0.025):
    """DCF inverso: crecimiento anual a 10 años que justifica el precio (acotado a −20 % / +40 %)."""
    if not price or not normalized_oe or normalized_oe <= 0 or not shares:
        return None
    lo, hi = -0.20, 0.40
    for _ in range(50):
        mid = (lo + hi) / 2
        if dcf_per_share(normalized_oe, shares, mid, discount, terminal_growth) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def margin_of_safety(price, value):
    if not price or not value or value <= 0:
        return None
    return (value - price) / value
