import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from buffett import data_sources as ds, engine, foreign, history, indicators, sectors, watchlist
from buffett.metrics import (compute_metrics, detect_splits, extract_years, latest_shares,
                             merge_facts, normalize_shares, pending_split_factor)
from buffett.scoring import score_company, scale
from buffett.valuation import dcf_per_share, implied_growth, intrinsic_range, sensitivity


def great_company_years():
    years = {}
    rev = 50_000_000_000.0
    for i, y in enumerate(range(2016, 2026)):
        rev *= 1.08
        years[y] = {
            "revenue": rev, "grossProfit": rev * 0.55,
            "operatingIncome": rev * 0.22, "netIncome": rev * 0.19,
            "pretaxIncome": rev * 0.22, "tax": rev * 0.03,
            "ocf": rev * 0.24, "capex": rev * 0.03, "sbc": rev * 0.005,
            "depreciation": rev * 0.02,
            "assets": rev * 0.9, "liabilities": rev * 0.35, "equity": rev * 0.55,
            "cash": rev * 0.15, "ltDebt": rev * 0.08, "stDebt": rev * 0.02,
            "interestExpense": rev * 0.004,
            "sharesDiluted": 1_000_000_000.0 * (0.99 ** i), "sharesBasic": 990_000_000.0,
        }
    return years


def bad_company_years():
    years = {}
    rev = 100_000_000_000.0
    for i, y in enumerate(range(2016, 2026)):
        rev *= (0.97 if i % 3 else 1.05)
        years[y] = {
            "revenue": rev, "grossProfit": rev * 0.18,
            "operatingIncome": rev * (0.03 if i % 2 else -0.02),
            "netIncome": rev * (0.01 if i % 2 else -0.015),
            "pretaxIncome": rev * 0.01, "tax": rev * 0.002,
            "ocf": rev * 0.02, "capex": rev * 0.05, "sbc": rev * 0.02,
            "depreciation": rev * 0.03,
            "assets": rev * 1.4, "liabilities": rev * 1.0, "equity": rev * 0.4,
            "cash": rev * 0.03, "ltDebt": rev * 0.6, "stDebt": rev * 0.2,
            "interestExpense": rev * 0.03,
            "sharesDiluted": 1_000_000_000.0 * (1.04 ** i),
        }
    return years


def test_scale_bounds():
    assert scale(0.12, [(0, 0), (0.12, 65), (0.25, 100)]) == 65
    assert scale(-1, [(0, 0), (1, 100)]) == 0
    assert scale(None, [(0, 0)]) is None


def test_great_company_scores_high():
    m = compute_metrics(great_company_years())
    assert m["agg"]["nYears"] == 10
    assert m["agg"]["fcfPositiveRatio5"] == 1.0
    r = score_company(m, price=150.0, sector="Tecnología")
    print("great:", r["score"], r["verdict"], r["subs"], r["valuation"]["marginOfSafetyLow"])
    assert r["score"] >= 70
    assert r["bucket"] in ("excelente", "interesante")
    assert r["valuation"]["range"] and r["valuation"]["range"]["valid"]


def test_bad_company_scores_low():
    m = compute_metrics(bad_company_years())
    r = score_company(m, price=50.0, sector="Industrial")
    print("bad:", r["score"], r["verdict"], r["subs"])
    assert r["score"] < 45


def test_dcf_monotonic_and_range():
    oe = [(y, 1000.0) for y in range(2020, 2026)]
    rng = intrinsic_range(oe, shares=100.0, revenue_cagr=0.05)
    assert rng["low"] < rng["base"] < rng["high"]
    assert dcf_per_share(-5, 100, 0.03, 0.09, 0.025) is None
    assert dcf_per_share(1000, 100, 0.03, 0.09, 0.025) > 0


def test_financial_sector_flagged():
    m = compute_metrics(great_company_years())
    r = score_company(m, price=40.0, sector="Financiero")
    assert any("financier" in x.lower() for x in r["tooHardReasons"])
    assert r["bucket"] != "excelente"


def test_extract_years_filters_q4_and_comparatives():
    facts = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            # Comparativo 2023 dentro del 10-K de fy=2024
                            {"form": "10-K", "fp": "FY", "fy": 2024, "start": "2023-01-01", "end": "2023-12-31", "filed": "2025-02-01", "val": 100.0},
                            # Anual 2024 real
                            {"form": "10-K", "fp": "FY", "fy": 2024, "start": "2024-01-01", "end": "2024-12-31", "filed": "2025-02-01", "val": 120.0},
                            # Desglose Q4 (3 meses) que antes pisaba el anual 2024
                            {"form": "10-K", "fp": "FY", "fy": 2024, "start": "2024-10-01", "end": "2024-12-31", "filed": "2025-02-01", "val": 32.0},
                            # Año fiscal 52/53 semanas que cierra el 3 de enero
                            {"form": "10-K", "fp": "FY", "fy": 2025, "start": "2024-12-30", "end": "2026-01-03", "filed": "2026-02-10", "val": 135.0},
                        ]
                    }
                }
            }
        }
    }
    yrs = extract_years(facts)
    assert yrs[2023]["revenue"] == 100.0
    assert yrs[2024]["revenue"] == 120.0
    assert yrs[2025]["revenue"] == 135.0


