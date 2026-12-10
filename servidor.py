"""Servidor local de la interfaz web de LogiAndes (solo biblioteca estándar, sin dependencias extra).

Ejecutar:  python servidor.py            ->  http://127.0.0.1:8000
           python servidor.py --puerto 9000 --no-abrir

Arranca Arize Phoenix en segundo plano (trazabilidad.py) y lo apaga al detener el servidor.
El navegador habla con el orquestador (agentes/orquestador.py) por una API JSON mínima.
Solo escucha en 127.0.0.1: no se expone a la red.
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

import trazabilidad as traz
from casos import CASOS
from config import FLOTA, MAPA_PATH, NOTA_PATH, RAIZ, REGISTRO_PATH

WEB_DIR = RAIZ / "web"
SUBIDAS_DIR = RAIZ / "imagenes" / "subidas"
MAX_BODY = 12 * 1024 * 1024        # 12 MB por petición (incluye la imagen en base64)
MAX_IMAGEN = 8 * 1024 * 1024       # 8 MB por imagen
REINTENTOS = 3                     # reintentos ante 503/429 de Gemini
EXT_IMAGEN = {".png", ".jpg", ".jpeg", ".webp"}

# El orquestador y ULTIMO_PLAN (tools/rutas.py) son estado compartido: un turno a la vez.
CANDADO_AGENTE = threading.Lock()


TRAZAS: deque[str] = deque(maxlen=50)   # últimos turnos, para la consola y el panel web


def anotar(linea: str) -> None:
    linea = f"[{time.strftime('%H:%M:%S')}] {linea}"
    TRAZAS.appendleft(linea)
    print(linea, flush=True)


def trazas_html() -> str:
    """Fragmento HTML que pide HTMX. Todo se escapa: incluye texto escrito por el usuario."""
    return "".join(f"<div>{html.escape(t)}</div>" for t in list(TRAZAS)) or "<div>Sin mensajes todavía.</div>"


class Backend:
    """Carga el orquestador en segundo plano para que el servidor abra al instante."""

    def __init__(self) -> None:
        self.agente = None
        self.conversar = None
        self.error: str | None = None
        self.listo = threading.Event()
        self.phoenix = traz.ServidorPhoenix()

    def iniciar(self) -> None:
        if not os.environ.get("GOOGLE_API_KEY"):
            self.error = "Falta GOOGLE_API_KEY. Copie .env.example como .env, escriba la clave y reinicie."
            self.listo.set()
            return
        # Phoenix arranca en paralelo para no retrasar el chat
        threading.Thread(target=self.phoenix.iniciar, daemon=True).start()
        traz.registrar_trazas()                # antes de crear el orquestador, para que se instrumente
        try:
            from agentes.orquestador import conversar, crear_orquestador
            self.agente = crear_orquestador()
            self.conversar = conversar
        except Exception as e:  # noqa: BLE001
            self.error = f"No se pudo iniciar el orquestador: {str(e)[:400]}"
        finally:
            self.listo.set()

    def preguntar(self, texto: str, hilo: str) -> tuple[str, bool, str]:
        """Un turno. Devuelve (respuesta, ¿se generó un mapa nuevo?, resumen de trazabilidad)."""
        self.listo.wait()
        if self.agente is None:
            raise RuntimeError(self.error or "El orquestador no está disponible.")
        with CANDADO_AGENTE:
            antes = MAPA_PATH.stat().st_mtime if MAPA_PATH.exists() else 0.0
            resumen = traz.ResumenTurno()      # incluye los reintentos: esos tokens también se gastan
            for intento in range(REINTENTOS + 1):
                try:
                    with traz.sesion(hilo):
                        respuesta = self.conversar(self.agente, texto, hilo, callbacks=[resumen])
                    break
                except Exception as e:  # noqa: BLE001
                    transitorio = any(k in str(e) for k in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED"))
                    if not transitorio or intento == REINTENTOS:
                        raise
                    time.sleep(5 * (intento + 1))   # Gemini saturado: espera 5 s, 10 s, 15 s y reintenta
            mapa_nuevo = MAPA_PATH.exists() and MAPA_PATH.stat().st_mtime > antes
        return respuesta or "(sin respuesta)", mapa_nuevo, resumen.texto()


BACKEND = Backend()


def guardar_imagen(nombre: str, b64: str) -> Path:
    """Valida y guarda una imagen subida desde el navegador. Devuelve la ruta en disco."""
    ext = Path(nombre or "").suffix.lower()
    if ext not in EXT_IMAGEN:
        raise ValueError("Formato no permitido. Use PNG, JPG o WEBP.")
    if "," in b64[:100]:                       # data URL: se descarta el prefijo
        b64 = b64.split(",", 1)[1]
    datos = base64.b64decode(b64, validate=False)
    if len(datos) > MAX_IMAGEN:
        raise ValueError("La imagen supera 8 MB.")
    try:
        Image.open(io.BytesIO(datos)).verify()   # debe ser una imagen real
    except Exception as e:  # noqa: BLE001
        raise ValueError("El archivo no es una imagen válida.") from e
    SUBIDAS_DIR.mkdir(parents=True, exist_ok=True)
    destino = SUBIDAS_DIR / f"{uuid.uuid4().hex}{ext}"   # nombre propio: nunca el del cliente
    destino.write_bytes(datos)
    return destino


def ejecutar_pytest() -> dict:
    """Controles sin LLM ni internet (tests/test_controles.py)."""
    try:
        p = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "--no-header", "-p", "no:cacheprovider"],
                           cwd=str(RAIZ), capture_output=True, text=True, timeout=180)
        salida = (p.stdout + p.stderr)[-6000:]
        return {"ok": p.returncode == 0, "salida": salida}
    except subprocess.TimeoutExpired:
        return {"ok": False, "salida": "Tiempo agotado (180 s)."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "salida": f"No se pudo ejecutar pytest: {e}"}


class Handler(BaseHTTPRequestHandler):
    server_version = "LogiAndes/1.0"

    # ----------------------------------------------------------- utilidades
    def log_message(self, *_args) -> None:   # silencio en consola
        return

    def _json(self, datos: dict | list, estado: int = 200) -> None:
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self.send_response(estado)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _archivo(self, ruta: Path, tipo: str | None = None) -> None:
        if not ruta.is_file():
            self._json({"error": "No encontrado"}, 404)
            return
        cuerpo = ruta.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", tipo or mimetypes.guess_type(ruta.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _leer_json(self) -> dict:
        largo = int(self.headers.get("Content-Length") or 0)
        if largo <= 0 or largo > MAX_BODY:
            raise ValueError("Cuerpo vacío o demasiado grande.")
        return json.loads(self.rfile.read(largo).decode("utf-8"))

    # ----------------------------------------------------------- GET
    def do_GET(self) -> None:  # noqa: N802
        ruta = self.path.split("?", 1)[0]
        if ruta in ("/", "/index.html"):
            self._archivo(WEB_DIR / "index.html", "text/html; charset=utf-8")
        elif ruta.startswith("/static/"):
            destino = (WEB_DIR / ruta[len("/static/"):]).resolve()
            if WEB_DIR.resolve() in destino.parents:        # sin salir de web/
                self._archivo(destino)
            else:
                self._json({"error": "No encontrado"}, 404)
        elif ruta == "/trazas":
            cuerpo = trazas_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(cuerpo)
        elif ruta == "/mapa":
            self._archivo(MAPA_PATH, "text/html; charset=utf-8")
        elif ruta == "/api/estado":
            self._json({"listo": BACKEND.listo.is_set() and BACKEND.agente is not None,
                        "error": BACKEND.error,
                        "flota": FLOTA,
                        "hay_mapa": MAPA_PATH.exists(),
                        "hay_registro": REGISTRO_PATH.exists(),
                        "traza": {"estado": BACKEND.phoenix.estado,
                                  "detalle": BACKEND.phoenix.detalle,
                                  "url": f"{traz.PHOENIX_URL}/projects"}})
        elif ruta == "/api/casos":
            self._json(CASOS)
        elif ruta == "/api/nota":
            self._archivo(NOTA_PATH)
        elif ruta == "/api/registro":
            texto = REGISTRO_PATH.read_text(encoding="utf-8") if REGISTRO_PATH.exists() else ""
            self._json({"texto": texto})
        else:
            self._json({"error": "No encontrado"}, 404)

    # ----------------------------------------------------------- POST
    def do_POST(self) -> None:  # noqa: N802
        ruta = self.path.split("?", 1)[0]
        try:
            if ruta == "/api/chat":
                self._chat()
            elif ruta == "/api/pytest":
                self._json(ejecutar_pytest())
            elif ruta == "/api/reiniciar":
                from tools.rutas import ULTIMO_PLAN
                with CANDADO_AGENTE:
                    ULTIMO_PLAN.clear()    # el plan de la sesión anterior no puede registrarse
                self._json({"ok": True})
            else:
                self._json({"error": "No encontrado"}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"Fallo interno: {str(e)[:400]}"}, 500)

    def _chat(self) -> None:
        datos = self._leer_json()
        texto = str(datos.get("texto") or "").strip()
        hilo = str(datos.get("hilo") or "")[:64] or "usuario-1"
        imagen = datos.get("imagen")                   # {"nombre": ..., "base64": ...} o None
        ruta_img = None
        if imagen:
            ruta_img = guardar_imagen(str(imagen.get("nombre", "")), str(imagen.get("base64", "")))
        elif datos.get("usar_nota") and NOTA_PATH.exists():
            ruta_img = NOTA_PATH                       # casos de prueba: la nota de pedido del enunciado
        if ruta_img:
            texto = texto or "Lee esta nota de pedido."
        if not texto:
            raise ValueError("Mensaje vacío.")
        para_agente = f"[Imagen adjunta: {ruta_img}] {texto}" if ruta_img else texto
        pregunta = " ".join((datos.get("texto") or "Lea esta nota de pedido.").split())[:60]
        try:
            respuesta, mapa_nuevo, resumen = BACKEND.preguntar(para_agente, hilo)
        except Exception as e:
            anotar(f'"{pregunta}" | ERROR: {str(e)[:200]}')
            raise
        anotar(f'"{pregunta}" | {resumen}')
        self._json({"respuesta": respuesta, "mapa_nuevo": mapa_nuevo, "resumen": resumen})


def main() -> None:
    ap = argparse.ArgumentParser(description="Interfaz web de LogiAndes")
    ap.add_argument("--puerto", type=int, default=8000)
    ap.add_argument("--no-abrir", action="store_true", help="no abrir el navegador automáticamente")
    args = ap.parse_args()

    threading.Thread(target=BACKEND.iniciar, daemon=True).start()
    servidor = ThreadingHTTPServer(("127.0.0.1", args.puerto), Handler)
    url = f"http://127.0.0.1:{args.puerto}"
    print(f"LogiAndes listo en {url}  (Ctrl+C para detener)")
    if not args.no_abrir:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        servidor.server_close()
        try:                                   # envía las trazas pendientes antes de apagar Phoenix
            from opentelemetry import trace
            trace.get_tracer_provider().force_flush()
        except Exception:  # noqa: BLE001      # sin Phoenix no hay nada que enviar
            pass
        BACKEND.phoenix.detener()


if __name__ == "__main__":
    main()
