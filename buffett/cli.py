"""CLI: python -m buffett scan|analyze|resources"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from . import engine
from .prompts import load_resources


def _fmt_pct(x):
    return "" if x is None else f"{x*100:.1f}%"


def cmd_scan(args):
    def prog(done, total, res):
        print(f"\r[{done}/{total}] {res.get('ticker','')} ...", end="", flush=True)
    print("Escaneando con SEC EDGAR + Yahoo (primera vez puede tardar: se cachea en data/cache/) ...")
    out = engine.scan(preset=args.preset, custom_tickers=args.tickers, progress=prog)
    print()
    ok = [r for r in out["results"] if r.get("status") == "ok"]
    eligible = [r for r in ok if (r.get("score") or -1) >= args.min_score]
    shown = eligible[: args.limit]
    print(f"\n{'Ticker':<8}{'Score':>6}  {'Veredicto':<38} P/E    FCFy     MargSeg(cons.)")
    for r in shown:
        v = r.get("valuation") or {}
        pe_s = f"{v['pe']:.1f}" if v.get("pe") else "s/d"
        print(f"{r['ticker']:<8}{r.get('score') or 0:>6}  {r.get('verdict','')[:37]:<38}"
              f"{pe_s:>5}  {_fmt_pct(v.get('fcfYieldNorm')):>7}  {_fmt_pct(v.get('marginOfSafetyLow'))}")
    if args.out:
        fields = ["ticker", "name", "sector", "price", "score", "verdict", "moatProxy",
                  "calidadMoat", "consistenciaOwner", "balance", "valoracion", "gestion",
                  "crecimiento", "pe", "fcfYieldNorm", "marginOfSafetyLow", "roicMedian5",
                  "revenueCagr5", "debtToEbitdaMedian5"]
        with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for r in eligible:
                agg, subs, v = r.get("agg") or {}, r.get("subs") or {}, r.get("valuation") or {}
                w.writerow({**{k: r.get(k) for k in fields[:7]},
                            **{k: subs.get(k) for k in fields[7:13]},
                            "pe": v.get("pe"), "fcfYieldNorm": v.get("fcfYieldNorm"),
                            "marginOfSafetyLow": v.get("marginOfSafetyLow"),
                            "roicMedian5": agg.get("roicMedian5"),
                            "revenueCagr5": agg.get("revenueCagr5"),
                            "debtToEbitdaMedian5": agg.get("debtToEbitdaMedian5")})
        print(f"\nCSV guardado en {args.out} ({len(eligible)} filas con score ≥ {args.min_score})")
    js = Path(args.json) if args.json else None
    if js:
        js.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"JSON completo en {js}")
    return 0


def cmd_analyze(args):
    r = engine.analyze_ticker(args.ticker)
    if r.get("status") != "ok":
        print("Error:", r.get("error"))
        return 1
    price_s = f"{r['price']:.2f}" if r.get("price") is not None else "s/d"
    print(f"\n{r['name']} ({r['ticker']}) — Precio {price_s} {r.get('currency', 'USD')}")
    print(f"Score Buffett: {r.get('score')}/100 · {r.get('verdict')} · Foso (proxy): {r.get('moatProxy')}")
    print(f"Sub-scores: {r.get('subs')}")
    if r.get("risks"):
        print("Riesgos:", "; ".join(r["risks"]))
    print("\n===== MEMO (listo para pegar en ChatGPT/Claude/Gemini) =====\n")
    print(r.get("memoPrompt", ""))
    return 0


def cmd_resources(args):
    data = load_resources()
    items = data["items"]
    if args.kind:
        items = [i for i in items if i["kind"] == args.kind]
    for i in items:
        line = f"[{i['kind']}] {i['title']}"
        if i.get("stars"):
            line += f" ({i['stars']}★)"
        print(line)
        if i.get("summary"):
            print(f"   {i['summary']}")
        if i.get("url"):
            print(f"   {i['url']}")
    print(f"\n{len(items)} recursos. Fuente: https://hft.md/warren-buffett/ (prompts CC0; skills/agents según su licencia en GitHub).")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="buffett", description="Screener educativo estilo Warren Buffett (SEC EDGAR + Yahoo). Educación, no asesoramiento.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="Escanea un universo (S&P 500, curado o tickers propios)")
    s.add_argument("--preset", choices=["curated", "sp500", "berkshire"], default="curated")
    s.add_argument("--tickers", help="Lista separada por espacios/comas (sustituye al preset)")
    s.add_argument("--min-score", type=float, default=0)
    s.add_argument("--limit", type=int, default=40)
    s.add_argument("-o", "--out", help="CSV de salida")
    s.add_argument("--json", help="JSON completo de salida")
    s.set_defaults(func=cmd_scan)
    a = sub.add_parser("analyze", help="Analiza una acción a fondo (checklist + memo)")
    a.add_argument("ticker")
    a.set_defaults(func=cmd_analyze)
    r = sub.add_parser("resources", help="Lista los 127 recursos de hft.md (prompts, skills, agents, cartas...)")
    r.add_argument("--kind", choices=["prompt", "skill", "agent", "letter", "meeting", "writing"])
    r.set_defaults(func=cmd_resources)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
