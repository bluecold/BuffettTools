"""Emisores extranjeros (20-F / 40-F): cuentas en IFRS, moneda distinta del dólar y ADR.

`usd_view` traduce el XBRL a la forma que ya entiende metrics.py (etiquetas de acciones us-gaap y unidad
«USD»). Todos los años se convierten al tipo de cambio ACTUAL: así el crecimiento es el de su moneda.
"""
from __future__ import annotations

import collections
import re

ANNUAL_FORMS = ("10-K", "10-K/A", "20-F", "40-F", "10-K405")

IFRS_CONCEPTS: dict[str, list[str]] = {
    "revenue": ["Revenue", "RevenueFromContractsWithCustomers", "RevenueFromSaleOfGoods", "RevenueFromInterest"],
    "grossProfit": ["GrossProfit"],
    "operatingIncome": ["ProfitLossFromOperatingActivities"],
    "netIncome": ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "pretaxIncome": ["ProfitLossBeforeTax"],
    "tax": ["IncomeTaxExpenseContinuingOperations"],
    "ocf": ["CashFlowsFromUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
              "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets",
              "PurchaseOfOtherLongtermAssetsClassifiedAsInvestingActivities"],  # Shell
    "sbc": ["AdjustmentsForSharebasedPayments", "ExpenseFromSharebasedPaymentTransactionsWithEmployees"],
    "depreciation": ["DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense",
                     "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
                     "AdjustmentsForDepreciationAndAmortisationExpenseAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
                     "AdjustmentsForDepreciationExpense", "DepreciationExpense",
                     "DepreciationPropertyPlantAndEquipmentIncludingRightofuseAssets", "DepreciationPropertyPlantAndEquipment"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "equity": ["EquityAttributableToOwnersOfParent", "Equity"],
    "cash": ["CashAndCashEquivalents"],
    "ltDebt": ["LongtermBorrowings"],
    "stDebt": ["CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings", "CurrentPortionOfLongtermBorrowings",
               "ShorttermBorrowings"],
    "debtTotal": ["Borrowings"],
    "debtPartial": ["BondsIssued"],
    "debtEvidence": ["ProceedsFromNoncurrentBorrowings", "ProceedsFromBorrowingsClassifiedAsFinancingActivities"],
    "interestExpense": ["InterestExpense", "FinanceCosts", "InterestPaidClassifiedAsOperatingActivities",
                        "InterestPaidClassifiedAsFinancingActivities"],
    "dividendsPaid": ["DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities",
                      "DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid"],
    "buybacks": ["PaymentsToAcquireOrRedeemEntitysShares", "PurchaseOfTreasuryShares"],
    # En us-gaap estos pagos ya están dentro del flujo operativo; en IFRS van a financiación.
    "leasePrincipal": ["PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities"],
    "interestInFinancing": ["InterestPaidClassifiedAsFinancingActivities"],
}
# Nombres us-gaap que metrics.py busca para acciones, BPA y splits.
_RENAME = {"AdjustedWeightedAverageShares": "WeightedAverageNumberOfDilutedSharesOutstanding",
           "WeightedAverageShares": "WeightedAverageNumberOfSharesOutstandingBasic",
           "DilutedEarningsLossPerShare": "EarningsPerShareDiluted",
           "NumberOfSharesOutstanding": "CommonStockSharesOutstanding"}
_ANCHORS = ("Assets", "NetIncomeLoss", "ProfitLoss", "StockholdersEquity", "Equity")


def _annual(tags: dict):
    """(moneda, entrada) de los informes anuales en las partidas principales."""
    for tag in _ANCHORS:
        for unit, entries in ((tags.get(tag) or {}).get("units") or {}).items():
            for e in entries:
                if len(unit) == 3 and e.get("form") in ANNUAL_FORMS and e.get("end"):
                    yield unit, e


def describe(facts: dict) -> dict | None:
    """Norma contable, moneda, último cierre y formulario; None si es un emisor normal (us-gaap, USD, 10-K)."""
    root = facts.get("facts") or {}
    ends = {tax: max((e["end"] for _, e in _annual(root.get(tax) or {})), default="") for tax in ("us-gaap", "ifrs-full")}
    tax = "ifrs-full" if ends["ifrs-full"] > ends["us-gaap"] else "us-gaap"
    rows = list(_annual(root.get(tax) or {}))
    if not rows:
        return None
    last = ends[tax]
    recent = f"{int(last[:4]) - 2}{last[4:]}"
    # Los informes añaden una «traducción de cortesía» a dólares de un solo año: manda la moneda más usada.
    currency = collections.Counter(u for u, e in rows if e["end"] >= recent).most_common(1)[0][0]
    form = max((e for _, e in rows), key=lambda e: (e.get("filed") or "", e["end"]))["form"]
    if tax == "us-gaap" and currency == "USD" and form.startswith("10-K"):
        return None
    return {"standard": "IFRS" if tax == "ifrs-full" else "US GAAP", "currency": currency, "form": form, "lastEnd": last}


def usd_view(facts: dict, info: dict, fx: float) -> dict:
    """companyfacts con una sola norma, importes en USD y nombres de acciones us-gaap."""
    root = facts.get("facts") or {}
    ifrs, cur = info["standard"] == "IFRS", info["currency"]
    out = {}
    for tag, data in (root.get("ifrs-full" if ifrs else "us-gaap") or {}).items():
        units = {}
        for unit, entries in (data.get("units") or {}).items():
            if unit in (cur, f"{cur}/shares"):
                units[unit.replace(cur, "USD")] = entries if fx == 1 else [{**e, "val": e["val"] * fx} for e in entries]
            elif unit == "shares":
                units[unit] = entries
        if units:
            out[_RENAME.get(tag, tag) if ifrs else tag] = {"units": units}
    return {**facts, "ifrs": ifrs, "facts": {"us-gaap": out, "dei": root.get("dei") or {}}}


_WORDS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                     "sixteen seventeen eighteen nineteen twenty".split(), 1)}
_WORDS.update({"twenty-five": 25, "thirty": 30, "forty": 40, "fifty": 50, "one hundred": 100})
_FRACTIONS = {"half": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5, "eighth": 8, "tenth": 10}
_NUM = (r"(?P<frac>one[- ](?:half|third|quarter|fourth|fifth|eighth|tenth))|(?P<slash>\d+\s*/\s*\d+)|(?P<num>\d+(?:\.\d+)?)"
        r"|(?P<word>one hundred|twenty-five|" + "|".join(sorted((w for w in _WORDS if " " not in w and "-" not in w), key=len, reverse=True)) + ")")
