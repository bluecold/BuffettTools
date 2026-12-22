"""Métodos propios para financieras y REIT.

El FCF y la deuda/EBITDA no describen a un banco, una aseguradora o un REIT:
- Banco / aseguradora: ROE, capital (patrimonio/activos), valor contable por acción y
  P/VC justificado por el ROE = (ROE − g) / (r − g).
- REIT: FFO ≈ beneficio + amortización − plusvalías por ventas de inmuebles, y P/FFO.
"""
from __future__ import annotations

import statistics as st

KIND_LABELS = {"industrial": "general", "bank": "banco / crédito / bróker",
               "insurer": "aseguradora / holding", "reit": "REIT inmobiliario"}

# Clasificadas por GICS como gestoras, pero con balance de aseguradora.
KIND_OVERRIDES = {"AMP": "insurer", "APO": "insurer", "KKR": "insurer", "BRK-B": "insurer", "BRK-A": "insurer",
                  "BNY": "bank", "NTRS": "bank", "STT": "bank"}
MAX_ROE = 0.20  # un ROE superior suele deberse a patrimonio reducido por recompras


def classify(ticker: str = "", sector: str | None = "", sub: str | None = "", sic: int | None = None) -> str:
    """industrial | bank | insurer | reit. GICS si se conoce; si no, el código SIC de la SEC."""
    if ticker in KIND_OVERRIDES:
        return KIND_OVERRIDES[ticker]
    sector, sub = (sector or "").lower(), (sub or "").lower()
    if sub:
        if "reit" in sub:
            return "reit"
        if "insurance brokers" in sub:
            return "industrial"
        if "insurance" in sub or "multi-sector holdings" in sub:
            return "insurer"
        if any(k in sub for k in ("diversified banks", "regional banks", "consumer finance",
                                  "investment banking", "mortgage finance")):
            return "bank"
        return "industrial"  # pagos, bolsas, datos, gestoras, servicios inmobiliarios
    if sic:
        if 6000 <= sic <= 6211:
            return "bank"
        if 6300 <= sic < 6411:
            return "insurer"
        return "reit" if sic == 6798 else "industrial"
    if any(k in sector for k in ("insurance", "seguro")):
        return "insurer"
    if any(k in sector for k in ("financial", "financier", "banc")):
        return "bank"
    return "reit" if "real estate" in sector or "reit" in sector else "industrial"


def _median(vals):
    vals = [v for v in vals if v is not None]
    return st.median(vals) if vals else None


def _cagr(points):
    """points: [(año, valor)]; exige al menos 3 años de recorrido y extremos positivos."""
    if len(points) < 2 or points[-1][0] - points[0][0] < 3 or points[0][1] <= 0 or points[-1][1] <= 0:
        return None
    return (points[-1][1] / points[0][1]) ** (1 / (points[-1][0] - points[0][0])) - 1


def _window(metrics, n=6):
    rows = metrics["years"]
    return [r for r in rows if r["year"] > rows[-1]["year"] - n] if rows else []


def financial_metrics(metrics: dict, split_factor: float = 1.0) -> dict:
    rows = _window(metrics)
    roe, bvps, capital, roa = [], [], [], []
    prev = None
    for r in rows:
        eq = r.get("equity")
        common = eq - (r.get("preferred") or 0) if eq is not None else None
        ni = r.get("netIncomeCommon") if r.get("netIncomeCommon") is not None else r.get("netIncome")
        if common and common > 0:
            if ni is not None:
                base = (common + prev[1]) / 2 if prev and prev[0] == r["year"] - 1 else common
                roe.append(ni / base)
            shares = r.get("sharesDiluted") or r.get("sharesBasic")
            if shares:
                bvps.append((r["year"], common / (shares * split_factor)))
            prev = (r["year"], common)
        if r.get("assets"):
            if eq is not None:
                capital.append(eq / r["assets"])
            if ni is not None:
                roa.append(ni / r["assets"])
    roe = roe[-5:]
    return {"roeCommonMedian5": _median(roe), "roeStd5": st.pstdev(roe) if len(roe) >= 3 else None,
            "roaMedian5": _median(roa[-5:]), "equityToAssets": capital[-1] if capital else None,
            "bookValuePerShare": bvps[-1][1] if bvps else None, "bvpsCagr5": _cagr(bvps),
            "bvpsUpRatio5": (sum(b > a for (_, a), (_, b) in zip(bvps, bvps[1:])) / (len(bvps) - 1)
                             if len(bvps) >= 3 else None)}


