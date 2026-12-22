"""Fuentes de datos gratuitas, sin clave de API:

- Fundamentales: SEC EDGAR XBRL Company Facts (10-K), con caché en disco.
- Precios: Yahoo Finance chart API, con caché en disco.
- Universo S&P 500: Wikipedia (tabla oficial del índice), con caché.
"""
from __future__ import annotations

import gzip
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

from . import foreign
from .metrics import METRICS_VERSION, compute_metrics, extract_years, latest_shares, merge_facts

BASE = Path(__file__).resolve().parent.parent
CACHE = BASE / "data" / "cache"
CACHE.mkdir(parents=True, exist_ok=True)

SEC_UA = os.environ.get("BUFFETT_SEC_UA", "BuffettLens/1.0 (research educativo; contacto@example.com)")
_lock = threading.Lock()
_next_sec_slot = [0.0]


def _http_get(url: str, headers: dict, timeout=30, retries=3, throttle=None) -> bytes:
    last = None
    for attempt in range(retries):
        try:
            if throttle is not None:
                throttle()
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
                if r.headers.get("Content-Encoding") == "gzip" or data[:2] == b"\x1f\x8b":
                    data = gzip.decompress(data)
                return data
        except urllib.error.HTTPError as e:
            last = e
            # No reintentar errores definitivos del cliente (404, 403, 400...)
            if e.code in (400, 401, 403, 404, 410):
                raise
            time.sleep(0.8 * (attempt + 1))
        except Exception as e:  # red/caída temporal: reintentar con espera
            last = e
            time.sleep(0.8 * (attempt + 1))
    raise last


def _sec_throttle():
    global _next_sec_slot
    with _lock:
        now = time.monotonic()
        slot = max(now, _next_sec_slot[0])
        _next_sec_slot[0] = slot + 0.11  # <= ~9 req/s, límite SEC = 10/s
        delay = slot - now
    if delay > 0:
        time.sleep(delay)


def _cache_fresh(path: Path, ttl_seconds: int) -> bool:
    return path.exists() and (time.time() - path.stat().st_mtime) < ttl_seconds


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# ---------------- SEC: mapa ticker -> CIK ----------------
_ticker_map_lock = threading.Lock()
_ticker_map_cache: dict = {"ts": 0.0, "map": {}}


def ticker_map() -> dict[str, dict]:
    with _ticker_map_lock:
        if _ticker_map_cache["map"] and (time.time() - _ticker_map_cache["ts"]) < 3600:
            return _ticker_map_cache["map"]
    path = CACHE / "company_tickers.json"
    if _cache_fresh(path, 30 * 86400):
        raw = _read_json(path)
    else:
        raw = json.loads(_http_get("https://www.sec.gov/files/company_tickers.json",
                                   {"User-Agent": SEC_UA}, throttle=_sec_throttle).decode("utf-8"))
        _write_json(path, raw)
    out: dict[str, dict] = {}
    if isinstance(raw, dict):
        # El JSON de la SEC viene ordenado por relevancia/capitalización:
        # usar setdefault evita que una filial/holding posterior (p. ej. XOM) pise la matriz.
        for v in raw.values():
            if isinstance(v, dict) and v.get("ticker"):
                sym = v["ticker"].upper()
                out.setdefault(sym, {"cik": int(v["cik_str"]), "name": v.get("title", "")})
    with _ticker_map_lock:
        _ticker_map_cache["ts"] = time.time()
        _ticker_map_cache["map"] = out
    return out


# Reorganizaciones societarias: el CIK vigente apenas tiene historia y la serie anual
# sigue en el registrante anterior. {CIK actual: CIK predecesor}
PREDECESSOR_CIK = {
    2115436: 34088,    # ExxonMobil Holdings Corp <- Exxon Mobil Corp
    2012383: 1364742,  # BlackRock, Inc. <- BlackRock Finance, Inc.
}


def _company_facts(cik: int) -> dict:
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
    return json.loads(_http_get(url, {"User-Agent": SEC_UA}, timeout=60, throttle=_sec_throttle).decode("utf-8"))


