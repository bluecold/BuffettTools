"""Orquestación del escaneo: universo -> SEC + precio -> score Buffett."""
from __future__ import annotations

import datetime
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import data_sources as ds
from .indicators import compute as compute_indicators
from .metrics import pending_split_factor
from .prompts import build_memo
from .scoring import score_company
from .sectors import classify

# Universo curado: grandes compañías conocidas, diversas, para un primer
# escaneo rápido. NO es una recomendación: el screener debe rechazar la
# mayoría (esa es la idea de Buffett: decir «no» casi siempre).
CURATED: list[tuple[str, str]] = [
    ("AAPL", "Tecnología"), ("MSFT", "Tecnología"), ("NVDA", "Tecnología"),
    ("GOOGL", "Tecnología"), ("AMZN", "Consumo discrecional"), ("META", "Tecnología"),
    ("AVGO", "Tecnología"), ("ADBE", "Tecnología"), ("CRM", "Tecnología"),
    ("ORCL", "Tecnología"), ("CSCO", "Tecnología"), ("ACN", "Tecnología"),
    ("TXN", "Tecnología"), ("QCOM", "Tecnología"), ("AMD", "Tecnología"),
    ("JPM", "Financiero"), ("BAC", "Financiero"), ("V", "Financiero"),
    ("MA", "Financiero"), ("AXP", "Financiero"), ("BRK-B", "Financiero"),
    ("BLK", "Financiero"), ("SCHW", "Financiero"), ("CB", "Financiero"),
    ("LLY", "Salud"), ("UNH", "Salud"), ("JNJ", "Salud"), ("ABBV", "Salud"),
    ("MRK", "Salud"), ("PFE", "Salud"), ("TMO", "Salud"), ("ABT", "Salud"),
    ("DHR", "Salud"), ("AMGN", "Salud"), ("GILD", "Salud"),
    ("WMT", "Consumo básico"), ("COST", "Consumo básico"), ("PG", "Consumo básico"),
    ("KO", "Consumo básico"), ("PEP", "Consumo básico"), ("MDLZ", "Consumo básico"),
    ("CL", "Consumo básico"), ("MO", "Consumo básico"),
    ("HD", "Consumo discrecional"), ("MCD", "Consumo discrecional"),
    ("SBUX", "Consumo discrecional"), ("NKE", "Consumo discrecional"),
    ("LOW", "Consumo discrecional"), ("TJX", "Consumo discrecional"),
    ("CAT", "Industrial"), ("DE", "Industrial"), ("HON", "Industrial"),
    ("UPS", "Industrial"), ("RTX", "Industrial"), ("BA", "Industrial"),
    ("GE", "Industrial"), ("MMM", "Industrial"), ("UNP", "Industrial"),
    ("CVX", "Energía"), ("XOM", "Energía"), ("COP", "Energía"), ("OXY", "Energía"),
    ("EOG", "Energía"), ("SLB", "Energía"),
    ("LIN", "Materiales"), ("SHW", "Materiales"), ("NEM", "Materiales"),
    ("FCX", "Materiales"), ("VMC", "Materiales"),
    ("NEE", "Utilities"), ("DUK", "Utilities"), ("SO", "Utilities"),
    ("AMT", "Real Estate"), ("PLD", "Real Estate"), ("EQIX", "Real Estate"),
]

# Peer-set «inspiración Berkshire»: compañías del estilo que Buffett ha
# citado/comprado históricamente. Solo como universo de estudio (las
# participaciones cambian; verifica siempre la fuente oficial 13F).
BERKSHIRE_STYLE = ["AAPL", "BAC", "AXP", "KO", "CVX", "OXY", "AMZN", "WMT",
                   "COST", "MO", "KHC", "VZ", "SNOW", "NU", "DJCO",
                   "HEI", "GL", "DOLE", "CPRT", "POOL", "MRSH", "MCO"]


