"""Prompts de hft.md (CC0) + generación de memo por empresa con datos reales.

Los 13 prompts originales están en resources.json (extraídos de
https://hft.md/warren-buffett/, licencia CC0 declarada en la página).
Aquí se construye, para cada acción, un memo listo para pegar en cualquier IA
siguiendo el «master prompt» y la checklist de buffett-lens (SKILL.md, CC0).
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

RESOURCES_PATH = Path(__file__).parent / "resources.json"


@lru_cache(maxsize=1)
def load_resources() -> dict:
    return json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))


def _pct(x):
    return "s/d" if x is None else f"{x*100:.1f}%"


def _num(x, dec=2):
    return "s/d" if x is None else f"{x:,.{dec}f}"


def _indicator_lines(ind: dict) -> list[str]:
    """Indicadores informativos con dato; los que no aplican se omiten."""
    out = []
    t, d, o, b, a = (ind.get(k) or {} for k in ("moatTrend", "retainedDollar", "ownerEarnings", "buybacks", "accounting"))
    if t.get("status"):
        out.append(f"- Tendencia del foso: {t['status']} (últimos 3 años frente a los anteriores: "
                   + "; ".join(f"{i['label']} {_pct(i['before'])} → {_pct(i['now'])}" for i in t["items"]) + ")")
    if d.get("return") is not None:
        out.append(f"- Dólar retenido {d['from']}-{d['to']}: {_num(d['return'])} $ de beneficio anual extra por dólar retenido ({d['status']})")
    elif d.get("status"):
        out.append(f"- Dólar retenido {d['from']}-{d['to']}: {d['status']}")
    if o.get("status"):
        out.append(f"- Owner earnings / capitalización: {_pct(o['strictYield'])} restando toda la inversión; "
                   f"{_pct(o['maintenanceYield'])} restando solo el mantenimiento estimado")
    if b.get("status"):
        out.append(f"- Recompras: precio medio de 12 meses {b['status']} estimado"
                   + ("; las acciones no bajan, solo compensan la dilución" if b.get("offsetsDilution") else ""))
    if a.get("flags"):
        out.append("- Alertas contables (busca la explicación en el informe anual): " + "; ".join(
            f"{g['text']} ({_pct(g['before']) + ' → ' if g.get('before') is not None else ''}{_pct(g['now'])} {g['unit']})" for g in a["flags"]))
    elif a.get("status"):
        out.append("- Sin alertas contables en: " + ", ".join(a["checked"]))
    return out


def build_memo(r: dict) -> str:
    agg = r.get("agg") or {}
    subs = r.get("subs") or {}
    val = r.get("valuation") or {}
    rng = val.get("range") or {}
    lines = []
    lines.append(f"Analiza {r.get('name')} ({r.get('ticker')}) como lo haría Warren Buffett "
                 f"según sus cartas públicas a los accionistas de Berkshire Hathaway "
                 f"(1965-2024 y el Owner's Manual), NO como si fueras Buffett. "
                 f"Education only, no es asesoramiento de inversión.\n")
    lines.append(f"DATOS REALES (SEC EDGAR, {(r.get('foreign') or {}).get('form') or '10-K'} anuales; precio de mercado):")
    lines.append(f"- Precio: {_num(r.get('price'))} {r.get('currency','USD')}")
    lines.append(f"- Sector: {r.get('sector') or 's/d'} / {r.get('subIndustry') or 's/d'}")
    lines.append(f"- Años de datos anuales: {agg.get('nYears')} ({agg.get('firstYear')}-{agg.get('lastYear')})")
    financial = r.get("kind") in ("bank", "insurer")  # ROIC, FCF y deuda/EBITDA no les aplican
    roic = "no aplica" if financial else _pct(agg.get("roicMedian5"))
    lines.append(f"- ROIC mediano 5 años: {roic} | ROE mediano 5 años: {_pct(agg.get('roeMedian5'))}")
    lines.append(f"- Margen bruto / operativo / neto (mediana 5a): {_pct(agg.get('grossMarginMedian5'))} / "
                 f"{_pct(agg.get('operatingMarginMedian5'))} / {_pct(agg.get('netMarginMedian5'))}")
    if not financial:
        lines.append(f"- FCF positivo en 5 años: {_pct(agg.get('fcfPositiveRatio5'))} | conversión FCF/beneficio: {_pct(agg.get('fcfConversionMedian5'))}")
    if not financial:
        lines.append(f"- Deuda/EBITDA (mediana 5a): {_num(agg.get('debtToEbitdaMedian5'),1)}× | cobertura de intereses: {_num(agg.get('interestCoverageMedian5'),1)}×")
    lines.append(f"- Crecimiento ingresos 5a: {_pct(agg.get('revenueCagr5'))} | SBC/ingresos: {_pct(agg.get('sbcToRevenueMedian5'))} | dilución de acciones/año: {_pct(agg.get('sharesCagr'))}")
    if rng.get("valid"):
        lines.append(f"- Rango de valor intrínseco por acción ({'P/VC justificado por ROE' if rng.get('method') == 'roe_pb' else 'DCF owner earnings'}): conservador {_num(rng.get('low'))} | "
                     f"central {_num(rng.get('base'))} | optimista {_num(rng.get('high'))} {r.get('currency','USD')}")
        lines.append(f"- Margen de seguridad vs escenario conservador: {_pct(val.get('marginOfSafetyLow'))}")
    lines.append(f"- P/E normalizado (mediana beneficio 3a): {_num(val.get('pe'),1)} | FCF yield normalizado: {_pct(val.get('fcfYieldNorm'))}")
    lines.append(f"- Puntuación screener Buffett: {r.get('score')}/100 "
                 f"(calidad/foso {subs.get('calidadMoat')}, consistencia {subs.get('consistenciaOwner')}, "
                 f"balance {subs.get('balance')}, valoración {subs.get('valoracion')}, gestión {subs.get('gestion')}, crecimiento {subs.get('crecimiento')})")
    lines.append(f"- Veredicto del screener: {r.get('verdict')} | Foso (proxy): {r.get('moatProxy')}")
    sm = r.get("sectorMetrics") or {}
    if r.get("kind") in ("bank", "insurer"):
        lines.append(f"- Método {r.get('kindLabel')}: ROE común mediano 5a {_pct(sm.get('roeCommonMedian5'))} | patrimonio/activos "
                     f"{_pct(sm.get('equityToAssets'))} | P/VC {_num(val.get('priceToBook'))} | crecimiento valor contable/acción "
                     f"{_pct(sm.get('bvpsCagr5'))} | ROE que descuenta el precio {_pct(val.get('impliedRoe'))}")
    elif r.get("kind") == "utility":
        lines.append(f"- Método utility regulada: ROE común mediano 5a {_pct(sm.get('roeCommonMedian5'))} | P/VC {_num(val.get('priceToBook'))} | "
                     f"ROE que descuenta el precio {_pct(val.get('impliedRoe'))} | crecimiento BPA {_pct(sm.get('epsCagr'))} | dividendo/beneficio "
                     f"{_pct(sm.get('payoutMedian5'))} | deuda/capital {_pct(sm.get('debtToCapital'))}. El FCF negativo es inversión "
                     "remunerada por tarifa: no se puntúa")
    elif r.get("kind") == "reit":
        lines.append(f"- Método REIT: P/FFO {_num(val.get('priceToFfo'), 1)} | FFO por acción {_num(sm.get('ffoPerShare'))} "
                     f"(crecimiento {_pct(sm.get('ffoPerShareCagr5'))}) | dividendo/FFO {_pct(sm.get('payoutFfoMedian5'))} | "
                     f"deuda/activos {_pct(sm.get('debtToAssets'))} (FFO aproximado con datos XBRL)")
    if r.get("kind") in ("cyclical", "homebuilder") and sm:
        lines.append(f"- Empresa cíclica: margen operativo actual {_pct(sm.get('operatingMarginNow'))} frente a mediana de "
                     f"{sm.get('years')} años {_pct(sm.get('operatingMarginMid'))} (parte {sm.get('phase') or 's/d'} del ciclo) | peor margen neto "
                     f"{_pct(sm.get('worstNetMargin'))}. P/E, FCF yield y DCF usan el menor entre el beneficio reciente y el de mitad de ciclo")
    if r.get("kind") == "homebuilder" and sm:
        book = sm.get("bookRange") or {}
        lines.append(f"- Constructora: P/VC {_num(val.get('priceToBook'))} | ROE medio desde {sm.get('roeFrom')} {_pct(sm.get('roeLong'))} | "
                     f"peor año {sm.get('worstRoeYear')}: ROE {_pct(sm.get('worstRoe'))} | valor por acción según valor contable y ROE medio: "
                     f"{_num(book.get('low'))}–{_num(book.get('high'))}. Revisa suelo propio frente a opciones y deterioros de inventario")
    if val.get("impliedGrowth") is not None:
        lines.append(f"- DCF inverso: el precio descuenta un crecimiento de owner earnings del {_pct(val['impliedGrowth'])} anual "
                     f"durante 10 años (descuento 9 %)")
    f = r.get("foreign")
    if f:
        lines.append(f"- Emisor extranjero: informe {f['form']}, cuentas en {f['standard']} y {f['currency']}"
                     + (f" convertidas a 1 {f['currency']} = {_num(f['fx'], 4)} USD (cambio actual para todos los años)" if f["currency"] != "USD" else "")
                     + (f"; cada título cotizado = {f['sharesPerListed']:g} acciones" if f["sharesPerListed"] else "; proporción del ADR desconocida"))
    lines += _indicator_lines(r.get("indicators") or {})
    dq = r.get("dataQuality") or {}
    if dq.get("critical") or dq.get("minor"):
        lines.append(f"- Calidad de los datos: {dq.get('level')} ("
                     + "; ".join(dq.get("critical", []) + dq.get("minor", [])) + ")")
    if r.get("risks"):
        lines.append("- Riesgos detectados: " + "; ".join(r["risks"]))
    if r.get("tooHardReasons"):
        lines.append("- Motivos «too hard»: " + "; ".join(r["tooHardReasons"]))
    lines.append("\nRESPONDE SIGUIENDO ESTE ORDEN (checklist buffett-lens):")
    lines.append("1. Círculo de competencia: ¿puedo imaginar este negocio en 10 años? Si no, di «too hard».")
    lines.append("2. Cómo gana dinero y por qué los clientes siguen pagando.")
    lines.append("3. Foso: qué mantiene fuera a la competencia (marca, coste, cambio, red, licencia); ¿se ensancha o se estrecha? Cita la carta de 2007.")
    lines.append("4. Rentabilidad sin deuda pesada, márgenes estables, owner earnings (no solo beneficio contable), capital necesario para crecer.")
    lines.append("5. Dirección: franqueza, asignación de capital, retribución frente a resultados. Señala qué no puedes saber sin leer el 10-K.")
    lines.append("6. Valor intrínseco como RANGO y margen de seguridad frente al precio. Nunca un precio objetivo; nunca «compra/vende».")
    lines.append("7. Riesgos de pérdida permanente: deuda, derivados, concentración, cambio tecnológico, contabilidad (carta 2002).")
    lines.append("8. Test de los 10 años: ¿estaría contento si el mercado cerrara 5-10 años tras comprar?")
    lines.append("\nTermina con: qué SABEMOS, qué NO SABEMOS, veredicto («merece estudiarlo» / «esperar mejor precio» / "
                 "«too hard») y la siguiente pregunta a responder. Lenguaje llano, comparaciones simples "
                 "(granja, puente de peaje, foso, Sr. Mercado), sin inventar cifras ni citas.")
    return "\n".join(lines)
