"""Extracción y cálculo de métricas anuales a partir de SEC Company Facts.

Solo se usan periodos anuales de formularios 10-K / 20-F / 40-F (fp = FY).
Cada campo acepta varias etiquetas us-gaap, porque cada empresa elige la suya.
"""
from __future__ import annotations

import datetime as dt
import statistics as st

from .foreign import ANNUAL_FORMS, IFRS_CONCEPTS

# campo -> etiquetas candidatas (orden de preferencia)
CONCEPTS: dict[str, list[str]] = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax",
                "OperatingRevenues", "RevenuesNetOfInterestExpense", "RegulatedAndUnregulatedOperatingRevenue"],
    "grossProfit": ["GrossProfit"],
    "operatingIncome": ["OperatingIncomeLoss"],
    "netIncome": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "pretaxIncome": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                     "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "tax": ["IncomeTaxExpenseBenefit"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsForProceedsFromProductiveAssets",
              "PaymentsToAcquireOtherProductiveAssets", "PaymentsForCapitalImprovements",
              "PaymentsToAcquireMachineryAndEquipment", "PaymentsToExploreAndDevelopOilAndGasProperties",
              "PaymentsToDevelopRealEstateAssets", "PaymentsForConstructionInProcess"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "depreciation": ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                     "DepreciationAndAmortization", "Depreciation"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "ltDebt": ["LongTermDebtNoncurrent", "LongTermDebt", "LongTermDebtAndCapitalLeaseObligations"],
    "stDebt": ["LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent", "DebtCurrent", "ShortTermBorrowings", "ShorttermBorrowings"],
    # Deuda total en una sola cifra: solo se usa si ltDebt/stDebt faltan o cubren una parte.
    "debtTotal": ["DebtLongtermAndShorttermCombinedAmount", "DebtAndCapitalLeaseObligations",
                  "DebtInstrumentCarryingAmount", "NotesPayable"],
    # Solo una clase de deuda: mejor que nada, pero se avisa de que puede faltar otra.
    "debtPartial": ["LongTermNotesPayable", "UnsecuredLongTermDebt", "SeniorNotes",
                    "UnsecuredDebt", "ConvertibleLongTermNotesPayable", "ConvertibleDebtNoncurrent",
                    "OtherLongTermDebtNoncurrent"],
    "convertibleCurrent": ["ConvertibleDebtCurrent"],
    # Indicios de que hay deuda aunque no se publique el saldo (TXT, PCAR, GM, F).
    "debtEvidence": ["LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
                     "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",
                     "ProceedsFromIssuanceOfLongTermDebt", "ProceedsFromDebtMaturingInMoreThanThreeMonths",
                     "ProceedsFromIssuanceOfDebt"],
    # Constructoras: interés devengado, incluido el que se activa en el inventario.
    "interestIncurred": ["InterestCostsIncurred", "RealEstateInventoryCapitalizedInterestCostsIncurred"],
    "interestExpense": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
                        # último recurso: intereses pagados en caja
                        "InterestExpenseOperating", "InterestPaidNet"],
    "sharesDiluted": ["WeightedAverageNumberOfDilutedSharesOutstanding",
                      "CommonStockSharesOutstanding"],
    "sharesBasic": ["WeightedAverageNumberOfSharesOutstandingBasic"],
    "dividendsPaid": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"],
    # Otras etiquetas de dividendo (JNJ, CL, PFE, BAC…). Campo aparte: solo lo usa indicators.py, porque
    # unirlo a dividendsPaid cambiaría la nota de utilities y REIT.
    "dividendsOther": ["PaymentsOfOrdinaryDividends", "DividendsCommonStockCash", "DividendsCommonStock",
                       "DividendsCash", "Dividends"],
    # Financieras y REIT (sectors.py)
    "netIncomeCommon": ["NetIncomeLossAvailableToCommonStockholdersBasic"],
    "preferred": ["PreferredStockValue", "PreferredStockValueOutstanding",
                  "PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount"],
    "propertyGains": ["GainsLossesOnSalesOfInvestmentRealEstate", "GainLossOnSaleOfProperties",
                      "GainLossOnSaleOfPropertiesNetOfApplicableIncomeTaxes", "GainLossOnSaleOfProperty",
                      "GainLossOnDispositionOfAssets1", "GainLossOnDispositionOfAssets",
                      "GainLossOnSaleOfPropertyPlantEquipment"],
    "netInterestIncome": ["InterestIncomeExpenseNet"],
    "nonInterestIncome": ["NoninterestIncome"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity"],
}