def test_negative_equity_and_negative_ebitda():
    # Patrimonio negativo (tipo MCD)
    yrs = great_company_years()
    for y in yrs:
        yrs[y]["equity"] = -5_000_000_000.0
    m = compute_metrics(yrs)
    assert m["agg"]["roeMedian5"] is None
    assert m["agg"]["debtToEquityLast"] is None

    # EBITDA negativo con deuda + cobertura de intereses = 0
    bad = bad_company_years()
    for y in bad:
        bad[y]["operatingIncome"] = -5_000_000_000.0
        bad[y]["depreciation"] = 1_000_000_000.0
        bad[y]["ltDebt"] = 20_000_000_000.0
        bad[y]["interestExpense"] = 1_000_000_000.0
    mb = compute_metrics(bad)
    assert mb["agg"]["debtToEbitdaMedian5"] is None
    rb = score_company(mb, price=20.0, sector="Industrial")
    assert any("EBITDA mediano negativo" in x for x in rb["risks"])
    assert any("Cobertura de intereses" in x for x in rb["risks"])

    # Cobertura exactamente 0.0 debe disparar alerta de riesgo
    zero_cov = great_company_years()
    for y in zero_cov:
        zero_cov[y]["operatingIncome"] = 0.0
        zero_cov[y]["interestExpense"] = 100_000_000.0
    mz = compute_metrics(zero_cov)
    rz = score_company(mz, price=40.0, sector="Industrial")
    assert any("Cobertura de intereses" in x for x in rz["risks"])


def test_shares_normalization_and_cagr():
    assert normalize_shares(716.4) == 716_400_000.0
    assert normalize_shares(1500.0) == 1_500_000_000.0
    assert normalize_shares(716_400.0) == 716_400_000.0
    yrs = great_company_years()
    # Simula cambio de unidades a millones en los últimos 3 años (caso MCD)
    yrs[2023]["sharesDiluted"] = 930.0
    yrs[2024]["sharesDiluted"] = 920.0
    yrs[2025]["sharesDiluted"] = 910.0
    m = compute_metrics(yrs)
    assert m["agg"]["sharesCagr"] is not None
    assert -0.05 < m["agg"]["sharesCagr"] < 0.0


def test_dcf_negative_recent_oe_invalid():
    oe = [(2018, 1000.0), (2019, 1100.0), (2020, 1200.0), (2021, -200.0), (2022, -300.0), (2023, -400.0)]
    rng = intrinsic_range(oe, shares=100.0, revenue_cagr=0.05)
    assert rng is not None and rng["valid"] is False


def test_non_contiguous_revenue_growth():
    yrs = great_company_years()
    del yrs[2020]
    m = compute_metrics(yrs)
    row_2021 = [r for r in m["years"] if r["year"] == 2021][0]
    assert "revenueGrowth" not in row_2021


# ---------- Datos reales de la SEC recortados (tests/fixtures/) ----------
def facts(name):
    return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text(encoding="utf-8"))


def real_metrics(f):
    years = extract_years(f)
    return compute_metrics(years, latest_shares(f, years))


def test_real_bkng_split_and_no_ghost_year():
    f = facts("BKNG")
    assert [round(x) for _, x in detect_splits(f)] == [25]
    m = real_metrics(f)
    # La portada del 10-K (feb-2026) no puede crear un ejercicio 2026 vacío
    assert m["agg"]["lastYear"] == 2025
    assert m["agg"]["latest"]["revenue"] and m["agg"]["latest"]["interestExpense"]
    assert 700e6 < m["agg"]["sharesLatest"]["value"] < 800e6
    assert -0.10 < m["agg"]["sharesCagr"] < 0  # recompras, no dilución
    v = score_company(m, 155.47, "Consumer Discretionary")["valuation"]
    assert v["pe"] > 20 and not v["perShareUnreliable"]


def test_real_split_after_last_filing():
    # Precio ya dividido 25:1 y SEC todavía con el recuento anterior
    m = compute_metrics(great_company_years())
    before = score_company(m, 150.0, "Tecnología")["valuation"]
    after = score_company(m, 150.0 / 25, "Tecnología", split_factor=25.0)["valuation"]
    assert abs(before["pe"] - after["pe"]) < 1e-6


def test_yahoo_spinoffs_are_not_splits():
    assert pending_split_factor([["2026-04-06", 25.0]], "2026-02-18") == 25.0
    assert pending_split_factor([["2026-01-06", 25.0]], "2026-02-18") == 1.0
    assert pending_split_factor([["2026-04-06", 1.054]], "2026-02-18") == 1.0


