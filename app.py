"""Servidor web (solo biblioteca estándar). Uso: python app.py [--port 8000]

Endpoints:
 GET  /                       -> interfaz
 GET  /api/health
 GET  /api/resources          -> catálogo de los 127 recursos de hft.md
 POST /api/scan/start {preset, tickers} -> inicia escaneo en segundo plano
 GET  /api/scan/status        -> progreso
 GET  /api/scan/result        -> último resultado (o de data/last_scan.json)
 GET  /api/analyze/<TICKER>   -> análisis individual
 GET  /api/history/<TICKER>   -> evolución en los escaneos guardados
 GET  /api/watchlist          -> activos a seguir (★)
 POST /api/watchlist {add, remove} -> aplica el cambio y devuelve la lista
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from buffett import data_sources as ds, engine, history, watchlist
from buffett.prompts import load_resources

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
LAST_SCAN = ROOT / "data" / "last_scan.json"
APP_ID = "buffett-lens"
MAX_BODY = 1_048_576  # 1 MB

_state = {"running": False, "done": 0, "total": 0, "current": "", "error": None, "result": None}
_lock = threading.Lock()
_cancel_ev: threading.Event | None = None


def _load_last():
    if LAST_SCAN.exists():
        try:
            with _lock:
                _state["result"] = json.loads(LAST_SCAN.read_text(encoding="utf-8"))
        except Exception:
            pass


def _run_scan(preset, tickers, cancel_ev: threading.Event):
    def prog(done, total, res):
        with _lock:
            _state.update(done=done, total=total, current=res.get("ticker", ""))
    try:
        result = engine.scan(preset=preset, custom_tickers=tickers, progress=prog, cancel_event=cancel_ev)
        if not result.get("cancelled"):
            result["changes"] = history.changes(result)
            history.save(result)
            ds._write_json(LAST_SCAN, result)
            with _lock:
                _state.update(result=result, running=False, error=None)
        else:
            with _lock:
                _state.update(running=False, error="Escaneo cancelado por el usuario.")
    except Exception as e:
        with _lock:
            _state.update(running=False, error=str(e))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # silencioso
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, ctype: str):
        if not path.exists():
            self._json({"error": "no encontrado"}, 404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _watchlist(self, action):
        try:
            self._json({"tickers": action()})
        except (OSError, ValueError) as e:
            self._json({"error": str(e)}, 500)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            self._file(STATIC / "index.html", "text/html; charset=utf-8")
        elif p == "/app.js":
            self._file(STATIC / "app.js", "text/javascript; charset=utf-8")
        elif p == "/styles.css":
            self._file(STATIC / "styles.css", "text/css; charset=utf-8")
        elif p == "/api/health":
            self._json({"ok": True, "app": APP_ID})
        elif p == "/api/resources":
            self._json(load_resources())
        elif p == "/api/scan/status":
            with _lock:
                status = {k: _state[k] for k in ("running", "done", "total", "current", "error")}
            self._json(status)
        elif p == "/api/scan/result":
            with _lock:
                res = _state.get("result")
            if res is None:
                _load_last()
                with _lock:
                    res = _state.get("result")
            self._json(res or {"results": [], "note": "Aún no hay escaneo. Pulsa «Escanear»."})
        elif p == "/api/watchlist":
            self._watchlist(watchlist.load)
        elif p.startswith("/api/history/"):
            ticker = urllib.parse.unquote(p[len("/api/history/"):]).strip("/ ").upper()
            self._json({"ticker": ticker, "series": history.series(ticker)})
        elif p.startswith("/api/analyze/"):
            ticker = urllib.parse.unquote(p[len("/api/analyze/"):]).strip("/ ").upper()
            if not ticker:
                return self._json({"error": "ticker vacío"}, 400)
            try:
                r = engine.analyze_ticker(ticker)
                if r.get("status") != "ok":
                    return self._json(r, 404)
                self._json(r)
            except Exception as e:
                self._json({"error": str(e)}, 500)
        else:
            self._json({"error": "ruta no encontrada"}, 404)

    def do_POST(self):
        global _cancel_ev
        path = self.path.split("?")[0]
        if path == "/api/scan/cancel":
            with _lock:
                if _state["running"] and _cancel_ev is not None:
                    _cancel_ev.set()
                    return self._json({"cancelled": True})
            return self._json({"cancelled": False, "reason": "no hay escaneo en curso"})
        if path not in ("/api/scan/start", "/api/watchlist"):
            return self._json({"error": "ruta no encontrada"}, 404)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._json({"error": "Content-Length inválido"}, 400)
        if length < 0 or length > MAX_BODY:
            return self._json({"error": "cuerpo demasiado grande o inválido"}, 413)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        if path == "/api/watchlist":
            # Exigir JSON impide que otra web abierta en el navegador modifique la lista (el navegador pide permiso antes).
            if self.headers.get_content_type() != "application/json":
                return self._json({"error": "se espera application/json"}, 415)
            return self._watchlist(lambda: watchlist.update(body.get("add"), body.get("remove")))
        with _lock:
            if _state["running"]:
                return self._json({"started": False, "reason": "ya hay un escaneo en curso"})
            _cancel_ev = threading.Event()
            ev = _cancel_ev
            _state.update(running=True, done=0, total=0, current="", error=None)
        t = threading.Thread(target=_run_scan,
                             args=(body.get("preset", "curated"), body.get("tickers"), ev), daemon=True)
        t.start()
        self._json({"started": True})


class Server(ThreadingHTTPServer):
    # En Windows SO_REUSEADDR permite que dos servidores compartan puerto sin error y que
    # responda el antiguo: mejor fallar al arrancar.
    allow_reuse_address = os.name != "nt"


def _already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
            return json.loads(r.read()).get("app") == APP_ID
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--open", action="store_true", help="abre el navegador al arrancar")
    args = ap.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    try:
        server = Server(("127.0.0.1", args.port), Handler)
    except OSError as e:
        if _already_running(args.port):
            print(f"Buffett Lens ya está en marcha en {url}")
            if args.open:
                webbrowser.open(url)
            return 0
        print(f"No se puede usar el puerto {args.port} ({e}). Prueba con: python app.py --port {args.port + 1}")
        return 1
    _load_last()
    print(f"Buffett Lens en {url}  (Ctrl+C para parar)", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Servidor detenido.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
