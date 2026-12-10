"""Trazabilidad con Arize Phoenix: servidor local, registro de trazas y resumen por turno.

- ServidorPhoenix: arranca el panel web en segundo plano (http://localhost:6006) y lo apaga al cerrar.
- registrar_trazas: conecta LangChain/LangGraph con Phoenix; cada mensaje queda como una traza con las
  herramientas llamadas, los tokens de cada llamada al modelo y los tiempos.
- ResumenTurno: callback que arma la línea "herramientas · tokens · segundos" que se muestra en el chat.
"""
from __future__ import annotations
import importlib.util
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import nullcontext

from langchain_core.callbacks import BaseCallbackHandler

from config import RAIZ

PHOENIX_PORT = int(os.getenv("PHOENIX_PORT", "6006"))
PHOENIX_URL = f"http://localhost:{PHOENIX_PORT}"
PROYECTO = "LogiAndes"
DIR_DATOS = RAIZ / ".phoenix"  # aquí Phoenix guarda las trazas, así sobreviven al cerrar la app


def phoenix_instalado() -> bool:
    return all(importlib.util.find_spec(m) is not None
               for m in ("phoenix", "openinference.instrumentation.langchain"))


def puerto_activo(puerto: int = PHOENIX_PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", puerto)) == 0


class ServidorPhoenix:
    """Estados: 'sin_iniciar', 'iniciando', 'activo', 'no_instalado', 'error'."""

    def __init__(self) -> None:
        self.estado = "sin_iniciar"
        self.detalle = ""
        self._proceso: subprocess.Popen | None = None
        self._log = None

    def iniciar(self, espera_max: int = 120) -> str:
        if not phoenix_instalado():
            self.estado = "no_instalado"
            return self.estado
        if puerto_activo():  # ya hay un Phoenix corriendo: se reutiliza
            self.estado = "activo"
            return self.estado
        self.estado = "iniciando"
        try:
            DIR_DATOS.mkdir(exist_ok=True)
            self._log = open(DIR_DATOS / "phoenix.log", "ab")
            # PYTHONUTF8/PYTHONIOENCODING: en Windows Phoenix imprime emojis y se cierra si la salida
            # (redirigida al log) usa la codificación cp1252.
            entorno = {**os.environ, "PHOENIX_WORKING_DIR": str(DIR_DATOS), "PHOENIX_HOST": "127.0.0.1",
                       "PHOENIX_PORT": str(PHOENIX_PORT), "PHOENIX_TELEMETRY_ENABLED": "false",
                       "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
            self._proceso = subprocess.Popen(
                [sys.executable, "-m", "phoenix.server.main", "serve"], env=entorno,
                stdout=self._log, stderr=self._log, stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:  # noqa: BLE001
            self.estado, self.detalle = "error", str(e)
            return self.estado
        limite = time.time() + espera_max
        while time.time() < limite:
            if self._proceso.poll() is not None:
                self.estado, self.detalle = "error", self._cola_del_log()
                return self.estado
            if puerto_activo():
                self.estado = "activo"
                return self.estado
            time.sleep(0.5)
        self.estado, self.detalle = "error", "Phoenix tardó demasiado en iniciar"
        return self.estado

    def _cola_del_log(self) -> str:
        """Últimas líneas del log de Phoenix, para mostrar por qué se cerró."""
        ruta = DIR_DATOS / "phoenix.log"
        try:
            self._log.flush()
            lineas = [l for l in ruta.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
            return f"Phoenix se cerró. Últimas líneas de {ruta}:\n" + "\n".join(lineas[-6:])
        except Exception:  # noqa: BLE001
            return f"Phoenix se cerró; revisa {ruta}"

    def detener(self) -> None:
        if self._proceso and self._proceso.poll() is None:
            self._proceso.terminate()
            try:
                self._proceso.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proceso.kill()
        if self._log:
            self._log.close()


def registrar_trazas() -> bool:
    """Conecta LangChain con Phoenix. Debe llamarse ANTES de crear el orquestador."""
    if not phoenix_instalado():
        return False
    try:
        os.environ.setdefault("OTEL_BSP_SCHEDULE_DELAY", "1000")  # exporta las trazas cada 1 s
        from phoenix.otel import register
        register(project_name=PROYECTO, endpoint=f"{PHOENIX_URL}/v1/traces",
                 auto_instrument=True, batch=True, verbose=False)
        return True
    except Exception:  # noqa: BLE001
        return False


def sesion(thread_id: str):
    """Agrupa las trazas de una conversación en una misma sesión de Phoenix."""
    try:
        from openinference.instrumentation import using_session
        return using_session(thread_id)
    except Exception:  # noqa: BLE001
        return nullcontext()


def abrir_panel() -> None:
    webbrowser.open(f"{PHOENIX_URL}/projects")


def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


class ResumenTurno(BaseCallbackHandler):
    """Cuenta herramientas, llamadas al modelo, tokens y tiempo de un turno de conversación."""

    def __init__(self) -> None:
        self.herramientas: list[str] = []
        self.llamadas = 0
        self.entrada = 0
        self.salida = 0
        self._t0 = time.perf_counter()
        self._lock = threading.Lock()

    def on_tool_start(self, serialized, input_str, **kwargs):
        nombre = (serialized or {}).get("name") or kwargs.get("name") or "herramienta"
        with self._lock:
            self.herramientas.append(nombre)

    def on_llm_end(self, response, **kwargs):
        entrada = salida = 0
        for tanda in response.generations:
            for gen in tanda:
                uso = getattr(getattr(gen, "message", None), "usage_metadata", None) or {}
                entrada += uso.get("input_tokens", 0)
                salida += uso.get("output_tokens", 0)
        if not (entrada or salida):
            uso = (response.llm_output or {}).get("token_usage", {})
            entrada, salida = uso.get("prompt_tokens", 0), uso.get("completion_tokens", 0)
        with self._lock:
            self.llamadas += 1
            self.entrada += entrada
            self.salida += salida

    @property
    def tokens(self) -> int:
        return self.entrada + self.salida

    def texto(self) -> str:
        duracion = time.perf_counter() - self._t0
        segundos = f"{duracion:.1f}".replace(".", ",")
        # tokens generados entre el tiempo total del turno (incluye herramientas y red)
        velocidad = f"{self.salida / max(duracion, 0.001):.1f}".replace(".", ",")
        unicas = list(dict.fromkeys(self.herramientas))
        herramientas = ", ".join(unicas) if unicas else "ninguna"
        tokens = (f"{_miles(self.tokens)} tokens ({_miles(self.entrada)} entrada, {_miles(self.salida)} salida)"
                  if self.tokens else "tokens no informados")
        llamadas = f"{self.llamadas} llamada al modelo" if self.llamadas == 1 else f"{self.llamadas} llamadas al modelo"
        return (f"Herramientas: {herramientas}  ·  {tokens}  ·  {llamadas}  ·  {segundos} s"
                + (f"  ·  {velocidad} tokens/s" if self.salida else ""))