def _listed_ratio(cik: int) -> float | None:
    """Acciones ordinarias por título cotizado (ADR), leídas del último 20-F. None = no consta."""
    path = CACHE / f"adr_{cik}.json"
    if _cache_fresh(path, 90 * 86400):
        return _read_json(path)["ratio"]
    headers = {"User-Agent": SEC_UA}
    try:
        recent = json.loads(_http_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers,
                                      throttle=_sec_throttle).decode("utf-8"))["filings"]["recent"]
        i = recent["form"].index("20-F")
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{recent['accessionNumber'][i].replace('-', '')}/{recent['primaryDocument'][i]}"
        raw = _http_get(url, {**headers, "Range": "bytes=0-2500000"}, timeout=60, throttle=_sec_throttle).decode("utf-8", "ignore")
    except Exception:
        return None  # sin guardar: se reintenta en el próximo escaneo
    raw = re.sub(r"<ix:header>.*?</ix:header>", "", raw, flags=re.S)
    ratio = foreign.adr_ratio(" ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).replace("\u200b", "").split()))
    _write_json(path, {"ratio": ratio, "source": url})
    return ratio


def sec_fundamentals(ticker: str, cik: int, ttl_days=7) -> dict:
    """Devuelve métricas compactas cacheadas (no el JSON XBRL entero)."""
    path = CACHE / f"sec_{ticker.replace('.', '-')}.json"
    if _cache_fresh(path, ttl_days * 86400):
        cached = _read_json(path)
        if cached.get("version") == METRICS_VERSION and cached.get("cik") == cik:
            return cached
    facts = _company_facts(cik)
    if cik in PREDECESSOR_CIK:
        facts = merge_facts(_company_facts(PREDECESSOR_CIK[cik]), facts)
    info = foreign.describe(facts)
    if info:
        fx = 1.0
        if info["currency"] != "USD":
            fx = (yahoo_price(info["currency"] + "USD=X") or {}).get("price")
            if not fx:
                raise RuntimeError(f"Cuentas en {info['currency']} y sin tipo de cambio disponible")
        info["fx"] = fx
        # Los 10-K y 40-F corresponden a acciones que cotizan directamente en EE. UU.
        info["sharesPerListed"] = _listed_ratio(cik) if info["form"].startswith("20-F") else 1.0
        facts = foreign.usd_view(facts, info, fx)
    years = extract_years(facts)
    result = {
        "foreign": info,
        "version": METRICS_VERSION, "cik": cik, "entityName": facts.get("entityName"),
        "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "metrics": compute_metrics(years, latest_shares(facts, years)),
    }
    _write_json(path, result)
    return result


def sec_sic(cik: int) -> tuple[int | None, str]:
    """(código SIC, descripción) de la SEC, para clasificar empresas de sector desconocido."""
    path = CACHE / f"sic_{cik}.json"
    if _cache_fresh(path, 180 * 86400):
        d = _read_json(path)
    else:
        try:
            raw = json.loads(_http_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json",
                                       {"User-Agent": SEC_UA}, throttle=_sec_throttle).decode("utf-8"))
        except Exception:
            return None, ""
        d = {"sic": raw.get("sic"), "description": raw.get("sicDescription") or ""}
        _write_json(path, d)
    return (int(d["sic"]) if str(d.get("sic") or "").isdigit() else None), d.get("description") or ""


# ---------------- Yahoo: precio ----------------
def yahoo_price(ticker: str, ttl_hours=12) -> dict | None:
    sym = ticker.replace(".", "-")
    path = CACHE / f"price_{sym}.json"
    if _cache_fresh(path, ttl_hours * 3600):
        cached = _read_json(path)
        if "splits" in cached:
            return cached
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1y&interval=1wk&events=split"
    try:
        data = json.loads(_http_get(url, {"User-Agent": "Mozilla/5.0"}, timeout=25, retries=2).decode("utf-8"))
        res = data["chart"]["result"][0]
        meta = res["meta"]
        closes = [c for c in res["indicators"]["quote"][0].get("close", []) if c is not None]
        splits = [[time.strftime("%Y-%m-%d", time.gmtime(s["date"])), s["numerator"] / s["denominator"]]
                  for s in ((res.get("events") or {}).get("splits") or {}).values()
                  if s.get("numerator") and s.get("denominator")]
        out = {
            "splits": sorted(splits),
            "price": meta.get("regularMarketPrice") or (closes[-1] if closes else None),
            "currency": meta.get("currency", "USD"),
            "fiftyTwoWeekHigh": meta.get("fiftyTwoWeekHigh") or (max(closes) if closes else None),
            "fiftyTwoWeekLow": meta.get("fiftyTwoWeekLow") or (min(closes) if closes else None),
            "closes1yWeekly": [round(c, 2) for c in closes],
            "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
            "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
    except Exception:
        return None
    _write_json(path, out)
    return out


# ---------------- Universo S&P 500 (Wikipedia) ----------------
class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self._rows = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and "wikitable" in (a.get("class") or ""):
            self._rows = []
        elif tag == "tr" and self._rows is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._rows is not None:
            if self._row:
                self._rows.append(self._row)
            self._row = None
        elif tag == "table" and self._rows is not None:
            self.tables.append(self._rows)
            self._rows = None


def sp500_universe(ttl_days=30) -> list[dict]:
    path = CACHE / "sp500.json"
    if _cache_fresh(path, ttl_days * 86400):
        return _read_json(path)
    html = _http_get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
                     {"User-Agent": "Mozilla/5.0"}, timeout=40).decode("utf-8", "ignore")
    p = _TableParser()
    p.feed(html)
    rows = None
    for t in p.tables:
        if t and any(c.strip().lower() == "symbol" for c in t[0]):
            rows = t
            break
    if not rows:
        raise RuntimeError("No se encontró la tabla del S&P 500 en Wikipedia")
    header = [c.lower() for c in rows[0]]
    def idx(*names):
        for n in names:
            if n in header:
                return header.index(n)
        return None
    i_sym, i_name = idx("symbol"), idx("security", "security name")
    i_sec, i_sub = idx("gics sector"), idx("gics sub-industry", "gics sub industry")
    out = []
    for r in rows[1:]:
        if i_sym is None or len(r) <= i_sym or not r[i_sym].strip():
            continue
        sym = r[i_sym].strip().replace(".", "-").upper()
        if any(ch.isalpha() for ch in sym):
            out.append({
                "ticker": sym,
                "name": r[i_name] if i_name is not None and len(r) > i_name else sym,
                "sector": r[i_sec] if i_sec is not None and len(r) > i_sec else "",
                "subIndustry": r[i_sub] if i_sub is not None and len(r) > i_sub else "",
            })
    if len(out) < 100:
        raise RuntimeError(f"Universo S&P 500 sospechosamente pequeño: {len(out)}")
    _write_json(path, out)
    return out
