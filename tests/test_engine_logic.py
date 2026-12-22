import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from buffett.metrics import compute_metrics, extract_years, normalize_shares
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
    r = score_company(m, price=40.0, sector="Tecnología")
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


if __name__ == "__main__":
    test_scale_bounds()
    test_great_company_scores_high()
    test_bad_company_scores_low()
    test_dcf_monotonic_and_range()
    test_financial_sector_flagged()
    test_extract_years_filters_q4_and_comparatives()
    test_negative_equity_and_negative_ebitda()
    test_shares_normalization_and_cagr()
    test_dcf_negative_recent_oe_invalid()
    test_non_contiguous_revenue_growth()
    print("OK todos los tests (10/10)")