# Solo para las alertas contables (indicators.py). Una única etiqueta por serie: mezclar «clientes» con
# «clientes y otros» entre un año y otro fabricaría un salto que no existe.
SINGLE_TAG = {
    "receivables": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent",
                    "AccountsAndOtherReceivablesNetCurrent", "AccountsReceivableNet",
                    "CurrentTradeReceivables", "TradeAndOtherCurrentReceivables"],
    "inventory": ["InventoryNet", "Inventories"],
    "goodwill": ["Goodwill"],
}

SHARE_FIELDS = ("sharesDiluted", "sharesBasic")
FLOW_FIELDS = ("revenue", "netIncome", "ocf")

# Subir al cambiar CONCEPTS o la extracción: invalida sola la caché data/cache/sec_*.json.
METRICS_VERSION = 10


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
    """Devuelve {año_fiscal: valor}."""
    return {y: v for y, (_, _, v) in _annual_points(tag_data, unit).items()}


def _annual_points(tag_data: dict, unit: str) -> dict[int, tuple[str, str, float]]:
    """Devuelve {año_fiscal: (filed, end, valor)} filtrando periodos anuales reales (~1 año)
    y quedándose con el filed más reciente por ejercicio."""
    units = (tag_data or {}).get("units", {}).get(unit) or []
    best: dict[int, tuple[str, str, float]] = {}
    for e in units:
        form = e.get("form", "")
        if form not in ANNUAL_FORMS:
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
    return best


def pending_split_factor(splits, filed: str | None) -> float:
    """Factor de los splits de Yahoo posteriores al último informe de la SEC.

    Yahoo también publica las escisiones como «splits» de factor raro (p. ej. 1,054): ajustan
    el precio histórico, pero no cambian el número de acciones, así que se ignoran."""
    out = 1.0
    for date, factor in splits or []:
        if filed and date > filed:
            out *= _split_factor(factor) or 1.0
    return out


def _split_factor(ratio: float) -> float | None:
    """Reconoce un split (o contrasplit) en el cociente entre dos versiones de un mismo
    recuento. Un cociente ~1000 o ~1e6 es un cambio de unidades, no un split."""
    if ratio <= 0:
        return None
    big = ratio if ratio > 1 else 1.0 / ratio
    for f in (4 / 3, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25, 30, 40, 50):
        if abs(big / f - 1) < 0.015:
            return float(f) if ratio > 1 else 1.0 / f
    return None


def _restatements(tag_data: dict, unit: str) -> list[tuple[str, str, float, tuple]]:
    """[(filed anterior, filed nuevo, cociente, periodo)] de cada periodo publicado varias veces."""
    periods: dict[tuple, list] = {}
    for e in ((tag_data or {}).get("units") or {}).get(unit) or []:
        if e.get("start") and e.get("val") and e.get("filed"):
            val = normalize_shares(e["val"]) if unit == "shares" else e["val"]
            if val:
                periods.setdefault((e["start"], e["end"]), []).append((e["filed"], val))
    out = []
    for period, versions in periods.items():
        versions.sort()
        out += [(d0, d1, b / a, period) for (d0, a), (d1, b) in zip(versions, versions[1:])]
    return out