def test_real_eog_oil_capex():
    last = real_metrics(facts("EOG"))["agg"]["latest"]
    assert last["capex"] == 6115000000.0
    assert last["fcf"] == last["ocf"] - last["capex"]


def test_real_xom_predecessor():
    assert ds.PREDECESSOR_CIK[facts("XOM")["cik"]] == facts("XOM_predecesor")["cik"]
    assert real_metrics(facts("XOM"))["agg"]["nYears"] < 4
    m = real_metrics(merge_facts(facts("XOM_predecesor"), facts("XOM")))
    assert m["agg"]["nYears"] >= 5 and m["agg"]["sharesLatest"]["value"] > 3.5e9


def test_real_mcd_units_and_visa_stale_shares():
    m = real_metrics(facts("MCD"))
    assert 650e6 < m["agg"]["sharesLatest"]["value"] < 750e6
    assert -0.05 < m["agg"]["sharesCagr"] < 0
    # Visa: el único recuento sin desglose es de 2009; mejor s/d que usarlo
    m = real_metrics(facts("V"))
    assert m["agg"]["sharesLatest"] is None
    r = score_company(m, 429.4, "Financials")
    assert r["valuation"]["pe"] is None and r["dataQuality"]["level"] == "baja"
    assert r["bucket"] == "observar"


def test_real_consecutive_and_eps_splits():
    assert [x for _, x in detect_splits(facts("CPRT"))] == [2.0, 2.0]   # dos 2:1 seguidos
    assert [round(x) for _, x in detect_splits(facts("GOOG"))] == [20]  # solo visible en el BPA


def test_missing_capex_is_not_zero():
    yrs = great_company_years()
    for y in yrs:
        del yrs[y]["capex"]
    m = compute_metrics(yrs)
    assert m["agg"]["latest"]["fcf"] is None and m["agg"]["fcfSeries"] == []
    r = score_company(m, 150.0, "Tecnología")
    assert r["dataQuality"]["level"] == "baja" and r["bucket"] != "excelente"


def test_losses_do_not_help():
    yrs = great_company_years()
    for y in (2023, 2024, 2025):
        yrs[y].update(netIncome=-1e9, ocf=-1e9)
    m = compute_metrics(yrs)
    assert m["agg"]["latest"]["fcfConversion"] is None
    assert m["agg"]["netIncomeCagr5"] is None
    r = score_company(m, 40.0, "Industrial")
    assert r["subs"]["valoracion"] == 0.0


def test_ebit_fallback_never_net_income():
    yrs = great_company_years()
    for y in yrs:
        del yrs[y]["operatingIncome"]
    row = compute_metrics(yrs)["years"][-1]
    d = yrs[2025]
    assert abs(row["interestCoverage"] - (d["pretaxIncome"] + d["interestExpense"]) / d["interestExpense"]) < 1e-6
    del d["pretaxIncome"]  # se reconstruye como beneficio neto + impuestos
    assert abs(compute_metrics(yrs)["years"][-1]["ebit"] - (d["netIncome"] + d["tax"] + d["interestExpense"])) < 1
    del d["tax"]           # sin impuestos no se puede: s/d, nunca el beneficio neto
    assert compute_metrics(yrs)["years"][-1]["roic"] is None


def test_expensive_company_waits():
    r = score_company(compute_metrics(great_company_years()), 900.0, "Tecnología")
    assert r["subs"]["valoracion"] < 45
    assert r["bucket"] == "observar" and "esperar mejor precio" in r["verdict"]


def test_cagr_uses_five_years():
    m = compute_metrics(great_company_years())
    assert abs(m["agg"]["revenueCagr5"] - 0.08) < 1e-9
    yrs = great_company_years()
    yrs[2021]["revenue"] *= 2  # hace 4 años: no debe ser la base
    assert abs(compute_metrics(yrs)["agg"]["revenueCagr5"] - 0.08) < 1e-9


def test_presets_unique():
    assert len(engine.CURATED) == len({t for t, _ in engine.CURATED})


# ---------- Métodos por sector, DCF inverso e historial ----------
def test_classify():
    c = sectors.classify
    assert c("JPM", "Financials", "Diversified Banks") == "bank"
    assert c("V", "Financials", "Transaction & Payment Processing Services") == "industrial"
    assert c("CB", "Financials", "Property & Casualty Insurance") == "insurer"
    assert c("BRO", "Financials", "Insurance Brokers") == "industrial"
    assert c("PLD", "Real Estate", "Industrial REITs") == "reit"
    assert c("CBRE", "Real Estate", "Real Estate Services") == "industrial"
    assert c("X", "", "", 6022) == "bank" and c("X", "", "", 6798) == "reit" and c("X", "", "", 7372) == "industrial"
    # Los presets propios deben clasificar igual que con los datos de Wikipedia
    kinds = {u["ticker"]: c(u["ticker"], u["sector"], u["subIndustry"]) for u in engine.curated_universe()}
    assert kinds["MA"] == kinds["BLK"] == "industrial" and kinds["AXP"] == "bank" and kinds["AMT"] == "reit"


