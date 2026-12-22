"""Extracción y cálculo de métricas anuales a partir de SEC Company Facts.

Solo se usan periodos anuales de formularios 10-K / 20-F / 40-F (fp = FY).
Cada campo acepta varias etiquetas us-gaap, porque cada empresa elige la suya.
"""
from __future__ import annotations

import datetime as dt
import statistics as st

# campo -> etiquetas candidatas (orden de preferencia)
CONCEPTS: dict[str, list[str]] = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax",
                "OperatingRevenues"],
    "grossProfit": ["GrossProfit"],
    "operatingIncome": ["OperatingIncomeLoss"],
    "netIncome": ["NetIncomeLoss", "ProfitLoss"],
    "pretaxIncome": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                     "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "tax": ["IncomeTaxExpenseBenefit"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "sbc": ["ShareBasedCompensation"],
    "depreciation": ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                     "Depreciation"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "ltDebt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "stDebt": ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings", "ShorttermBorrowings"],
    "interestExpense": ["InterestExpense", "InterestExpenseDebt"],
    "sharesDiluted": ["WeightedAverageNumberOfDilutedSharesOutstanding",
                      "CommonStockSharesOutstanding"],
    "sharesBasic": ["WeightedAverageNumberOfSharesOutstandingBasic"],
    "dividendsPaid": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity"],
}

SHARE_FIELDS = {"sharesDiluted", "sharesBasic"}


def _period_year(end_str: str) -> int | None:
    try:
        d = dt.date.fromisoformat(end_str[:10])
    except ValueError:
        return None
    # Años fiscales de 52/53 semanas que cierran en los primeros días de enero
    # pertenecen al ejercicio del año natural anterior (p. ej. 2025-01-03 -> 2024).
    return d.year - 1 if (d.month == 1 and d.day <= 15) else d.year


def normalize_shares(val: float | None) -> float | None:
    """Normaliza recuentos de acciones reportados en millones o miles en XBRL."""
    if val is None or val <= 0:
        return None
    if val < 50_000:
        return val * 1_000_000.0
    if val < 1_000_000:
        return val * 1_000.0
    return float(val)


def _annual_series(tag_data: dict, unit: str) -> dict[int, float]:
    """Devuelve {año_fiscal: valor} filtrando periodos anuales reales (~1 año)
    y quedándose con el filed más reciente por ejercicio."""
    units = (tag_data or {}).get("units", {}).get(unit) or []
    best: dict[int, tuple[str, str, float]] = {}
    for e in units:
        form = e.get("form", "")
        if form not in ("10-K", "10-K/A", "20-F", "40-F", "10-K405"):
            # Algunos emisores extranjeros usan 20-F; el resto, ignoramos trimestres.
            continue
        if e.get("fp") not in (None, "FY"):
            continue
        end = e.get("end", "")
        if not end:
            continue
        start = e.get("start")
        if start:
            try:
                days = (dt.date.fromisoformat(end[:10]) - dt.date.fromisoformat(start[:10])).days
            except ValueError:
                continue
            # Excluir desgloses trimestrales (Q4 ~90d) o semestrales embebidos en 10-K.
            if not (300 <= days <= 400):
                continue
        year = _period_year(end)
        if year is None:
            continue
        filed = e.get("filed", "")
        key = (filed, end[:10])
        if year not in best or key >= (best[year][0], best[year][1]):
            best[year] = (filed, end[:10], float(e["val"]))
    return {y: v for y, (_, _, v) in best.items()}


