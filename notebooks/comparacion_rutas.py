"""Comparación del algoritmo propio contra la solución exacta (fuerza bruta).

Mide tres variantes sobre los mismos pedidos:
  - Heurística pura: Clarke-Wright + vecino más cercano + 2-opt, sin ningún respaldo.
  - Heurística + reparación: lo que usa la tool (si hay infracciones y n <= 6, busca el plan exacto).
  - Exacto: fuerza bruta sobre todas las particiones, órdenes de viaje y permutaciones.

No necesita la API de Gemini: ubica los mercados directamente en las fichas.
Ejecutar:  python notebooks/comparacion_rutas.py   y pegar la tabla en el README.
"""
import time
import _ruta  # noqa
from tools import rutas as R
from utils import parse_fichas, normalizar, buscar_planta, parse_fecha_hora

CAPACIDAD = 200
SALIDA = "2026-12-15 05:15"
PEDIDOS = [("San Roque", 80, True, "08:00"), ("Central", 120, False, None), ("Santa Clara", 60, False, None),
           ("Iñaquito", 90, False, None), ("La Floresta", 40, False, None)]


def armar_paradas(n: int) -> list[dict]:
    fichas = {normalizar(f["Nombre"]): f for f in parse_fichas()}
    paradas = []
    for nombre, cajas, urgente, limite in PEDIDOS[:n]:
        f = fichas[normalizar(nombre)]
        paradas.append({"mercado": f["Nombre"], "lat": f["lat"], "lon": f["lon"], "cajas": cajas,
                        "urgente": urgente, "hora_limite": limite})
    return paradas


def medir(nombre: str, funcion):
    t0 = time.perf_counter()
    viajes, ev = funcion()
    return {"algoritmo": nombre, "viajes": len(viajes), "km": ev["km"], "min": ev["minutos"],
            "costo": ev["costo"], "infracciones": len(ev["violaciones"]),
            "segundos": time.perf_counter() - t0}


if __name__ == "__main__":
    G, salida, planta = R.cargar_grafo(), parse_fecha_hora(SALIDA), buscar_planta()
    filas = []
    for n in (4, 5):
        ctx = R.Contexto(G, planta, armar_paradas(n))

        def pura():
            v = R.heuristica(ctx, CAPACIDAD, salida)
            return v, R.evaluar_plan(ctx, v, salida, CAPACIDAD)

        def reparada():
            v, ev = pura()
            if ev["violaciones"] and ctx.n <= R.MAX_EXACTO:
                v2, ev2 = R.exacto(ctx, CAPACIDAD, salida)
                if ev2["objetivo"] < ev["objetivo"]:
                    return v2, ev2
            return v, ev

        filas.append((n, medir("Heurística pura", pura)))
        filas.append((n, medir("Heurística + reparación", reparada)))
        filas.append((n, medir("Exacto (fuerza bruta)", lambda: R.exacto(ctx, CAPACIDAD, salida))))

    print("| N paradas | Algoritmo | Viajes | km | min jornada | costo USD | infracciones | tiempo (s) |")
    print("|---|---|---|---|---|---|---|---|")
    for n, f in filas:
        print(f"| {n} | {f['algoritmo']} | {f['viajes']} | {f['km']:.1f} | {f['min']:.0f} | "
              f"{f['costo']:.2f} | {f['infracciones']} | {f['segundos']:.2f} |")
    print("\nLectura: una solución con infracciones no es válida aunque sea más barata; el exacto es la "
          "referencia de calidad cuando el número de paradas lo permite.")
