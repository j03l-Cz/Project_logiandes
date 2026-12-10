"""Restricción por placa (reglamento §5) y propuesta de camión alternativo."""
from __future__ import annotations
import json
from langchain_core.tools import tool
from config import FLOTA
from utils import parse_fecha, parse_hhmm_a_min, hhmm

DIGITOS = {0: (1, 2), 1: (3, 4), 2: (5, 6), 3: (7, 8), 4: (9, 0)}  # weekday(): lunes=0
VENTANAS = [(6 * 60, 9 * 60 + 30), (16 * 60, 20 * 60)]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _camion(clave: str) -> tuple[str, dict] | None:
    c = clave.strip().upper()
    for k, v in FLOTA.items():
        if c in (k, v["placa"].upper()):
            return k, v
    return None


def esta_restringido(placa: str, fecha, ini_min: int, fin_min: int) -> list[str]:
    """Ventanas en las que la placa no puede circular en zonas A/B (vacío = sin restricción)."""
    dia = fecha.weekday()
    if dia not in DIGITOS:
        return []  # fin de semana (feriados no se modelan)
    ultimo = int(placa.strip()[-1])
    if ultimo not in DIGITOS[dia]:
        return []
    return [f"{hhmm(a)}-{hhmm(b)}" for a, b in VENTANAS if ini_min < b and fin_min > a]


def verificar(camion: str, fecha: str, hora_salida: str, duracion_min: int = 180) -> dict:
    hallado = _camion(camion)
    if not hallado:
        return {"error": f"Camión desconocido: {camion}. Flota: {', '.join(FLOTA)}"}
    clave, datos = hallado
    f = parse_fecha(fecha)
    ini = parse_hhmm_a_min(hora_salida)
    if ini is None:
        return {"error": f"Hora no válida: {hora_salida}"}
    fin = ini + int(duracion_min)
    ventanas = esta_restringido(datos["placa"], f, ini, fin)
    res = {"camion": clave, "placa": datos["placa"], "dia": DIAS[f.weekday()],
           "restringido": bool(ventanas), "ventanas_afectadas": ventanas}
    if ventanas:
        res["multa_usd"] = 115
        res["advertencia"] = (f"La placa {datos['placa']} (termina en {datos['placa'][-1]}) no puede circular en "
                              f"zonas A y B el {DIAS[f.weekday()]} en {', '.join(ventanas)}.")
        res["alternativas"] = [
            {"camion": k, "placa": v["placa"], "capacidad": v["capacidad"]}
            for k, v in FLOTA.items() if k != clave and not esta_restringido(v["placa"], f, ini, fin)
        ]
    return res


@tool
def verificar_pico_placa(camion: str, fecha: str, hora_salida: str, duracion_min: int = 180) -> str:
    """Verifica si un camión (LA-01, LA-02, LA-03 o su placa) tiene restricción de pico y placa en zonas A/B
    para una fecha (AAAA-MM-DD), hora de salida (HH:MM) y duración estimada en minutos. Si está restringido,
    devuelve la multa y los camiones alternativos sin restricción."""
    return json.dumps(verificar(camion, fecha, hora_salida, duracion_min), ensure_ascii=False)