# Subsector de las financieras e inmobiliarias curadas: decide el método de análisis.
CURATED_SUB = {"JPM": "Diversified Banks", "BAC": "Diversified Banks", "AXP": "Consumer Finance",
               "SCHW": "Investment Banking & Brokerage", "CB": "Property & Casualty Insurance",
               "BRK-B": "Multi-Sector Holdings", "BLK": "Asset Management & Custody Banks",
               "V": "Transaction & Payment Processing Services", "MA": "Transaction & Payment Processing Services",
               **dict.fromkeys(("XOM", "CVX", "OXY"), "Integrated Oil & Gas"),
               **dict.fromkeys(("COP", "EOG"), "Oil & Gas Exploration & Production"),
               "SLB": "Oil & Gas Equipment & Services", "NEM": "Gold", "FCX": "Copper",
               "CAT": "Construction Machinery & Heavy Transportation Equipment", "DE": "Agricultural & Farm Machinery",
               **dict.fromkeys(("NVDA", "AVGO", "TXN", "QCOM", "AMD"), "Semiconductors"),
               **dict.fromkeys(("DUK", "SO"), "Electric Utilities"), "NEE": "Multi-Utilities",
               "AMT": "Telecom Tower REITs", "PLD": "Industrial REITs", "EQIX": "Data Center REITs"}


def curated_universe() -> list[dict]:
    return [{"ticker": t, "name": t, "sector": s, "subIndustry": CURATED_SUB.get(t, "")} for t, s in CURATED]


def berkshire_style_universe() -> list[dict]:
    return [{"ticker": t, "name": t, "sector": "", "subIndustry": ""} for t in BERKSHIRE_STYLE]


def _analyze_one(item: dict, tmap: dict) -> dict:
    ticker = item["ticker"].upper().replace(".", "-")
    result = {"ticker": ticker, "name": item.get("name") or ticker,
              "sector": item.get("sector") or "", "subIndustry": item.get("subIndustry") or ""}
    try:
        entry = tmap.get(ticker)
        if not entry:
            # BRK.B / BF.B y similares: probar las variantes habituales
            for alt in (ticker.replace("-", "."), ticker.replace("-", "")):
                entry = tmap.get(alt)
                if entry:
                    break
        if not entry:
            result.update(status="error", error="Ticker no encontrado en el mapa SEC")
            return result
        result["cik"] = entry["cik"]
        if entry.get("name") and (not result["name"] or result["name"] == ticker):
            result["name"] = entry["name"]
        sec = ds.sec_fundamentals(ticker, entry["cik"])
        price_info = ds.yahoo_price(ticker)
        price = price_info.get("price") if price_info else None
        metrics = sec["metrics"]
        # Las tuplas (año, valor) se serializan como listas al venir de caché.
        # Splits posteriores al último informe: Yahoo ya da el precio ajustado, la SEC aún no.
        split_factor = pending_split_factor((price_info or {}).get("splits"),
                                            (metrics["agg"].get("sharesLatest") or {}).get("filed"))
        info = sec.get("foreign")
        usable = price
        if info:
            metrics["notes"] = _foreign_notes(info)
            if info["sharesPerListed"]:
                split_factor /= info["sharesPerListed"]  # recuento en títulos cotizados
            else:
                usable = None  # sin la proporción del ADR, precio y beneficio por acción no son comparables
        sic = None
        if not result["sector"]:
            sic, result["sector"] = ds.sec_sic(entry["cik"])
        kind = classify(ticker, result["sector"], result["subIndustry"], sic)
        scored = score_company(metrics, usable, sector=result["sector"], split_factor=split_factor, kind=kind)
        closes = (price_info or {}).get("closes1yWeekly") or []
        indicators = compute_indicators(metrics, scored, usable, closes)  # informativos: no puntúan
        change_52w = (closes[-1] / closes[0] - 1.0) if (len(closes) >= 2 and closes[0]) else None
        result.update(
            status="ok", price=price, currency=(price_info or {}).get("currency", "USD"),
            priceChange52w=change_52w, closes1yWeekly=closes,
            fiftyTwoWeekHigh=(price_info or {}).get("fiftyTwoWeekHigh"),
            fiftyTwoWeekLow=(price_info or {}).get("fiftyTwoWeekLow"),
            marketCapApprox=(price * scored["valuation"]["sharesUsed"]
                             if price and scored["valuation"].get("sharesUsed")
                             and not scored["valuation"].get("perShareUnreliable") else None),
            agg=_clean_agg(metrics["agg"]),
            years=metrics["years"][-10:],
            **{k: v for k, v in scored.items()},
            indicators=indicators,
            foreign=info, fundamentalsAsOf=f"SEC {info['form'] if info else '10-K'} hasta {metrics['agg'].get('lastYear')}",
            dataFetchedAt=sec.get("fetchedAt"), priceFetchedAt=(price_info or {}).get("fetchedAt"),
        )
        result["memoPrompt"] = build_memo(result)
        return result
    except Exception as e:
        result.update(status="error", error=str(e)[:300])
        return result


