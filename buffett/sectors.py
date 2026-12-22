"""Métodos propios para financieras y REIT.

El FCF y la deuda/EBITDA no describen a un banco, una aseguradora o un REIT:
- Banco / aseguradora: ROE, capital (patrimonio/activos), valor contable por acción y
  P/VC justificado por el ROE = (ROE − g) / (r − g).
- Cíclica (energía, metales, automóvil, constructoras, semiconductores…): método general, pero
  con márgenes medianos de 10 años sobre ingresos normales, no con los del último trienio.
- Utility regulada: ROE autorizado, P/E y valor contable, deuda con umbrales propios. Su FCF
  negativo es inversión que el regulador remunera, no mal negocio.
- Constructora: como una cíclica, más el valor contable y toda la historia disponible (2008 incluido).
- REIT: FFO ≈ beneficio + amortización − plusvalías por ventas de inmuebles, y P/FFO.
"""
from __future__ import annotations

import statistics as st

KIND_LABELS = {"industrial": "general", "cyclical": "cíclica (ciclo de 10 años)", "homebuilder": "constructora (ciclo largo)", "bank": "banco / crédito / bróker",
               "insurer": "aseguradora / holding", "reit": "REIT inmobiliario",
               "utility": "utility regulada"}

# Clasificadas por GICS como gestoras, pero con balance de aseguradora.
KIND_OVERRIDES = {"AMP": "insurer", "APO": "insurer", "KKR": "insurer", "BRK-B": "insurer", "BRK-A": "insurer",
                  "BNY": "bank", "NTRS": "bank", "STT": "bank"}
# Subsectores GICS cuyo beneficio depende del precio de una materia prima o del ciclo.
CYCLICAL_SUBS = ("oil & gas exploration", "oil & gas equipment", "oil & gas refining", "integrated oil",
                 "commodity chemicals", "fertilizers", "steel", "copper", "gold", "passenger airlines",
                 "automobile manufacturers", "automotive parts", "construction machinery",
                 "agricultural & farm machinery", "semiconductor", "casinos", "independent power")
# Cíclicas dentro de subsectores que en conjunto no lo son: cruceros, memorias, litio, petroquímica.
KIND_OVERRIDES |= dict.fromkeys(("RCL", "CCL", "NCLH", "WDC", "STX", "SNDK", "ALB", "LYB",
                                 "VST", "CEG"), "cyclical")  # las dos últimas generan a precio de mercado
CYCLICAL_SIC = ((1000, 1499), (2911, 2911), (3310, 3399), (3510, 3537), (3559, 3559),
                (3674, 3674), (3711, 3716), (4512, 4512))
CYCLICAL = ("cyclical", "homebuilder")
GENERAL = ("industrial", *CYCLICAL)  # usan FCF, ROIC y DCF
MIN_CYCLE_YEARS = 7
MAX_ROE = 0.20  # un ROE superior suele deberse a patrimonio reducido por recompras


def classify(ticker: str = "", sector: str | None = "", sub: str | None = "", sic: int | None = None) -> str:
    """industrial | cyclical | homebuilder | bank | insurer | reit | utility. GICS si se conoce; si no, el código SIC de la SEC."""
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
        if "homebuilding" in sub:
            return "homebuilder"
        if any(k in sub for k in CYCLICAL_SUBS):
            return "cyclical"
        if "utilities" in sub:
            return "utility"
        return "industrial"  # pagos, bolsas, datos, gestoras, servicios inmobiliarios
    if sic:
        if 6000 <= sic <= 6211:
            return "bank"
        if 6300 <= sic < 6411:
            return "insurer"
        if sic == 1531:
            return "homebuilder"
        if any(a <= sic <= b for a, b in CYCLICAL_SIC):
            return "cyclical"
        if 4911 <= sic <= 4941:
            return "utility"
        return "reit" if sic == 6798 else "industrial"
    if any(k in sector for k in ("insurance", "seguro")):
        return "insurer"
    if any(k in sector for k in ("financial", "financier", "banc")):
        return "bank"
    if "utilities" in sector:
        return "utility"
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


