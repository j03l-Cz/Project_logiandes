"""Utilidades compartidas: normalización, parseo de fichas, zonas y horas."""
from __future__ import annotations
import re
import unicodedata
from datetime import datetime, date
from pathlib import Path
from config import FICHAS_PATH

ZONA_A = ["central", "san roque", "san francisco", "santa clara", "arenas"]
ZONA_B = ["inaquito", "la floresta", "america", "vicentina"]


def normalizar(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s.lower()).strip()


def quitar_prefijo_mercado(nombre: str) -> str:
    return re.sub(r"^(mercado|feria|plataforma)\s+(de la |de los |del |de )?", "", normalizar(nombre))


def zona_de(nombre: str) -> str:
    """Zona de circulación (reglamento §3) a partir del nombre del mercado."""
    n = quitar_prefijo_mercado(nombre)
    for zona, claves in (("A", ZONA_A), ("B", ZONA_B)):
        if any(re.search(rf"\b{re.escape(k)}\b", n) for k in claves):
            return zona
    return "C"


# ---------------------------------------------------------------- fichas
def parse_fichas(path: Path = FICHAS_PATH) -> list[dict]:
    """Devuelve una lista de dicts, uno por ficha (el primer bloque es cabecera y se descarta)."""
    texto = Path(path).read_text(encoding="utf-8").replace("\r\n", "\n")
    bloques = re.split(r"^\s*---\s*$", texto, flags=re.M)
    fichas = []
    for b in bloques:
        campos = {}
        for linea in b.strip().split("\n"):
            m = re.match(r"^([^:]+):\s*(.*)$", linea.strip())
            if m:
                campos[m.group(1).strip()] = m.group(2).strip()
        if "ID" not in campos:
            continue  # cabecera u hoja vacía
        campos["lat"] = float(campos.pop("LATITUD"))
        campos["lon"] = float(campos.pop("LONGITUD"))
        fichas.append(campos)
    return fichas


def buscar_planta(fichas: list[dict] | None = None) -> dict:
    """La planta está junto al Mercado Quito Sur (política §2)."""
    fichas = fichas or parse_fichas()
    for f in fichas:
        if "quito sur" in normalizar(f.get("Nombre", "")):
            return {"nombre": f["Nombre"], "lat": f["lat"], "lon": f["lon"]}
    raise ValueError("No se encontró la ficha del Mercado Quito Sur para ubicar la planta.")


# ---------------------------------------------------------------- horas
def hhmm(minutos: float) -> str:
    m = int(round(minutos)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def parse_hhmm_a_min(valor: str | None) -> int | None:
    if not valor:
        return None
    m = re.search(r"(\d{1,2})[:hH](\d{2})", str(valor))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def parse_fecha(valor: str) -> date:
    valor = valor.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(valor, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Fecha no reconocida: {valor!r} (usa AAAA-MM-DD)")


def parse_fecha_hora(valor: str) -> datetime:
    """Acepta 'HH:MM', 'AAAA-MM-DD HH:MM' o ISO. Sin fecha usa hoy."""
    valor = valor.strip().replace("T", " ")
    m = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})", valor)
    if m:
        return datetime.strptime(f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %H:%M")
    mins = parse_hhmm_a_min(valor)
    if mins is None:
        raise ValueError(f"Hora no reconocida: {valor!r}")
    h = date.today()
    return datetime(h.year, h.month, h.day, mins // 60, mins % 60)