_REPRESENTS = re.compile(r"(?:American Depositary (?:Shares?|Receipts?)|\bADSs?|\bADRs?)\b.{0,160}?\brepresent(?:s|ing|ed)?"
                         r"(?: by)?(?: the right to receive)?(?: an interest in)?\s+(?:" + _NUM + r")\b(?!\s*(?:%|per ?cent|million|billion))", re.I)

# Frase inequívoca en el cuerpo del informe: «Each ADS represents five common shares».
_EACH = re.compile(r"\b(?:each|one)\s+(?:\w+\s+)?(?:American Depositary (?:Share|Receipt)|ADS|ADR)s?\b(?:\s*\([^)]{0,40}\))?"
                   r"\s*represent(?:s|ing)?\s+(?:" + _NUM + r")\b", re.I)
_MENTIONS = re.compile(r"\bADSs?\b|American Depositary")


def adr_ratio(text: str) -> float | None:
    """Acciones ordinarias por título cotizado, según la portada del 20-F. 1 = acción directa; None = no consta."""
    start = re.search(r"12\(\s*b\s*\) of the (?:Securities Exchange )?Act", text, re.I)
    if not start:
        return None
    section = text[start.start():]
    end = re.search(r"12\(\s*g\s*\) of the (?:Securities Exchange )?Act", section, re.I)
    section = section[:min(end.start() if end else 3000, 6000)]
    m = _REPRESENTS.search(section)
    if not m:
        found = {_number(x) for x in _EACH.finditer(text)}
        if found:
            return found.pop() if len(found) == 1 else None  # si el informe da varias cifras, no se elige
        # La portada de TSMC no menciona sus ADS: solo es acción directa si el informe apenas los nombra.
        listed = re.search(r"deposit[ao]ry|\bADSs?\b|\bADRs?\b", section, re.I)
        return 1.0 if not listed and len(_MENTIONS.findall(text)) <= 20 else None
    return _number(m)


def _number(m) -> float:
    if m["frac"]:
        return 1 / _FRACTIONS[re.split(r"[- ]", m["frac"].lower())[1]]
    if m["slash"]:
        a, b = m["slash"].split("/")
        return int(a) / int(b)
    return float(m["num"]) if m["num"] else float(_WORDS[m["word"].lower()])