def bank_years():
    return {y: {"revenue": 10e9 * 1.05 ** i, "netIncome": 1.5e9 * 1.05 ** i, "equity": 11e9 * 1.05 ** i,
                "preferred": 1e9 * 1.05 ** i, "assets": 110e9 * 1.05 ** i, "ocf": 9e9, "capex": 1e8,
                "sharesDiluted": 100e6} for i, y in enumerate(range(2016, 2026))}


def test_bank_uses_book_value_not_cash_flow():
    m = compute_metrics(bank_years())
    r = score_company(m, 150.0, kind="bank")
    v, s = r["valuation"], r["sectorMetrics"]
    assert v["range"]["method"] == "roe_pb" and v["fcfYieldNorm"] is None and v["sensitivity"] is None
    assert 0.14 < s["roeCommonMedian5"] < 0.155 and abs(s["equityToAssets"] - 0.10) < 1e-9
    assert v["range"]["low"] < v["range"]["base"] < v["range"]["high"]
    # El ROE implícito al precio del escenario central es el ROE usado
    assert abs(sectors.implied_roe(v["range"]["base"], s["bookValuePerShare"]) - v["range"]["roeUsed"]) < 1e-9
    assert score_company(m, 70.0, kind="bank")["bucket"] == "interesante"  # nunca «excelente»
    split = score_company(m, 15.0, kind="bank", split_factor=10.0)["valuation"]
    assert abs(split["priceToBook"] - v["priceToBook"]) < 1e-9


def test_reit_ffo_excludes_gains():
    yrs = {y: {"revenue": 1e9, "netIncome": 5e8, "depreciation": 3e8, "propertyGains": 2e8, "assets": 9e9, "equity": 4e9,
               "ocf": 6e8, "sharesDiluted": 100e6, "dividendsPaid": 4e8, "pretaxIncome": 5e8, "interestExpense": 1e8,
               "ltDebt": 3e9} for y in range(2016, 2026)}
    r = score_company(compute_metrics(yrs), 90.0, kind="reit")
    assert r["sectorMetrics"]["ffo"] == 6e8 and abs(r["valuation"]["priceToFfo"] - 15) < 1e-9
    assert not r["valuation"]["range"]["valid"] and r["bucket"] != "excelente"
    for y in yrs:
        del yrs[y]["depreciation"]
    r = score_company(compute_metrics(yrs), 90.0, kind="reit")
    assert r["valuation"]["priceToFfo"] is None and r["dataQuality"]["level"] == "baja"


def test_implied_growth_inverts_dcf():
    price = dcf_per_share(1e9, 1e8, 0.06, 0.09, 0.025)
    assert abs(implied_growth(price, 1e9, 1e8) - 0.06) < 1e-6
    grid = sensitivity(1e9, 1e8)
    assert abs(grid["values"][3][1] - dcf_per_share(1e9, 1e8, 0.07, 0.09, 0.025)) < 1e-9
    assert implied_growth(price, -1, 1e8) is None and sensitivity(-1, 1e8) is None


def test_history_changes():
    def scan(date, bucket, mos, price):
        return {"generatedAt": date, "preset": "x", "results": [
            {"ticker": "AAA", "name": "A", "status": "ok", "score": 60, "bucket": bucket, "verdict": bucket,
             "price": price, "valuation": {"marginOfSafetyLow": mos}}, {"ticker": "BAD", "status": "error"}]}
    original = history.DIR
    with tempfile.TemporaryDirectory() as d:
        history.DIR = Path(d)
        try:
            first = scan("2026-01-01T10:00:00", "observar", -0.1, 100.0)
            assert history.changes(first)["compared"] == 0
            history.save(first)
            (Path(d) / "snap_roto.json").write_text("{", encoding="utf-8")
            assert history.changes(scan("2026-01-02T10:00:00", "observar", -0.1, 99.0))["items"] == []
            second = scan("2026-02-01T10:00:00", "interesante", 0.1, 80.0)
            ch = history.changes(second)
            assert ch["items"][0]["reasons"] == ["veredicto", "margen_positivo", "caida_precio"]
            assert not ch["methodChanged"]
            history.save(second)
            assert [s["price"] for s in history.series("AAA")] == [100.0, 80.0] and history.series("BAD") == []
        finally:
            history.DIR = original


def cyclical_years(margins):
    return {2026 - len(margins) + i: {
        "revenue": 10e9, "grossProfit": 4e9, "operatingIncome": 10e9 * m, "pretaxIncome": 10e9 * m, "tax": 2e9 * m,
        "netIncome": 8e9 * m, "ocf": 9e9 * m + 5e8, "capex": 5e8, "sbc": 1e7, "depreciation": 5e8, "assets": 12e9,
        "equity": 8e9, "cash": 1e9, "ltDebt": 1e9, "interestExpense": 5e7, "sharesDiluted": 100e6}
        for i, m in enumerate(margins)}


