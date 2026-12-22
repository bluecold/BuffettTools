import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from buffett import data_sources as ds, engine
from buffett.metrics import (compute_metrics, detect_splits, extract_years, latest_shares,
                             merge_facts, normalize_shares)
from buffett.scoring import score_company, scale
from buffett.valuation import intrinsic_range, dcf_per_share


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
    del d["pretaxIncome"]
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


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
    print(f"OK todos los tests ({len(tests)}/{len(tests)})")
