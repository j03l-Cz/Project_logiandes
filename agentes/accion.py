"""Agente de Acción: registra el despacho solo si están los 8 datos obligatorios (política §10).

El conductor, el camión y la fecha los da el usuario; los mercados, km, duración y costo salen siempre
del último plan calculado por la tool de rutas, así el LLM no puede inventarlos.
"""
from __future__ import annotations
import json
from datetime import datetime
from typing import Optional
from langchain_core.tools import tool
from config import REGISTRO_PATH, FLOTA
from tools.pico_placa import esta_restringido
from tools.rutas import ULTIMO_PLAN
from utils import parse_fecha, parse_hhmm_a_min


def _clave_camion(camion: str) -> str | None:
    """Acepta 'LA-02' o la placa 'PBC-5671' y devuelve la clave de la flota."""
    c = (camion or "").strip().upper()
    for clave, datos in FLOTA.items():
        if c in (clave, datos["placa"].upper()):
            return clave
    return None


def validar_despacho(fecha, camion, conductor, mercados, km_totales, duracion_min, costo_usd) -> list[str]:
    falta = []
    if not (fecha or "").strip():
        falta.append("fecha")
    else:
        try:
            parse_fecha(fecha)
        except ValueError:
            falta.append("fecha (usa el formato AAAA-MM-DD)")
    if not (camion or "").strip():
        falta.append("camion")
    elif _clave_camion(camion) is None:
        falta.append(f"camion (no está en la flota: {', '.join(FLOTA)})")
    if not (conductor or "").strip():
        falta.append("conductor")
    elif len(conductor.strip()) < 3 or not any(c.isalpha() for c in conductor):
        falta.append("conductor (escribe el nombre completo)")
    if not mercados:
        falta.append("mercados")
    else:
        for i, m in enumerate(mercados, 1):
            if not str(m.get("mercado") or "").strip():
                falta.append(f"mercados[{i}].mercado")
            if not isinstance(m.get("cajas"), (int, float)) or m["cajas"] <= 0:
                falta.append(f"mercados[{i}].cajas")
    for nombre, v in (("km_totales", km_totales), ("duracion_min", duracion_min), ("costo_usd", costo_usd)):
        if v is None or v <= 0:
            falta.append(nombre)
    return falta


def registrar(fecha=None, camion=None, conductor=None, mercados=None, km_totales=None,
              duracion_min=None, costo_usd=None, ruta=REGISTRO_PATH) -> dict:
    falta = validar_despacho(fecha, camion, conductor, mercados, km_totales, duracion_min, costo_usd)
    if falta:
        return {"falta": falta}  # no se escribe nada
    linea = {"registrado": datetime.now().isoformat(timespec="seconds"),
             "fecha": parse_fecha(fecha).isoformat(), "camion": _clave_camion(camion),
             "conductor": conductor.strip(), "mercados": mercados, "km_totales": km_totales,
             "duracion_min": duracion_min, "costo_usd": costo_usd}
    with open(ruta, "a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    return {"ok": True, "mensaje": "Despacho registrado", "registro": linea}


def _problemas_del_plan(plan: dict, fecha: str, clave: str | None) -> list[str]:
    """Incoherencias entre el plan calculado y lo que se quiere registrar."""
    problemas = []
    if plan.get("registrado"):
        problemas.append("Este plan ya fue registrado. Calcula una ruta nueva para registrar otro despacho.")
    if plan.get("advertencias"):
        problemas.append("El plan tiene infracciones y no se puede registrar: " + " | ".join(plan["advertencias"]))
    capacidad = plan.get("capacidad")
    if clave and capacidad and FLOTA[clave]["capacidad"] != capacidad:
        problemas.append(f"El plan se calculó para un camión de {capacidad} cajas, pero {clave} lleva "
                         f"{FLOTA[clave]['capacidad']}. Recalcula la ruta con la capacidad correcta.")
    try:
        fecha_iso = parse_fecha(fecha).isoformat()
    except (ValueError, AttributeError):
        fecha_iso = None
    if fecha_iso and plan.get("fecha_explicita") and plan.get("fecha") != fecha_iso:
        problemas.append(f"El plan se calculó para el {plan['fecha']}, no para el {fecha_iso}. "
                         "Recalcula la ruta con la fecha correcta.")
    if clave and fecha_iso:
        placa = FLOTA[clave]["placa"]
        for v in plan["viajes"]:
            for p in v["paradas"]:
                a, b = parse_hhmm_a_min(p.get("llegada")), parse_hhmm_a_min(p.get("fin_descarga"))
                if p.get("zona") in ("A", "B") and a is not None and b is not None \
                        and esta_restringido(placa, parse_fecha(fecha_iso), a, b):
                    problemas.append(f"Pico y placa: {clave} ({placa}) no puede circular en zonas A y B el "
                                     f"{fecha_iso} a esa hora ({p['mercado']}, {p['llegada']}-{p['fin_descarga']}). "
                                     "Multa USD 115. Usa otro camión.")
    return problemas


def registrar_desde_plan(fecha=None, camion=None, conductor=None, plan: dict | None = None,
                         ruta=REGISTRO_PATH) -> dict:
    """Toma mercados (en orden de visita), km, duración y costo del plan calculado y registra."""
    usa_global = plan is None
    plan = ULTIMO_PLAN if usa_global else plan
    if not plan.get("viajes") or not plan.get("total"):
        pendientes = [f for f in validar_despacho(fecha, camion, conductor, None, None, None, None)
                      if f.split(" ")[0] in ("fecha", "camion", "conductor")]
        return {"falta": pendientes + ["plan_de_ruta (calcula la ruta antes de registrar)"]}

    basicos = [f for f in validar_despacho(fecha, camion, conductor, None, None, None, None)
               if f.split(" ")[0] in ("fecha", "camion", "conductor")]
    if basicos:
        return {"falta": basicos}
    problemas = _problemas_del_plan(plan, fecha, _clave_camion(camion))
    if problemas:
        return {"inconsistencias": problemas}

    mercados = [{"viaje": v["viaje"], "mercado": p["mercado"], "cajas": p["cajas"]}
                for v in plan["viajes"] for p in v["paradas"]]
    total = plan["total"]
    resultado = registrar(fecha, camion, conductor, mercados, total["km"], total["minutos_jornada"],
                          total["costo_usd"], ruta=ruta)
    if usa_global and resultado.get("ok"):
        plan["registrado"] = True
    return resultado


@tool
def registrar_despacho(fecha: Optional[str] = None, camion: Optional[str] = None,
                       conductor: Optional[str] = None) -> str:
    """Registra en registro_despachos.txt el último plan de despacho calculado. Solo se pasan fecha
    (AAAA-MM-DD), camion (LA-01, LA-02 o LA-03) y conductor; los mercados en orden, cajas, km, duración y
    costo se toman automáticamente del plan calculado. Si falta algo devuelve {"falta": [...]} y NO escribe
    el archivo. Si el plan no es válido para registrar (camión de otra capacidad, fecha distinta, pico y placa,
    infracciones o ya registrado) devuelve {"inconsistencias": [...]}.
    Llamar solo tras la confirmación explícita del usuario y después de calcular la ruta."""
    return json.dumps(registrar_desde_plan(fecha, camion, conductor), ensure_ascii=False)