def test_cyclical_peak_is_not_cheap():
    peak = compute_metrics(cyclical_years([0.08, 0.10, 0.10, 0.02, 0.10, 0.12, 0.10, 0.30, 0.32, 0.30]))
    general, cyc = (score_company(peak, 200.0, kind=k) for k in ("industrial", "cyclical"))
    assert cyc["sectorMetrics"]["phase"] == "alta"
    assert abs(general["valuation"]["pe"] - 200 / 24) < 1e-6  # parece barata con el beneficio del pico
    assert abs(cyc["valuation"]["pe"] - 200 / 8) < 1e-6       # a mitad de ciclo (10 %) no lo es
    assert cyc["subs"]["valoracion"] < general["subs"]["valoracion"]
    assert any("Parte alta del ciclo" in x for x in cyc["risks"])


def test_cyclical_trough_does_not_assume_recovery():
    trough = compute_metrics(cyclical_years([0.20] * 7 + [0.05] * 3))
    r = score_company(trough, 200.0, kind="cyclical")
    assert r["sectorMetrics"]["phase"] == "baja"
    assert abs(r["valuation"]["pe"] - 200 / 4) < 1e-6
    cheap = score_company(trough, 20.0, kind="cyclical")
    assert cheap["score"] >= 75 and cheap["bucket"] == "interesante"  # en un valle, nunca «excelente»
    mid = score_company(compute_metrics(cyclical_years([0.2] * 10)), 100.0, kind="cyclical")
    assert mid["bucket"] == "excelente"


def test_cyclical_short_history_and_classification():
    r = score_company(compute_metrics(cyclical_years([0.1] * 5)), 200.0, kind="cyclical")
    assert r["sectorMetrics"] == {} and any("7 años" in x for x in r["dataQuality"]["minor"])
    c = sectors.classify
    assert c("DHI", "Consumer Discretionary", "Homebuilding") == c("X", "", "", 1531) == "homebuilder"
    assert c("X", "", "", 1311) == c("RCL", "", "Hotels") == "cyclical"
    assert c("KMI", "Energy", "Oil & Gas Storage & Transportation") == "industrial"
    kinds = {u["ticker"]: c(u["ticker"], u["sector"], u["subIndustry"]) for u in engine.curated_universe()}
    assert kinds["EOG"] == kinds["CAT"] == "cyclical" and kinds["KO"] == "industrial"


def utility_years():
    return {y: {"revenue": 10e9 * 1.04 ** i, "operatingIncome": 2.4e9 * 1.05 ** i, "netIncome": 1.1e9 * 1.05 ** i,
                "pretaxIncome": 1.4e9 * 1.05 ** i, "tax": 3e8, "ocf": 3e9 * 1.05 ** i, "capex": 5e9 * 1.05 ** i,
                "depreciation": 1.3e9 * 1.05 ** i, "assets": 45e9 * 1.05 ** i, "equity": 10.5e9 * 1.05 ** i,
                "ltDebt": 17e9 * 1.05 ** i, "interestExpense": 8e8 * 1.05 ** i, "dividendsPaid": 7e8 * 1.05 ** i,
                "sharesDiluted": 200e6} for i, y in enumerate(range(2016, 2026))}


def test_utility_negative_fcf_is_not_penalized():
    m = compute_metrics(utility_years())
    assert m["agg"]["fcfPositiveRatio5"] == 0
    general, u = (score_company(m, 100.0, kind=k) for k in ("industrial", "utility"))
    assert u["subs"]["consistenciaOwner"] > 80 > general["subs"]["consistenciaOwner"]
    assert not any("flujo de caja libre" in x for x in u["risks"])
    assert u["valuation"]["range"]["method"] == "roe_pb" and u["valuation"]["fcfYieldNorm"] is None
    assert abs(u["sectorMetrics"]["epsCagr"] - 0.05) < 0.001
    assert score_company(m, 60.0, kind="utility")["bucket"] == "interesante"  # nunca «excelente»
    # Una utility cara sigue siendo cara
    assert "esperar mejor precio" in score_company(m, 300.0, kind="utility")["verdict"]


def test_utility_classification():
    c = sectors.classify
    assert c("DUK", "Utilities", "Electric Utilities") == c("X", "", "", 4911) == c("X", "Utilities") == "utility"
    assert c("VST", "Utilities", "Electric Utilities") == c("NRG", "Utilities", "Independent Power Producers & Energy Traders") == "cyclical"


def test_missing_depreciation_is_not_zero():
    yrs = great_company_years()
    del yrs[2025]["depreciation"]
    m = compute_metrics(yrs)
    assert m["agg"]["latest"]["ebitda"] is None and m["agg"]["latest"]["ebit"] is not None
    q = score_company(m, 150.0, "Tecnología")["dataQuality"]
    assert not q["critical"] and any("amortización" in x for x in q["minor"])


