"""Lista de activos a seguir (★), en data/watchlist.json. Es personal: no se versiona.

Se guarda en el servidor y no en el navegador porque este la separa por dirección: al cambiar de puerto desaparecía.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from . import data_sources as ds

PATH = Path(__file__).parent.parent / "data" / "watchlist.json"
MAX_ITEMS = 1000
_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,11}")
_lock = threading.Lock()


def _clean(items) -> list[str]:
    if not isinstance(items, list):
        return []
    syms = (x.strip().upper() for x in items if isinstance(x, str))
    return list(dict.fromkeys(s for s in syms if _TICKER.fullmatch(s)))


def load() -> list[str]:
    """Lanza ValueError si el archivo existe y no se entiende: devolver [] haría que el siguiente cambio lo borrase."""
    if not PATH.exists():
        return []
    try:
        data = json.loads(PATH.read_text(encoding="utf-8-sig"))
        if not isinstance(data["tickers"], list):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ValueError("data/watchlist.json está dañado: corrígelo o bórralo para empezar de nuevo") from None
    return _clean(data["tickers"])


def update(add=None, remove=None) -> list[str]:
    """Aplica solo el cambio, para que dos pestañas abiertas no se pisen la lista entera."""
    gone = set(_clean(remove))
    with _lock:
        before = load()
        after = [t for t in dict.fromkeys(before + _clean(add)) if t not in gone][:MAX_ITEMS]
        if after != before:
            ds._write_json(PATH, {"tickers": after})
    return after
