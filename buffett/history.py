"""Historial de escaneos: resumen por fecha, cambios y evolución por empresa."""
from __future__ import annotations

import re

from . import data_sources as ds
from .scoring import METHOD_VERSION

DIR = ds.BASE / "data" / "history"


def _summary(r: dict) -> dict:
    v = r.get("valuation") or {}
    return {"score": r.get("score"), "bucket": r.get("bucket"), "verdict": r.get("verdict"),
            "price": r.get("price"), "mos": v.get("marginOfSafetyLow")}


def _snapshots() -> list[dict]:
    """Más reciente primero. Un archivo dañado se ignora."""
    out = []
    for p in sorted(DIR.glob("snap_*.json"), reverse=True):
        try:
            out.append(ds._read_json(p))
        except (ValueError, OSError):
            continue
    return out


def save(result: dict, method: int = METHOD_VERSION) -> None:
    items = {r["ticker"]: _summary(r) for r in result.get("results") or [] if r.get("status") == "ok"}
    if items:
        stamp = re.sub(r"\D", "", result["generatedAt"])
        ds._write_json(DIR / f"snap_{stamp}.json", {
            "generatedAt": result["generatedAt"], "preset": result.get("preset"), "method": method, "items": items})


def changes(result: dict) -> dict:
    """Compara cada empresa con el último escaneo guardado en que aparece. Llamar antes de save()."""
    snaps = _snapshots()
    items, method_changed, compared = [], False, 0
    for r in result.get("results") or []:
        if r.get("status") != "ok":
            continue
        snap = next((s for s in snaps if r["ticker"] in s["items"]), None)
        if not snap:
            continue
        compared += 1
        old, new = snap["items"][r["ticker"]], _summary(r)
        same_method = snap.get("method") == METHOD_VERSION
        method_changed |= not same_method
        reasons = []
        if old["bucket"] != new["bucket"]:
            reasons.append("veredicto")
        if old["mos"] is not None and new["mos"] is not None and (old["mos"] > 0) != (new["mos"] > 0):
            reasons.append("margen_positivo" if new["mos"] > 0 else "margen_negativo")
        if old["price"] and new["price"] and new["price"] / old["price"] <= 0.85:
            reasons.append("caida_precio")
        if reasons:
            items.append({"ticker": r["ticker"], "name": r.get("name"), "reasons": reasons, "from": old, "to": new,
                          "since": snap["generatedAt"], "sameMethod": same_method})
    return {"compared": compared, "methodChanged": method_changed, "items": items}


def series(ticker: str) -> list[dict]:
    """Evolución de una empresa, de más antigua a más reciente."""
    return [{"date": s["generatedAt"], "method": s.get("method"), **s["items"][ticker]}
            for s in reversed(_snapshots()) if ticker in s["items"]]