def detect_splits(facts: dict) -> list[tuple[str, float]]:
    """[(fecha del primer informe ya ajustado, factor)] según la propia SEC.

    Tras un split la empresa reexpresa los periodos comparativos: el MISMO periodo
    aparece multiplicado por el factor en un informe posterior."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    seen = []
    for tag in ("WeightedAverageNumberOfDilutedSharesOutstanding",
                "WeightedAverageNumberOfSharesOutstandingBasic"):
        for d0, d1, ratio, _ in _restatements(gaap.get(tag), "shares"):
            f = _split_factor(ratio)
            if f:
                seen.append((d1, d0, f))
    # Respaldo, solo si las acciones no dicen nada, con el BPA (p. ej. Alphabet, que publica las acciones por clase): va a la
    # inversa y está redondeado, así que se exigen dos periodos con el mismo factor.
    by_eps: dict[float, list] = {}
    eps = [] if seen else _restatements(gaap.get("EarningsPerShareDiluted"), "USD/shares")
    for d0, d1, ratio, period in eps:
        f = _split_factor(1 / ratio)
        if f and max(f, 1 / f) >= 2:
            by_eps.setdefault(round(f, 4), []).append((d1, d0, f, period))
    for group in by_eps.values():
        if len({g[3] for g in group}) >= 2:
            seen += [g[:3] for g in group]
    # Cada observación acota los splits entre dos informes (d0, d1]. Se descuentan los ya
    # aceptados dentro de ese intervalo: si queda algo, es un split nuevo.
    out: list[tuple[str, float]] = []
    for d1, d0, f in sorted(seen):
        for d, g in out:
            if d0 < d:
                f /= g
        rest = _split_factor(f)
        if rest:
            out.append((d1, rest))
    return out


def _adjust_for_splits(value: float, filed: str, splits: list[tuple[str, float]]) -> float:
    for date, factor in splits:
        if filed < date:
            value *= factor
    return value


def _fix_units(value: float, reference: float | None) -> float:
    """Corrige errores de ×1.000 / ×1.000.000 comparando con una referencia independiente."""
    if not value or not reference or reference <= 0:
        return value
    for k in (1.0, 1e3, 1e-3, 1e6, 1e-6):
        if 0.6 < value * k / reference < 1.7:
            return value * k
    return value


def extract_years(facts: dict) -> dict[int, dict[str, float]]:
    """De companyfacts a {year: {campo: valor}}. Acciones en unidades y ajustadas por splits."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    by_year: dict[int, dict[str, float]] = {}
    for field, tags in (IFRS_CONCEPTS if facts.get("ifrs") else CONCEPTS).items():
        if field in SHARE_FIELDS:
            continue
        for tag in tags:
            for y, v in _annual_series(gaap.get(tag), "USD").items():
                by_year.setdefault(y, {}).setdefault(field, v)
    # «Ingresos de contratos» excluye intereses, primas o alquileres: si la empresa publica
    # también el total, manda el total.
    for tag in ("Revenues", "RevenuesNetOfInterestExpense"):
        for y, v in _annual_series(gaap.get(tag), "USD").items():
            if v > (by_year.get(y, {}).get("revenue") or 0):
                by_year.setdefault(y, {})["revenue"] = v
    # Bancos: ingresos = margen de intereses + resto de ingresos.
    for d in by_year.values():
        if d.get("netInterestIncome") is not None and d.get("nonInterestIncome") is not None:
            d["revenue"] = max(d.get("revenue") or 0, d["netInterestIncome"] + d["nonInterestIncome"])
    if facts.get("ifrs"):
        # IFRS lleva a financiación el alquiler y, a veces, los intereses: en us-gaap ya restan del flujo operativo.
        for d in by_year.values():
            if d.get("ocf") is not None:
                d["ocf"] -= abs(d.get("leasePrincipal") or 0) + abs(d.get("interestInFinancing") or 0)
    # Un ejercicio existe solo si tiene cuenta de resultados o flujo de caja. Sin esto, la
    # fecha de portada del 10-K o un balance suelto crean un «último año» vacío.
    by_year = {y: d for y, d in by_year.items() if any(k in d for k in FLOW_FIELDS)}

    for field, tags in SINGLE_TAG.items():
        series = [_annual_series(gaap.get(tag), "USD") for tag in tags]
        best = max(series, key=lambda s: sum(y in s for y in sorted(by_year)[-6:]))  # a igualdad, la primera
        for y, v in best.items():
            if y in by_year:
                by_year[y][field] = v

    splits = detect_splits(facts)
    eps = _annual_series(gaap.get("EarningsPerShareDiluted"), "USD/shares")
    for field in SHARE_FIELDS:
        for tag in CONCEPTS[field]:
            for y, (filed, _, v) in _annual_points(gaap.get(tag), "shares").items():
                if y not in by_year or field in by_year[y]:
                    continue
                shares = normalize_shares(v)
                if not shares:
                    continue
                ni = by_year[y].get("netIncome")
                if ni and abs(eps.get(y) or 0) >= 0.05:
                    shares = _fix_units(shares, ni / eps[y])
                by_year[y][field] = _adjust_for_splits(shares, filed, splits)
    return by_year