def builder_years(bust):
    """18 años; con bust, 2008-2010 en pérdidas y patrimonio que cae."""
    equity, out = 12e9, {}
    for y in range(2008, 2026):
        ni = -2.5e9 if bust and y <= 2010 else 1e9
        equity += ni - (0.6e9 if ni > 0 else 0)
        out[y] = {"revenue": 10e9, "netIncome": ni, "tax": 0.25e9 if ni > 0 else 0, "equity": equity, "assets": equity * 1.6,
                  "cash": 1e9, "ltDebt": 40e6, "debtTotal": 2e9, "interestExpense": 1e6, "interestIncurred": 100e6,
                  "ocf": 1.1e9, "capex": 0.1e9, "depreciation": 0.1e9, "sbc": 1e7, "sharesDiluted": 100e6}
    return out


def test_homebuilder_uses_the_2008_bust():
    bust, calm = (score_company(compute_metrics(builder_years(b)), 100.0, kind="homebuilder") for b in (True, False))
    m = bust["sectorMetrics"]
    assert m["coversBust"] and m["worstRoeYear"] in (2008, 2009, 2010) and m["worstRoe"] < -0.2
    assert m["roeLong"] < calm["sectorMetrics"]["roeLong"]
    assert bust["subs"]["consistenciaOwner"] < calm["subs"]["consistenciaOwner"]
    assert any("ROE cayó" in x for x in bust["risks"])
    # Cara frente al valor contable: no puede ser «excelente» aunque el P/E sea bajo
    recent = {y: v for y, v in builder_years(False).items() if y >= 2014}
    r = score_company(compute_metrics(recent), 60.0, kind="homebuilder")
    assert not r["sectorMetrics"]["coversBust"] and r["bucket"] != "excelente"


def test_partial_debt_and_missing_pretax():
    row = compute_metrics(builder_years(False))["years"][-1]
    assert row["totalDebt"] == 2e9                      # 40 M$ era solo una parte
    assert row["ebit"] == 1e9 + 0.25e9 + 1e6 and row["ebitDerived"]
    r = score_company(compute_metrics(builder_years(False)), 100.0, kind="homebuilder")
    assert "sin resultado operativo" not in r["dataQuality"]["critical"]
    p = builder_years(False)
    del p[2025]["debtTotal"]
    p[2025]["debtPartial"] = 1.5e9
    q = score_company(compute_metrics(p), 100.0, kind="homebuilder")["dataQuality"]
    assert any("deuda parcial" in x for x in q["minor"])
    y = great_company_years()
    y[2025]["debtTotal"] = (y[2025].get("ltDebt") or 0) * 1.1  # diferencia menor: manda el desglose
    assert compute_metrics(y)["years"][-1]["totalDebt"] == compute_metrics(great_company_years())["years"][-1]["totalDebt"]


def test_hidden_debt_blocks_excellent_but_no_debt_does_not():
    def run(**last):
        y = great_company_years()
        for d in y.values():
            for k in ("ltDebt", "stDebt"):
                d.pop(k, None)
        y[2025].pop("interestExpense", None)
        y[2025].update(last)
        return score_company(compute_metrics(y), 100.0, "Tecnología")
    clean = run()                                   # sin deuda y sin indicios: no se penaliza
    assert clean["bucket"] == "excelente" and clean["dataQuality"]["critical"] == []
    hidden = run(debtEvidence=great_company_years()[2025]["assets"] * 0.03)
    assert hidden["bucket"] != "excelente" and hidden["subs"]["balance"] is None
    assert any("tiene deuda" in x for x in hidden["dataQuality"]["critical"])
    assert run(debtPartial=0.0, convertibleCurrent=350e6)["dataQuality"]["critical"] == []
    y = great_company_years()
    y[2025].update(ltDebt=None, stDebt=None, debtPartial=0.0, convertibleCurrent=350e6)
    assert compute_metrics(y)["years"][-1]["totalDebt"] == 350e6
    known = run(debtPartial=1e6, debtEvidence=1e12)  # hay saldo: no está oculta
    assert not known["dataQuality"]["critical"]


def test_indicators_moat_and_retained_dollar():
    rows = compute_metrics(great_company_years())["years"]
    assert indicators.moat_trend(rows, "industrial")["status"] == "estable"
    worse = great_company_years()
    for y in (2023, 2024, 2025):
        worse[y]["operatingIncome"] *= 0.6
        worse[y]["grossProfit"] *= 0.8
    rows = compute_metrics(worse)["years"]
    assert indicators.moat_trend(rows, "industrial")["status"] == "se estrecha"
    assert indicators.moat_trend(rows, "cyclical")["status"] is None
    assert indicators.moat_trend(rows[-5:], "industrial")["status"] is None

    def retained(**extra):
        ys = great_company_years()
        for i, d in enumerate(ys.values()):
            d["netIncome"] = 100.0 + 10 * i
            d.update({k: f(i) for k, f in extra.items()})
        return indicators.retained_dollar(compute_metrics(ys)["years"], "industrial")
    r = retained(dividendsPaid=lambda i: 50.0)      # gana 980 y reparte 350 en 7 años; mejora 70
    assert abs(r["return"] - 70 / 630) < 1e-9 and r["status"] == "suficiente" and "recompras" in r["note"]
    assert retained(dividendsOther=lambda i: 50.0)["return"] == r["return"]
    assert retained(dividendsPaid=lambda i: 100.0 + 10 * i)["status"] == "reparte casi todo"
    assert retained(dividendsPaid=lambda i: None if i == 5 else 50.0)["status"] is None  # un hueco no es 0
    assert retained(dividendsPaid=lambda i: None if i < 5 else 50.0)["status"]           # empezó a pagar