def roe_range(bvps, roe) -> dict | None:
    """Rango de valor por acción = valor contable × P/VC justificado por el ROE normalizado."""
    if not bvps or bvps <= 0 or roe is None:
        return None
    if roe <= 0:
        return {"valid": False, "method": "roe_pb", "reason": "ROE normalizado ≤ 0"}
    used = min(roe, MAX_ROE)
    out = {"valid": True, "method": "roe_pb", "roeUsed": used, "bookValuePerShare": bvps}
    for name, r, g in (("low", 0.11, 0.02), ("base", 0.10, 0.03), ("high", 0.09, 0.03)):
        out[name] = bvps * max(0.0, (used - g) / (r - g))
        out[name + "Params"] = {"g": g, "discount": r}
    if out["low"] <= 0:
        return {"valid": False, "method": "roe_pb", "reason": "ROE normalizado inferior al crecimiento supuesto"}
    return out


def implied_roe(price, bvps):
    """ROE que descuenta el precio con el escenario central (descuento 10 %, crecimiento 3 %)."""
    return price / bvps * 0.07 + 0.03 if price and bvps and bvps > 0 else None


def reit_metrics(metrics: dict, split_factor: float = 1.0) -> dict:
    rows = _window(metrics)
    ffo, per_share, on_assets, margin, payout = [], [], [], [], []
    for r in rows:
        ni = r.get("netIncomeCommon") if r.get("netIncomeCommon") is not None else r.get("netIncome")
        if ni is None or r.get("depreciation") is None:
            continue
        f = ni + r["depreciation"] - (r.get("propertyGains") or 0)
        ffo.append((r["year"], f))
        shares = r.get("sharesDiluted") or r.get("sharesBasic")
        if shares:
            per_share.append((r["year"], f / (shares * split_factor)))
        if r.get("assets"):
            on_assets.append(f / r["assets"])
        if r.get("revenue"):
            margin.append(f / r["revenue"])
        if r.get("dividendsPaid") and f > 0:
            payout.append(abs(r["dividendsPaid"]) / f)
    # Sin FFO del último ejercicio no hay valoración: no se arrastra uno antiguo.
    current = bool(ffo) and ffo[-1][0] == rows[-1]["year"]
    last = rows[-1] if rows else {}
    # Mediana de 3 años: una venta extraordinaria sin etiquetar no debe abaratar el P/FFO.
    return {"ffo": _median([f for _, f in ffo[-3:]]) if current else None,
            "gainsTagged": any(r.get("propertyGains") is not None for r in rows[-3:]),
            "ffoPerShare": per_share[-1][1] if current and per_share and per_share[-1][0] == ffo[-1][0] else None,
            "ffoPositiveRatio5": sum(f > 0 for _, f in ffo[-5:]) / len(ffo[-5:]) if ffo else None,
            "ffoPerShareCagr5": _cagr(per_share),
            "ffoPerShareUpRatio5": (sum(b > a for (_, a), (_, b) in zip(per_share, per_share[1:])) / (len(per_share) - 1)
                                    if len(per_share) >= 3 else None),
            "ffoToAssetsMedian5": _median(on_assets[-5:]), "ffoMarginMedian5": _median(margin[-5:]),
            "payoutFfoMedian5": _median(payout[-5:]),
            "debtToAssets": last["totalDebt"] / last["assets"]
            if last.get("totalDebt") is not None and last.get("assets") else None}