def latest_shares(facts: dict, years: dict[int, dict[str, float]]) -> dict | None:
    """Recuento de acciones más reciente (incluye 10-Q): {"value", "end", "filed"}.

    Prefiere la media diluida del último periodo; si no existe, la portada del informe.
    Descarta recuentos anteriores al último ejercicio (p. ej. un dato suelto de 2009)."""
    if not years:
        return None
    root = facts.get("facts") or {}
    last = max(years)
    splits = detect_splits(facts)
    reference = years[last].get("sharesDiluted") or years[last].get("sharesBasic")
    for tax, tag in (("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"),
                     ("dei", "EntityCommonStockSharesOutstanding")):
        entries = [e for e in (((root.get(tax) or {}).get(tag) or {}).get("units") or {}).get("shares") or []
                   if e.get("val") and e.get("end") and e.get("filed") and (_period_year(e["end"]) or 0) >= last]
        if not entries:
            continue
        # A igual cierre: el informe más reciente y, dentro de él, el periodo más corto.
        e = max(entries, key=lambda x: (x["end"], x["filed"], x.get("start") or ""))
        value = normalize_shares(e["val"])
        if value:
            value = _adjust_for_splits(value, e["filed"], splits)
            return {"value": _fix_units(value, reference), "end": e["end"], "filed": e["filed"]}
    return None


def merge_facts(old: dict, new: dict) -> dict:
    """Une companyfacts de un registrante predecesor con los de su sucesor."""
    out = {"entityName": new.get("entityName") or old.get("entityName"), "facts": {}}
    for src in (old, new):
        for tax, tags in (src.get("facts") or {}).items():
            for tag, data in tags.items():
                units = out["facts"].setdefault(tax, {}).setdefault(tag, {"units": {}})["units"]
                for unit, entries in (data.get("units") or {}).items():
                    units.setdefault(unit, []).extend(entries)
    return out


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