def test_indicators_owner_earnings_and_buybacks():
    ys = great_company_years()
    for d in ys.values():
        d["capex"], d["buybacks"] = d["revenue"] * 0.06, d["revenue"] * 0.05
    m = compute_metrics(ys)
    o = indicators.maintenance_earnings(m["years"], "industrial", 1e12)
    assert abs(o["growthShare"] - 2 / 3) < 1e-9 and o["maintenance"] > o["strict"] > 0
    assert indicators.maintenance_earnings(m["years"], "bank", 1e12)["status"] is None
    val = {"range": {"valid": True, "low": 50, "base": 80, "high": 100}}
    run = lambda p, cagr=-0.02: indicators.buyback_price(m["years"], "industrial", val, [p] * 52, cagr, 1e11)
    assert run(120)["status"] == "por encima del valor optimista" and run(60)["status"] == "por debajo del valor central"
    assert run(60, 0.01)["offsetsDilution"] and not run(60)["offsetsDilution"]
    # Informativos: la puntuación no los conoce
    assert "indicators" not in score_company(m, 100.0, "Tecnología")


def ifrs_facts(currency="EUR"):
    def money(base, start=True, unit=currency):
        rows = [{"end": f"{y}-12-31", "val": base * 1.05 ** (y - 2018), "form": "20-F", "fp": "FY", "filed": f"{y + 1}-03-01",
                 **({"start": f"{y}-01-01"} if start else {})} for y in range(2018, 2026)]
        return {"units": {unit: rows}}
    tags = {"Revenue": money(100e9), "DepreciationAndAmortisationExpense": money(4e9), "ProfitLossFromOperatingActivities": money(20e9), "ProfitLossAttributableToOwnersOfParent": money(15e9),
            "ProfitLossBeforeTax": money(19e9), "IncomeTaxExpenseContinuingOperations": money(4e9),
            "CashFlowsFromUsedInOperatingActivities": money(22e9), "PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities": money(2e9),
            "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": money(3e9), "Assets": money(120e9, False),
            "EquityAttributableToOwnersOfParent": money(60e9, False), "LongtermBorrowings": money(10e9, False),
            "AdjustedWeightedAverageShares": {"units": {"shares": [{**e, "val": 2e9} for e in money(1)["units"][currency]]}},
            "DilutedEarningsLossPerShare": money(7.5, unit=f"{currency}/shares")}
    # Traducción de cortesía a dólares del último año: no debe mezclarse con la serie
    tags["Revenue"]["units"]["USD"] = [{**tags["Revenue"]["units"][currency][-1], "val": 999e9}]
    return {"entityName": "X", "facts": {"ifrs-full": tags}}


def test_ifrs_and_currency():
    facts = ifrs_facts()
    info = foreign.describe(facts)
    assert (info["standard"], info["currency"], info["form"], info["lastEnd"]) == ("IFRS", "EUR", "20-F", "2025-12-31")
    base = extract_years(foreign.usd_view(facts, info, 1.0))
    usd = extract_years(foreign.usd_view(facts, info, 1.1))
    assert len(usd) == 8 and abs(usd[2025]["revenue"] / base[2025]["revenue"] - 1.1) < 1e-9 and base[2025]["revenue"] < 200e9
    assert abs(base[2018]["ocf"] - 20e9) < 1                                # menos los alquileres
    assert usd[2025]["sharesDiluted"] == 2e9
    m0, m1 = compute_metrics(base)["agg"], compute_metrics(usd)["agg"]
    for k in ("roicMedian5", "revenueCagr5", "debtToEbitdaMedian5"):        # los ratios no dependen del cambio
        assert abs(m0[k] - m1[k]) < 1e-9
    us = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [{"end": "2025-12-31", "val": 1, "form": "10-K", "filed": "2026-02-01"}]}}}}}
    assert foreign.describe(us) is None                                      # las de EE. UU. no pasan por aquí


def test_adr_ratio_from_cover():
    act = "registered pursuant to Section 12(b) of the Act: {} Securities registered pursuant to Section 12(g) of the Act: None {}"
    r = lambda cover, body="": foreign.adr_ratio(act.format(cover, body))
    assert r("American Depositary Shares, each representing five ordinary shares HSBC NYSE") == 5
    assert r("American Depositary Shares, each representing one-half of one ordinary share, par value €2") == 0.5
    assert r("American Depositary Shares each representing 1 share NVS") == 1
    assert r("Class A ordinary shares NU New York Stock Exchange") == 1
    assert r("Common Shares, par value NT$10.00 each* TSM NYSE", "Each ADS represents five common shares. ADS " * 3) == 5
    assert r("American Depositary Shares BP NYSE", "Each ADS represents six shares. One holder of ADSs represents 1 vote") == 6
    assert r("American Depositary Shares X NYSE") is None                    # no se inventa
    assert r("Common Shares TSM NYSE", "ADS " * 50) is None