def _growth_between_averages(rows, field):
    """Crecimiento anual entre la media de los 3 primeros y los 3 últimos años de la ventana:
    evita medir de valle a pico. None si alguna media no es positiva."""
    pts = [(r["year"], r[field]) for r in rows if r.get(field) is not None]
    if len(pts) < MIN_CYCLE_YEARS:
        return None
    (y0, v0), (y1, v1) = ((st.mean(p[0] for p in g), st.mean(p[1] for p in g)) for g in (pts[:3], pts[-3:]))
    return (v1 / v0) ** (1 / (y1 - y0)) - 1 if v0 > 0 and v1 > 0 else None


def cycle_metrics(metrics: dict) -> dict | None:
    """Rentabilidad y caja a mitad de ciclo. None si no hay historia suficiente."""
    rows = _window(metrics, 10)
    rows = [r for r in rows if r.get("revenue") and r["revenue"] > 0]
    if len(rows) < MIN_CYCLE_YEARS or rows[-1]["year"] != metrics["agg"].get("lastYear"):
        return None

    def margin(field):
        vals = [r[field] / r["revenue"] for r in rows if r.get(field) is not None]
        return st.median(vals) if len(vals) >= MIN_CYCLE_YEARS else None

    def median(field):
        vals = [r[field] for r in rows if r.get(field) is not None]
        return st.median(vals) if len(vals) >= MIN_CYCLE_YEARS else None

    def positive(field):
        vals = [r[field] for r in rows if r.get(field) is not None]
        return sum(v > 0 for v in vals) / len(vals) if len(vals) >= MIN_CYCLE_YEARS else None

    # Ingresos normales: la media de 5 años, sin superar los actuales.
    revenue = min(st.mean(r["revenue"] for r in rows[-5:]), rows[-1]["revenue"])

    def normal(field):
        m = margin(field)
        return m * revenue if m is not None else None

    op_mid, op_now = median("operatingMargin"), rows[-1].get("operatingMargin")
    ratio = op_now / op_mid if op_now is not None and op_mid and op_mid > 0 else None
    ebitda = normal("ebitda")
    debt = rows[-1].get("totalDebt")
    return {"years": len(rows), "revenueNormal": revenue,
            "ownerEarningsNormal": normal("ownerEarnings"), "netIncomeNormal": normal("netIncome"),
            "fcfNormal": normal("fcf"), "operatingMarginMid": op_mid, "operatingMarginNow": op_now,
            "phase": None if ratio is None else "alta" if ratio > 1.25 else "baja" if ratio < 0.8 else "media",
            "worstNetMargin": min((r["netMargin"] for r in rows if r.get("netMargin") is not None), default=None),
            # Sustituyen a los agregados de 5 años al puntuar
            "agg": {"roicMedian5": median("roic"), "roeMedian5": median("roe"),
                    "grossMarginMedian5": median("grossMargin"), "operatingMarginMedian5": op_mid,
                    "fcfPositiveRatio5": positive("fcf"), "niPositiveRatio5": positive("netIncome"),
                    "fcfConversionMedian5": median("fcfConversion"),
                    "interestCoverageMedian5": median("interestCoverage"),
                    "ebitdaMedian5": ebitda,
                    "debtToEbitdaMedian5": debt / ebitda if debt is not None and ebitda and ebitda > 0 else None,
                    "debtToEbitdaLast": None,
                    "revenueCagr5": _growth_between_averages(rows, "revenue"),
                    "netIncomeCagr5": _growth_between_averages(rows, "netIncome"),
                    # Subir y bajar es lo normal en una cíclica: se mira el peor año, no la volatilidad.
                    "revGrowthPositiveRatio5": None, "netMarginStd5": None}}