def compute_metrics(years: dict[int, dict[str, float]], shares_latest: dict | None = None) -> dict:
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
        # Sin resultado operativo publicado: EBIT = beneficio antes de impuestos + intereses.
        # Nunca el beneficio neto. El margen derivado no suma los intereses (criterio prudente
        # y razonable en financieras, donde el interés es un coste operativo).
        ebit = op_income = d.get("operatingIncome")
        pretax = d.get("pretaxIncome")
        if pretax is None and d.get("netIncome") is not None and d.get("tax") is not None:
            pretax = d["netIncome"] + d["tax"]  # identidad contable, salvo minoritarios
        if ebit is None and pretax is not None:
            op_income = pretax
            ebit = pretax + abs(d.get("interestExpense") or 0)
            row["ebitDerived"] = True
        ni = d.get("netIncome")
        equity = d.get("equity")
        assets = d.get("assets")
        debt = (d.get("ltDebt") or 0) + (d.get("stDebt") or 0) if (
            d.get("ltDebt") is not None or d.get("stDebt") is not None) else None
        total = d.get("debtTotal")
        if total is not None and (debt is None or total > 1.5 * debt):
            debt = total
        partial = d.get("debtPartial")
        if d.get("convertibleCurrent"):
            partial = (partial or 0) + d["convertibleCurrent"]
        if partial is not None and (debt is None or partial > 1.5 * debt):
            debt = partial
            row["debtIsPartial"] = True
        cash = d.get("cash") or 0
        ocf = d.get("ocf")
        capex = d.get("capex")
        sbc = d.get("sbc") or 0
        row["totalDebt"] = debt
        row["netDebt"] = (debt - cash) if debt is not None else None
        row["grossMargin"] = _safe_div(d.get("grossProfit"), rev)
        row["operatingMargin"] = _safe_div(op_income, rev)
        row["netMargin"] = _safe_div(ni, rev)
        # Con patrimonio negativo (recompras acumuladas), ROE y deuda/patrimonio carecen de sentido
        row["roe"] = _safe_div(ni, equity) if (equity is not None and equity > 0) else None
        row["roa"] = _safe_div(ni, assets)
        # ROIC ≈ NOPAT / capital invertido (deuda + patrimonio − caja)
        tax_rate = _safe_div(d.get("tax"), pretax)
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
        row["ebit"] = ebit
        dep = d.get("depreciation")
        # Sin amortización no hay EBITDA: suponerla 0 exagera el apalancamiento.
        row["ebitda"] = (ebit + dep) if (ebit is not None and dep is not None) else None
        cov = _safe_div(ebit, d.get("interestExpense"))
        row["interestCoverage"] = cov
        row["debtToEbitda"] = (_safe_div(debt, row["ebitda"])
                               if (row["ebitda"] is not None and row["ebitda"] > 0) else None)
        row["debtToEquity"] = _safe_div(debt, equity) if (equity is not None and equity > 0) else None
        # Sin dato de capex no hay FCF: suponer capex = 0 infla la caja del negocio.
        row["fcf"] = (ocf - capex) if (ocf is not None and capex is not None) else None
        # Owner earnings estilo Buffett: caja operativa menos capex y menos
        # retribución en acciones (coste real para el socio, aunque no sea caja).
        row["ownerEarnings"] = (row["fcf"] - sbc) if row["fcf"] is not None else None
        # Con pérdidas el cociente engaña (negativo / negativo = «buena» conversión).
        row["fcfConversion"] = _safe_div(row["fcf"], ni) if (ni is not None and ni > 0) else None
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
        # Ventana de años naturales: un dato de hace 8 años no cuenta como «últimos 5».
        return [r[field] for r in rows if r["year"] > rows[-1]["year"] - n and r.get(field) is not None]

    def frac_positive(field, n=5):
        vals = last_n(field, n)
        if not vals:
            return None
        return sum(1 for v in vals if v > 0) / len(vals)

    rev_vals = [(r["year"], r["revenue"]) for r in rows if r.get("revenue")]
    ni_vals = [(r["year"], r["netIncome"]) for r in rows if r.get("netIncome") is not None]
    span_rev = (rev_vals[-1][0] - rev_vals[0][0]) if len(rev_vals) >= 2 else 0
    # CAGR a 5 años: el punto de hace 5 años o, si falta, el más cercano (4 a 7 años).
    # Si el inicio o el final son pérdidas no hay tasa de crecimiento (None).
    def cagr_5(vals):
        if len(vals) < 2:
            return None
        target_year = vals[-1][0] - 5
        cand = [v for v in vals if target_year - 2 <= v[0] <= target_year + 1]
        if not cand:
            return None
        y0, v0 = min(cand, key=lambda v: abs(v[0] - target_year))
        n = vals[-1][0] - y0
        return _cagr(v0, vals[-1][1], n) if n > 0 else None

    shares = [(r["year"], r.get("sharesDiluted") or r.get("sharesBasic"))
              for r in rows if (r.get("sharesDiluted") or r.get("sharesBasic"))
              and r["year"] > rows[-1]["year"] - 6]
    shares_cagr = None
    if len(shares) >= 4:
        y0, v0 = shares[0]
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
        "netIncomeLast": ni_vals[-1][1] if ni_vals else None,
        "debtToEbitdaMedian5": _median(last_n("debtToEbitda", 5)),
        "debtToEbitdaLast": rows[-1].get("debtToEbitda") if rows else None,
        "interestCoverageMedian5": _median(last_n("interestCoverage", 5)),
        "debtToEquityLast": rows[-1].get("debtToEquity") if rows else None,
        "sbcToRevenueMedian5": _median(last_n("sbcToRevenue", 5)),
        "sharesCagr": shares_cagr,
        "sharesLatest": shares_latest,
        "latest": rows[-1] if rows else {},
        "ownerEarningsSeries": [(r["year"], r.get("ownerEarnings")) for r in rows if r.get("ownerEarnings") is not None],
        "fcfSeries": [(r["year"], r.get("fcf")) for r in rows if r.get("fcf") is not None],
    }
    return {"years": rows, "agg": agg}
