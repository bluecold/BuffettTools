"""Vuelve a puntuar el último escaneo con el código actual, sin red, y muestra qué cambia.

Sirve para probar cambios de extracción o de método en segundos, antes de lanzar un escaneo real:

    python tools/repuntuar.py --descargar     # una vez: ~210 MB de la SEC en data/raw (varios minutos)
    python tools/repuntuar.py                 # compara con data/last_scan.json
    python tools/repuntuar.py --tickers "ORCL TXT DHI"   # detalle de unas pocas

No escribe nada en last_scan.json ni en la caché. Sin cambios en el código debe decir «0 cambian».
"""
import argparse
import collections
import gzip
import json
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from buffett import data_sources as ds, metrics as M, scoring, sectors  # noqa: E402


def load(raw: Path, cik: int) -> dict:
    return json.loads(gzip.decompress((raw / f"{cik}.json.gz").read_bytes()))


def download(raw: Path, ciks) -> None:
    raw.mkdir(parents=True, exist_ok=True)

    def one(cik):
        path = raw / f"{cik}.json.gz"
        if path.exists():
            return
        try:
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(json.dumps(ds._company_facts(cik)).encode("utf-8"), 1))
            tmp.replace(path)
        except Exception as e:
            print("fallo", cik, e)

    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, sorted(ciks)))


def rescore(args):
    raw, r = args
    cik = r["cik"]
    if not (raw / f"{cik}.json.gz").exists():
        return r, None
    facts = load(raw, cik)
    old = ds.PREDECESSOR_CIK.get(cik)
    if old and (raw / f"{old}.json.gz").exists():
        facts = M.merge_facts(load(raw, old), facts)
    years = M.extract_years(facts)
    metrics = M.compute_metrics(years, M.latest_shares(facts, years))
    price = ds.CACHE / f"price_{r['ticker'].replace('.', '-')}.json"
    splits = json.loads(price.read_text(encoding="utf-8")).get("splits") if price.exists() else None
    factor = M.pending_split_factor(splits, (metrics["agg"].get("sharesLatest") or {}).get("filed"))
    kind = sectors.classify(r["ticker"], r["sector"], r["subIndustry"])
    return r, scoring.score_company(metrics, r["price"], r["sector"], factor, kind)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", type=Path, default=ROOT / "data" / "raw")
    ap.add_argument("--descargar", action="store_true")
    ap.add_argument("--tickers", default="")
    a = ap.parse_args()
    keys = ("ticker", "cik", "sector", "subIndustry", "score", "bucket", "price", "kind")
    scan = json.loads((ROOT / "data" / "last_scan.json").read_text(encoding="utf-8"))["results"]
    rows = [{k: r.get(k) for k in keys} for r in scan if r.get("status") == "ok"]
    wanted = set(a.tickers.upper().split())
    if wanted:
        rows = [r for r in rows if r["ticker"] in wanted]
    if a.descargar:
        download(a.raw, {r["cik"] for r in rows} | set(ds.PREDECESSOR_CIK.values()))
    if not a.raw.exists():
        sys.exit(f"No existe {a.raw}: ejecuta antes con --descargar")
    with ProcessPoolExecutor(6) as ex:
        out = list(ex.map(rescore, [(a.raw, r) for r in rows], chunksize=8))
    done = [(r, s) for r, s in out if s]
    changed = [(r, s) for r, s in done if r["score"] != s["score"] or r["bucket"] != s["bucket"]]
    print("antes  ", dict(collections.Counter(r["bucket"] for r, _ in done)))
    print("ahora  ", dict(collections.Counter(s["bucket"] for _, s in done)))
    print(f"{len(done)} puntuadas, {len(out) - len(done)} sin datos en raw, {len(changed)} cambian")
    for r, s in (done if wanted else changed):
        print(f"{r['ticker']:6} {s['kind']:12} {r['score']} {r['bucket']} -> {s['score']} {s['bucket']}")
        if wanted:
            print("   ", s["subs"], "\n    calidad:", s["dataQuality"], "\n    riesgos:", s["risks"])


if __name__ == "__main__":
    main()