def _foreign_notes(info: dict) -> dict:
    critical, minor = [], []
    if not info["sharesPerListed"]:
        critical.append("no consta cuántas acciones representa cada ADR: sin valoración por acción")
    age = (datetime.date.today() - datetime.date.fromisoformat(info["lastEnd"][:10])).days
    if age > 550:
        critical.append(f"la SEC no ofrece datos posteriores al cierre de {info['lastEnd'][:10]}")
    if info["standard"] == "IFRS":
        minor.append("cuentas en IFRS, no del todo comparables con US GAAP")
    if info["currency"] != "USD":
        minor.append(f"importes en {info['currency']} convertidos al cambio actual")
    return {"critical": critical, "minor": minor}


def _clean_agg(agg: dict) -> dict:
    out = {k: v for k, v in agg.items()
           if k not in ("latest", "ownerEarningsSeries", "fcfSeries")}
    for k in ("ownerEarningsSeries", "fcfSeries"):
        out[k] = [[int(y), v] for y, v in (agg.get(k) or [])]
    return out


def _known_metadata() -> dict[str, dict]:
    """Devuelve metadatos conocidos (sector/nombre) desde CURATED y caché S&P 500 si existe."""
    by_ticker: dict[str, dict] = {u["ticker"]: u for u in curated_universe()}
    sp_cache = ds.CACHE / "sp500.json"
    if sp_cache.exists():
        try:
            for u in ds._read_json(sp_cache):
                by_ticker.setdefault(u["ticker"], u)
        except Exception:
            pass
    return by_ticker


def analyze_ticker(ticker: str, sector: str = "") -> dict:
    """Analiza un único ticker enriqueciendo sector/nombre si se conoce."""
    sym = ticker.strip().upper().replace(".", "-")
    tmap = ds.ticker_map()
    meta = dict(_known_metadata().get(sym) or {"ticker": sym, "name": sym, "sector": "", "subIndustry": ""})
    if sector:
        meta["sector"] = sector
    return _analyze_one(meta, tmap)


def resolve_universe(preset: str, custom_tickers: str | None, tmap: dict) -> list[dict]:
    if custom_tickers and custom_tickers.strip():
        toks = [t.strip().upper().replace(".", "-") for t in custom_tickers.replace(",", " ").split() if t.strip()]
        by_ticker = _known_metadata()
        if preset == "sp500":
            try:
                for u in ds.sp500_universe():
                    by_ticker.setdefault(u["ticker"], u)
            except Exception:
                pass
        return [by_ticker.get(t) or {"ticker": t, "name": t, "sector": "", "subIndustry": ""}
                for t in dict.fromkeys(toks)]
    if preset == "sp500":
        return ds.sp500_universe()
    if preset == "berkshire":
        base = _known_metadata()
        return [base.get(t) or {"ticker": t, "name": tmap.get(t, {}).get("name", t),
                                 "sector": "", "subIndustry": ""} for t in BERKSHIRE_STYLE]
    return curated_universe()


def scan(preset="curated", custom_tickers=None, workers=6, progress=None, cancel_event: threading.Event | None = None):
    tmap = ds.ticker_map()
    universe = resolve_universe(preset, custom_tickers, tmap)
    results = []
    done = 0
    cancelled = False
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_analyze_one, item, tmap): item for item in universe}
        for fut in as_completed(futs):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                for pending in futs:
                    pending.cancel()
                break
            res = fut.result()
            results.append(res)
            done += 1
            if progress:
                progress(done, len(universe), res)
    ok = [r for r in results if r.get("status") == "ok"]
    ok.sort(key=lambda r: (r.get("score") is None, -(r.get("score") or 0)))
    errors = [r for r in results if r.get("status") != "ok"]
    return {"preset": preset, "custom": bool(custom_tickers and custom_tickers.strip()), "total": len(universe), "scanned": len(results),
            "ok": len(ok), "cancelled": cancelled, "errors": errors, "results": ok + errors,
            "generatedAt": __import__("time").strftime("%Y-%m-%dT%H:%M:%S")}