def extract_years(facts: dict) -> dict[int, dict[str, float]]:
    """De companyfacts a {year: {campo: valor}}."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    by_year: dict[int, dict[str, float]] = {}
    for field, tags in CONCEPTS.items():
        unit = "shares" if field in SHARE_FIELDS else "USD"
        series: dict[int, float] = {}
        for tag in tags:
            s = _annual_series(gaap.get(tag), unit)
            for y, v in s.items():
                series.setdefault(y, v)
        for y, v in series.items():
            by_year.setdefault(y, {})[field] = v
    # Fallback DEI: acciones en circulación a la fecha de filing (cubre a
    # emisores que no etiquetan acciones diluidas en us-gaap, p. ej. Visa).
    dei = (facts.get("facts") or {}).get("dei") or {}
    s = _annual_series(dei.get("EntityCommonStockSharesOutstanding"), "shares")
    for y, v in s.items():
        by_year.setdefault(y, {}).setdefault("sharesBasic", v)
    return by_year


def _safe_div(a, b):
    if a is None or b is None or b == 0:
        return None
    return a / b


def _cagr(first, last, n_years):
    if first is None or last is None or first <= 0 or last <= 0 or n_years <= 0:
        return None
    return (last / first) ** (1.0 / n_years) - 1.0


def _median(vals):
    vals = [v for v in vals if v is not None]
    return st.median(vals) if vals else None


def compute_metrics(years: dict[int, dict[str, float]]) -> dict:
    """Calcula ratios por año y agregados robustos (medianas 5 años)."""
    ys = sorted(years)
    rows: list[dict] = []
    prev_year = None
    prev_year_data = None
    for y in ys:
        d = years[y]
        row = {"year": y}
        for k, v in d.items():
            row[k] = normalize_shares(v) if k in SHARE_FIELDS else v
        rev = d.get("revenue")
        ebit = d.get("operatingIncome", d.get("netIncome"))
        ni = d.get("netIncome")
        equity = d.get("equity")
        assets = d.get("assets")
        debt = (d.get("ltDebt") or 0) + (d.get("stDebt") or 0) if (
            d.get("ltDebt") is not None or d.get("stDebt") is not None) else None
        cash = d.get("cash") or 0
        ocf = d.get("ocf")
        capex = d.get("capex") or 0
        sbc = d.get("sbc") or 0
        row["totalDebt"] = debt
        row["netDebt"] = (debt - cash) if debt is not None else None
        row["grossMargin"] = _safe_div(d.get("grossProfit"), rev)
        row["operatingMargin"] = _safe_div(ebit, rev)
        row["netMargin"] = _safe_div(ni, rev)
        # Con patrimonio negativo (recompras acumuladas), ROE y deuda/patrimonio carecen de sentido
        row["roe"] = _safe_div(ni, equity) if (equity is not None and equity > 0) else None
        row["roa"] = _safe_div(ni, assets)
        # ROIC ≈ NOPAT / capital invertido (deuda + patrimonio − caja)
        tax_rate = _safe_div(d.get("tax"), d.get("pretaxIncome"))
        if tax_rate is None or tax_rate < 0 or tax_rate > 0.45:
            tax_rate = 0.21
        row["taxRate"] = tax_rate
        invested = None
        if equity is not None:
            invested = equity + (debt or 0) - cash
            if invested is not None and invested <= 0:
                invested = equity if equity > 0 else None
        row["investedCapital"] = invested
        row["roic"] = _safe_div(ebit * (1 - tax_rate), invested) if ebit is not None else None
        dep = d.get("depreciation") or 0
        row["ebitda"] = (ebit + dep) if ebit is not None else None
        cov = _safe_div(ebit, d.get("interestExpense"))
        row["interestCoverage"] = cov
        row["debtToEbitda"] = (_safe_div(debt, row["ebitda"])
                               if (row["ebitda"] is not None and row["ebitda"] > 0) else None)
        row["debtToEquity"] = _safe_div(debt, equity) if (equity is not None and equity > 0) else None
        row["fcf"] = (ocf - capex) if ocf is not None else None
        # Owner earnings estilo Buffett: caja operativa menos capex y menos
        # retribución en acciones (coste real para el socio, aunque no sea caja).
        row["ownerEarnings"] = (row["fcf"] - sbc) if row["fcf"] is not None else None
        row["fcfConversion"] = _safe_div(row["fcf"], ni)
        row["sbcToRevenue"] = _safe_div(d.get("sbc"), rev)
        row["fcfMargin"] = _safe_div(row["fcf"], rev)
        row["oeMargin"] = _safe_div(row["ownerEarnings"], rev)
        contiguous = prev_year is not None and (y - prev_year == 1)
        if contiguous and prev_year_data is not None and rev and prev_year_data.get("revenue") and prev_year_data["revenue"] > 0:
            row["revenueGrowth"] = rev / prev_year_data["revenue"] - 1.0
        # ROE con patrimonio promedio solo si ambos años son contiguos y positivos
        if contiguous and prev_year_data and equity and equity > 0 and prev_year_data.get("equity") and prev_year_data["equity"] > 0:
            avg_eq = (equity + prev_year_data["equity"]) / 2
            row["roeAvg"] = _safe_div(ni, avg_eq) if avg_eq > 0 else row["roe"]
        rows.append(row)
        prev_year = y
        prev_year_data = d

    def last_n(field, n=5):
        vals = [r.get(field) for r in rows if r.get(field) is not None]
        return vals[-n:] if vals else []

    def frac_positive(field, n=5):
        vals = last_n(field, n)
        if not vals:
            return None
        return sum(1 for v in vals if v > 0) / len(vals)

    rev_vals = [(r["year"], r["revenue"]) for r in rows if r.get("revenue")]
    ni_vals = [(r["year"], r["netIncome"]) for r in rows if r.get("netIncome") and r["netIncome"] > 0]
    span_rev = (rev_vals[-1][0] - rev_vals[0][0]) if len(rev_vals) >= 2 else 0
    span_ni = (ni_vals[-1][0] - ni_vals[0][0]) if len(ni_vals) >= 2 else 0
    # CAGR a 5 años usando el punto de hace <=5 años más cercano disponible
    def cagr_5(vals):
        if len(vals) < 2:
            return None
        target_year = vals[-1][0] - 5
        cand = [v for v in vals if v[0] <= target_year + 1]
        if not cand:
            return None
        y0, v0 = cand[-1]
        n = vals[-1][0] - y0
        return _cagr(v0, vals[-1][1], n) if n > 0 else None

    shares = [(r["year"], r.get("sharesDiluted") or r.get("sharesBasic"))
              for r in rows if (r.get("sharesDiluted") or r.get("sharesBasic"))]
    shares_cagr = None
    if len(shares) >= 4:
        y0, v0 = shares[max(0, len(shares) - 6)]
        n = shares[-1][0] - y0
        shares_cagr = _cagr(v0, shares[-1][1], n) if n > 0 and v0 and shares[-1][1] else None

    margins = last_n("netMargin", 5)
    agg = {
        "nYears": len(rows),
        "firstYear": rows[0]["year"] if rows else None,
        "lastYear": rows[-1]["year"] if rows else None,
        "roicMedian5": _median(last_n("roic", 5)),
        "roeMedian5": _median(last_n("roeAvg", 5) or last_n("roe", 5)),
        "ebitdaMedian5": _median(last_n("ebitda", 5)),
        "grossMarginMedian5": _median(last_n("grossMargin", 5)),
        "operatingMarginMedian5": _median(last_n("operatingMargin", 5)),
        "netMarginMedian5": _median(margins),
        "netMarginStd5": st.pstdev(margins) if len(margins) >= 3 else None,
        "fcfMarginMedian5": _median(last_n("fcfMargin", 5)),
        "oeMarginMedian5": _median(last_n("oeMargin", 5)),
        "fcfConversionMedian5": _median(
            [v for v in last_n("fcfConversion", 5) if v is not None and -2 < v < 4]),
        "fcfPositiveRatio5": frac_positive("fcf", 5),
        "niPositiveRatio5": frac_positive("netIncome", 5),
        "revGrowthPositiveRatio5": frac_positive("revenueGrowth", 5),
        "revenueCagr5": cagr_5(rev_vals),
        "revenueCagrAll": _cagr(rev_vals[0][1], rev_vals[-1][1], span_rev) if len(rev_vals) >= 2 else None,
        "netIncomeCagr5": cagr_5(ni_vals),
        "debtToEbitdaMedian5": _median(last_n("debtToEbitda", 5)),
        "debtToEbitdaLast": rows[-1].get("debtToEbitda") if rows else None,
        "interestCoverageMedian5": _median(last_n("interestCoverage", 5)),
        "debtToEquityLast": rows[-1].get("debtToEquity") if rows else None,
        "sbcToRevenueMedian5": _median(last_n("sbcToRevenue", 5)),
        "sharesCagr": shares_cagr,
        "latest": rows[-1] if rows else {},
        "ownerEarningsSeries": [(r["year"], r.get("ownerEarnings")) for r in rows if r.get("ownerEarnings") is not None],
        "fcfSeries": [(r["year"], r.get("fcf")) for r in rows if r.get("fcf") is not None],
    }
    return {"years": rows, "agg": agg}
