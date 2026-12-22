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


def intrinsic_range(oe_series, shares, revenue_cagr):
    """oe_series: lista (año, owner earnings). Devuelve dict de escenarios."""
    vals = [v for _, v in oe_series if v is not None]
    if len(vals) < 3 or not shares:
        return None
    recent = vals[-3:]
    normalized = st.median(recent)
    if normalized <= 0:
        return {"normalizedOE": normalized, "low": None, "base": None, "high": None,
                "valid": False, "reason": "Owner earnings normalizados (últimos 3 años) ≤ 0"}
    g_hist = revenue_cagr if revenue_cagr is not None else 0.03
    g_base = _clamp(g_hist, 0.0, 0.07)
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


def margin_of_safety(price, value):
    if not price or not value or value <= 0:
        return None
    return (value - price) / value