def test_adr_changes_value_per_listed_share():
    m = compute_metrics(great_company_years())
    one, five = (score_company(m, 500.0, "Tecnología", f)["valuation"] for f in (1.0, 1 / 5))
    assert abs(five["range"]["base"] / one["range"]["base"] - 5) < 1e-6 and abs(one["pe"] / five["pe"] - 5) < 1e-6
    unknown = {"standard": "IFRS", "currency": "EUR", "sharesPerListed": None, "lastEnd": "2015-12-31"}
    notes = engine._foreign_notes(unknown)
    assert len(notes["critical"]) == 2 and len(notes["minor"]) == 2
    r = score_company({**m, "notes": notes}, None, "Tecnología")
    assert r["bucket"] != "excelente" and r["dataQuality"]["level"] == "baja" and r["valuation"]["pe"] is None


def test_accounting_flags():
    def run(change=None, kind="industrial"):
        ys = great_company_years()
        for y, d in ys.items():
            d.update(receivables=d["revenue"] * 0.10, inventory=d["revenue"] * 0.08, goodwill=d["assets"] * 0.05)
            if change:
                change(y, d)
        return indicators.accounting_flags(compute_metrics(ys)["years"], kind)
    keys = lambda r: [f["key"] for f in r["flags"]]
    assert run()["status"] == "sin alertas" and len(run()["checked"]) == 4
    assert keys(run(lambda y, d: d.update(receivables=d["revenue"] * 0.16) if y >= 2024 else None)) == ["receivables"]
    assert keys(run(lambda y, d: d.update(receivables=d["revenue"] * 0.16) if y == 2025 else None)) == []  # un cierre suelto
    land = lambda y, d: d.update(inventory=d["revenue"] * 0.2) if y >= 2024 else None
    assert keys(run(land)) == ["inventory"] and run(land, "homebuilder")["status"] is None
    assert keys(run(lambda y, d: d.update(ocf=d["netIncome"] * 0.5))) == ["cash"]
    assert keys(run(lambda y, d: d.update(goodwill=d["assets"] * 0.5, operatingIncome=d["revenue"] * 0.03))) == ["goodwill"]
    assert run(kind="bank")["status"] is None


def test_single_tag_series_do_not_mix():
    def tag(years, val):
        return {"units": {"USD": [{"end": f"{y}-12-31", "val": val, "form": "10-K", "fp": "FY", "filed": f"{y + 1}-02-01"} for y in years]}}
    flow = {"units": {"USD": [{"start": f"{y}-01-01", "end": f"{y}-12-31", "val": 100, "form": "10-K", "fp": "FY",
                               "filed": f"{y + 1}-02-01"} for y in range(2018, 2026)]}}
    facts = {"facts": {"us-gaap": {"Revenues": flow, "AccountsReceivableNetCurrent": tag(range(2018, 2022), 10),
                                   "ReceivablesNetCurrent": tag(range(2019, 2026), 30)}}}
    years = extract_years(facts)
    assert {d.get("receivables") for d in years.values()} == {None, 30.0}


def test_watchlist_file_and_api():
    import threading
    import urllib.error
    import urllib.request
    import app
    old = watchlist.PATH
    with tempfile.TemporaryDirectory() as tmp:
        watchlist.PATH = Path(tmp) / "watchlist.json"
        server = app.Server(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(body=None, ctype="application/json"):
            req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/watchlist",
                                         data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": ctype})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read()).get("tickers")
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, None
        try:
            assert call() == (200, []) and not watchlist.PATH.exists()
            assert call({"add": ["ko", "BRK-B", "KO", "<b>", 7, ""]}) == (200, ["KO", "BRK-B"])
            assert call({"add": ["V"]}) == (200, ["KO", "BRK-B", "V"])  # no pisa lo que añadió otra pestaña
            assert call({"remove": ["KO"]}) == (200, ["BRK-B", "V"]) and call() == (200, ["BRK-B", "V"])
            assert call({"add": "AAPL"}) == (200, ["BRK-B", "V"])
            assert call({"add": ["AAPL"]}, "text/plain")[0] == 415
            watchlist.PATH.write_text("{roto", encoding="utf-8")
            assert call()[0] == 500 and call({"add": ["AAPL"]})[0] == 500
            assert watchlist.PATH.read_text(encoding="utf-8") == "{roto"  # un archivo dañado no se machaca
        finally:
            server.shutdown()
            server.server_close()
            watchlist.PATH = old


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
    print(f"OK todos los tests ({len(tests)}/{len(tests)})")