def homebuilder_metrics(metrics: dict, split_factor: float = 1.0) -> dict | None:
    """Ciclo de 10 años más un contraste con toda la historia: el activo es suelo y viviendas,
    y una crisis inmobiliaria se lleva patrimonio, no solo beneficio."""
    cycle = cycle_metrics(metrics)
    if cycle is None:
        return None
    roe, prev, earned, capital = [], None, 0.0, 0.0
    for r in metrics["years"]:
        eq, ni = r.get("equity"), r.get("netIncome")
        if eq is None or ni is None:
            prev = None
            continue
        opening = prev if prev is not None else eq - ni
        if eq > 0 and opening > 0:
            roe.append((r["year"], ni / ((eq + opening) / 2)))
            earned, capital = earned + ni, capital + (eq + opening) / 2
        prev = eq
    rows = _window(metrics, 10)
    coverage = [r["ebit"] / r["interestIncurred"] for r in rows if r.get("ebit") is not None and r.get("interestIncurred")]
    if coverage:
        # El interés activado sale por el coste de ventas: con el gasto visible la cobertura es irreal.
        cycle["agg"]["interestCoverageMedian5"] = st.median(coverage)
    worst = min(roe, key=lambda p: p[1], default=(None, None))
    fin = financial_metrics(metrics, split_factor)
    # El menor de dos: la media anual se infla tras una crisis (mismo beneficio, menos patrimonio) y
    # la agregada diluye la crisis si la empresa ha crecido mucho desde entonces.
    mean = min(st.mean(v for _, v in roe), earned / capital) if len(roe) >= MIN_CYCLE_YEARS else None
    return {**cycle, "bookValuePerShare": fin["bookValuePerShare"], "bvpsCagr5": fin["bvpsCagr5"],
            "roeLong": mean, "roeYears": len(roe), "roeFrom": roe[0][0] if roe else None,
            "worstRoe": worst[1], "worstRoeYear": worst[0], "coversBust": bool(roe) and roe[0][0] <= 2009,
            "bookRange": roe_range(fin["bookValuePerShare"], mean)}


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


def utility_metrics(metrics: dict, split_factor: float = 1.0) -> dict:
    out = financial_metrics(metrics, split_factor)
    rows = _window(metrics, 7)
    eps, payout = [], []
    for r in rows:
        ni, shares = r.get("netIncome"), r.get("sharesDiluted") or r.get("sharesBasic")
        if ni is not None and shares:
            eps.append((r["year"], ni / (shares * split_factor)))
        if ni and ni > 0 and r.get("dividendsPaid"):
            payout.append(abs(r["dividendsPaid"]) / ni)
    # Entre medias de 3 años: los cargos por incendios o cierres distorsionan un año suelto.
    growth = None
    if len(eps) >= 6:
        (y0, v0), (y1, v1) = ((st.mean(p[0] for p in g), st.mean(p[1] for p in g)) for g in (eps[:3], eps[-3:]))
        growth = (v1 / v0) ** (1 / (y1 - y0)) - 1 if v0 > 0 and v1 > 0 else None
    last = rows[-1] if rows else {}
    debt, equity = last.get("totalDebt"), last.get("equity")
    return {**out, "epsCagr": growth, "payoutMedian5": _median(payout[-5:]),
            "debtToCapital": debt / (debt + equity) if debt is not None and equity and equity > 0 else None}


# (escenario, descuento r, crecimiento g). Las utilities usan los descuentos del DCF general.
FINANCIAL_SCENARIOS = (("low", 0.11, 0.02), ("base", 0.10, 0.03), ("high", 0.09, 0.03))
UTILITY_SCENARIOS = (("low", 0.10, 0.03), ("base", 0.09, 0.035), ("high", 0.08, 0.04))


def roe_range(bvps, roe, scenarios=FINANCIAL_SCENARIOS) -> dict | None:
    """Rango de valor por acción = valor contable × P/VC justificado por el ROE normalizado."""
    if not bvps or bvps <= 0 or roe is None:
        return None
    if roe <= 0:
        return {"valid": False, "method": "roe_pb", "reason": "ROE normalizado ≤ 0"}
    used = min(roe, MAX_ROE)
    out = {"valid": True, "method": "roe_pb", "roeUsed": used, "bookValuePerShare": bvps}
    for name, r, g in scenarios:
        out[name] = bvps * max(0.0, (used - g) / (r - g))
        out[name + "Params"] = {"g": g, "discount": r}
    if out["low"] <= 0:
        return {"valid": False, "method": "roe_pb", "reason": "ROE normalizado inferior al crecimiento supuesto"}
    return out


def implied_roe(price, bvps, scenarios=FINANCIAL_SCENARIOS):
    """ROE que descuenta el precio con el escenario central."""
    _, r, g = scenarios[1]
    return price / bvps * (r - g) + g if price and bvps and bvps > 0 else None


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
