"""Servidor local de la interfaz web de LogiAndes (solo biblioteca estándar, sin dependencias extra).

Ejecutar:  python servidor.py            ->  http://127.0.0.1:8000
           python servidor.py --puerto 9000 --no-abrir

El navegador habla con el orquestador (agentes/orquestador.py) por una API JSON mínima.
Solo escucha en 127.0.0.1: no se expone a la red.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import mimetypes
import os
import subprocess
import sys
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from casos import CASOS, caso_por_id, veredicto
from config import FLOTA, MAPA_PATH, NOTA_PATH, RAIZ, REGISTRO_PATH

WEB_DIR = RAIZ / "web"
SUBIDAS_DIR = RAIZ / "imagenes" / "subidas"
MAX_BODY = 12 * 1024 * 1024        # 12 MB por petición (incluye la imagen en base64)
MAX_IMAGEN = 8 * 1024 * 1024       # 8 MB por imagen
EXT_IMAGEN = {".png", ".jpg", ".jpeg", ".webp"}

# El orquestador y ULTIMO_PLAN (tools/rutas.py) son estado compartido: un turno a la vez.
CANDADO_AGENTE = threading.Lock()


class Backend:
    """Carga el orquestador en segundo plano para que el servidor abra al instante."""

    def __init__(self) -> None:
        self.agente = None
        self.conversar = None
        self.error: str | None = None
        self.listo = threading.Event()

    def iniciar(self) -> None:
        if not os.environ.get("GOOGLE_API_KEY"):
            self.error = "Falta GOOGLE_API_KEY. Copie .env.example como .env, escriba la clave y reinicie."
            self.listo.set()
            return
        try:
            from agentes.orquestador import conversar, crear_orquestador
            self.agente = crear_orquestador()
            self.conversar = conversar
        except Exception as e:  # noqa: BLE001
            self.error = f"No se pudo iniciar el orquestador: {str(e)[:400]}"
        finally:
            self.listo.set()

    def preguntar(self, texto: str, hilo: str) -> tuple[str, bool]:
        """Un turno. Devuelve (respuesta, ¿se generó un mapa nuevo?)."""
        self.listo.wait()
        if self.agente is None:
            raise RuntimeError(self.error or "El orquestador no está disponible.")
        with CANDADO_AGENTE:
            antes = MAPA_PATH.stat().st_mtime if MAPA_PATH.exists() else 0.0
            respuesta = self.conversar(self.agente, texto, hilo)
            mapa_nuevo = MAPA_PATH.exists() and MAPA_PATH.stat().st_mtime > antes
        return respuesta or "(sin respuesta)", mapa_nuevo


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


def ejecutar_caso(caso: dict) -> dict:
    hilo = f"caso-{caso['id']}-{uuid.uuid4().hex[:6]}"
    pasos, ultima, mapa = [], "", False
    for turno in caso["turnos"]:
        pregunta = turno.replace("{NOTA}", str(NOTA_PATH))
        try:
            ultima, m = BACKEND.preguntar(pregunta, hilo)
            mapa = mapa or m
        except Exception as e:  # noqa: BLE001
            ultima = f"ERROR: {str(e)[:400]}"
            pasos.append({"pregunta": pregunta.replace(str(NOTA_PATH), "nota_pedido_san_roque.png"),
                          "respuesta": ultima})
            return {"id": caso["id"], "titulo": caso["titulo"], "veredicto": "ERROR", "pasos": pasos,
                    "mapa_nuevo": mapa}
        pasos.append({"pregunta": pregunta.replace(str(NOTA_PATH), "nota_pedido_san_roque.png"),
                      "respuesta": ultima})
    return {"id": caso["id"], "titulo": caso["titulo"], "veredicto": veredicto(caso, ultima),
            "pasos": pasos, "mapa_nuevo": mapa}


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
        elif ruta == "/mapa":
            self._archivo(MAPA_PATH, "text/html; charset=utf-8")
        elif ruta == "/api/estado":
            self._json({"listo": BACKEND.listo.is_set() and BACKEND.agente is not None,
                        "error": BACKEND.error,
                        "flota": FLOTA,
                        "hay_mapa": MAPA_PATH.exists(),
                        "hay_registro": REGISTRO_PATH.exists()})
        elif ruta == "/api/casos":
            self._json([{k: c[k] for k in ("id", "titulo", "descripcion", "usa_nota")} for c in CASOS])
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
            elif ruta == "/api/casos/ejecutar":
                datos = self._leer_json()
                if datos.get("id") == "todos":
                    self._json({"resultados": [ejecutar_caso(c) for c in CASOS]})
                else:
                    caso = caso_por_id(str(datos.get("id", "")))
                    if not caso:
                        self._json({"error": "Caso desconocido"}, 404)
                        return
                    self._json({"resultados": [ejecutar_caso(caso)]})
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
            texto = texto or "Lee esta nota de pedido."
        if not texto:
            raise ValueError("Mensaje vacío.")
        para_agente = f"[Imagen adjunta: {ruta_img}] {texto}" if ruta_img else texto
        respuesta, mapa_nuevo = BACKEND.preguntar(para_agente, hilo)
        self._json({"respuesta": respuesta, "mapa_nuevo": mapa_nuevo})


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


if __name__ == "__main__":
    main()
