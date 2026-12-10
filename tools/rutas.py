"""Tool de rutas (CVRP) sobre el grafo vial de Quito.

Algoritmo propio:
  1. Matriz de distancias con Dijkstra (weight="length") entre planta y paradas.
  2. Clarke-Wright (ahorros) para partir los pedidos en viajes con capacidad 120/200 y cadena de frío.
  3. Vecino más cercano + 2-opt para ordenar cada viaje.
  4. Simulación horaria con las reglas del reglamento/política (velocidades por zona, descargas,
     ventanas Zona A / Zona B, urgentes, 4 h por viaje, 8 h por jornada).
  5. Si la heurística deja infracciones y n <= MAX_EXACTO, reparación por búsqueda exhaustiva penalizada.
  `algoritmo="exacto"` fuerza la fuerza bruta (para la comparación del README).
"""
from __future__ import annotations
import itertools
import json
import re
from datetime import timedelta
import networkx as nx
from langchain_core.tools import tool
from config import (GRAFO_PATH, CAPACIDAD_MAXIMA, MAX_VIAJE_MIN, MAX_JORNADA_MIN, DESCARGA_BASE_MIN,
                    DESCARGA_MIN_POR_10_CAJAS, COSTO_KM, COSTO_HORA_CONDUCTOR, COSTO_FIJO_VIAJE,
                    VEL_ZONA_A, VEL_ZONA_B, VEL_ZONA_B_PICO, VEL_ZONA_C, VEL_AUTOPISTA, MAPA_PATH)
from utils import zona_de, normalizar, hhmm, parse_fecha_hora, parse_hhmm_a_min, buscar_planta

ULTIMO_PLAN: dict = {}   # lo consume tools/mapa.py (los nodos no viajan en el JSON del LLM)
PENALIZACION = 5000.0    # USD "virtuales" por infracción al buscar el mejor plan
MAX_EXACTO = 6
HW_TAGS = {"motorway", "motorway_link", "trunk", "trunk_link"}
AUTOPISTAS_NOMBRE = ("simon bolivar", "ruminahui", "maldonado")
_G = None


def cargar_grafo():
    """Carga el grafo desde disco (funciona sin internet)."""
    global _G
    if _G is None:
        import osmnx as ox
        _G = ox.load_graphml(str(GRAFO_PATH))
    return _G


# ------------------------------------------------------------------ validación
def validar_paradas(paradas: list[dict], capacidad_cajas: int) -> list[str]:
    errores = []
    if capacidad_cajas not in (120, 200):
        errores.append(f"capacidad_cajas debe ser 120 (liviano) o 200 (mediano), recibido {capacidad_cajas}")
    if not paradas:
        return errores + ["No hay paradas"]
    for i, p in enumerate(paradas, 1):
        nombre = p.get("mercado") or f"parada {i}"
        faltan = [k for k in ("mercado", "lat", "lon", "cajas") if p.get(k) in (None, "")]
        if faltan:
            errores.append(f"{nombre}: faltan {', '.join(faltan)}")
            continue
        if not isinstance(p["cajas"], (int, float)) or p["cajas"] <= 0:
            errores.append(f"{nombre}: cajas debe ser > 0 (recibido {p['cajas']})")
        elif p["cajas"] > CAPACIDAD_MAXIMA:
            errores.append(f"{nombre}: {p['cajas']} cajas supera la capacidad máxima ({CAPACIDAD_MAXIMA})")
        elif p["cajas"] > capacidad_cajas:
            errores.append(f"{nombre}: {p['cajas']} cajas no caben en un camión de {capacidad_cajas}; usa uno de 200")
    return errores


# ------------------------------------------------------------------ grafo / matrices
def _es_autopista(d: dict) -> bool:
    hw = d.get("highway")
    tags = hw if isinstance(hw, list) else [hw]
    if any(t in HW_TAGS for t in tags):
        return True
    nombre = d.get("name")
    nombres = nombre if isinstance(nombre, list) else [nombre]
    return any(any(k in normalizar(n) for k in AUTOPISTAS_NOMBRE) for n in nombres if n)


def _largo_autopista(G, camino) -> float:
    total = 0.0
    for u, v in zip(camino[:-1], camino[1:]):
        d = min(G.get_edge_data(u, v).values(), key=lambda e: e.get("length", 0.0))
        if _es_autopista(d):
            total += d.get("length", 0.0)
    return total


class Contexto:
    """Índice 0 = planta; 1..n = paradas."""

    def __init__(self, G, planta: dict, paradas: list[dict]):
        import osmnx as ox
        self.G = G
        self.puntos = [{"mercado": "PLANTA", "lat": planta["lat"], "lon": planta["lon"], "cajas": 0}] + list(paradas)
        self.n = len(paradas)
        self.cajas = [int(p["cajas"]) for p in self.puntos]
        self.urgente = [bool(p.get("urgente")) for p in self.puntos]
        self.limite = [parse_hhmm_a_min(p.get("hora_limite")) for p in self.puntos]
        self.zona = ["C"] + [zona_de(p["mercado"]) for p in paradas]
        self.nodos = [ox.distance.nearest_nodes(G, p["lon"], p["lat"]) for p in self.puntos]
        m = len(self.puntos)
        self.dist = [[0.0] * m for _ in range(m)]
        self.hw = [[0.0] * m for _ in range(m)]
        self.camino: dict[tuple[int, int], list] = {}
        for i in range(m):
            largos, caminos = nx.single_source_dijkstra(G, self.nodos[i], weight="length")
            for j in range(m):
                if i == j:
                    continue
                destino = self.nodos[j]
                if destino not in largos:
                    raise ValueError(f"No hay ruta vial entre {self.puntos[i]['mercado']} y {self.puntos[j]['mercado']}")
                self.dist[i][j] = largos[destino]
                self.hw[i][j] = _largo_autopista(G, caminos[destino])
                self.camino[(i, j)] = caminos[destino]


# ------------------------------------------------------------------ reglas horarias
def minutos_descarga(cajas: int) -> float:
    return DESCARGA_BASE_MIN + DESCARGA_MIN_POR_10_CAJAS * (cajas / 10)


def _velocidad(zona: str, t) -> float:
    if zona == "A":
        return VEL_ZONA_A
    if zona == "B":
        m = t.hour * 60 + t.minute
        return VEL_ZONA_B_PICO if (420 <= m < 540 or 1020 <= m < 1140) else VEL_ZONA_B
    return VEL_ZONA_C


def _min_tramo(dist_m: float, hw_m: float, zona: str, t) -> float:
    return (hw_m / 1000) / VEL_AUTOPISTA * 60 + ((dist_m - hw_m) / 1000) / _velocidad(zona, t) * 60


def _violaciones(ctx: Contexto, idx: int, t_lleg, t_fin, capacidad: int) -> list[str]:
    a = t_lleg.hour * 60 + t_lleg.minute
    b = t_fin.hour * 60 + t_fin.minute
    nombre, zona, v = ctx.puntos[idx]["mercado"], ctx.zona[idx], []
    if zona == "A":
        ok = (300 <= a and b <= 540) or (1200 <= a and b <= 1320)
        if not ok and capacidad <= 120 and 840 <= a and b <= 960 and ctx.cajas[idx] <= 40:
            ok = True  # liviano 14:00-16:00 hasta 40 cajas
        if not ok:
            v.append(f"{nombre} (Zona A): descarga {hhmm(a)}-{hhmm(b)} fuera de 05:00-09:00 / 20:00-22:00 "
                     f"→ multa USD 230 y retención del vehículo")
    elif zona == "B":
        if (a < 540 and b > 420) or (a < 1140 and b > 1020):
            v.append(f"{nombre} (Zona B): descarga {hhmm(a)}-{hhmm(b)} en hora pico (07-09 / 17-19)")
    if ctx.urgente[idx] and ctx.limite[idx] is not None and b > ctx.limite[idx]:
        v.append(f"{nombre}: urgente, termina {hhmm(b)} y el límite es {hhmm(ctx.limite[idx])}")
    return v


def simular_viaje(ctx: Contexto, orden: list[int], t0, capacidad: int) -> dict:
    t, pos, km, eventos, viol = t0, 0, 0.0, [], []
    for idx in orden:
        dm, hw = ctx.dist[pos][idx], ctx.hw[pos][idx]
        t_lleg = t + timedelta(minutes=_min_tramo(dm, hw, ctx.zona[idx], t))
        t_fin = t_lleg + timedelta(minutes=minutos_descarga(ctx.cajas[idx]))
        km += dm / 1000
        viol += _violaciones(ctx, idx, t_lleg, t_fin, capacidad)
        eventos.append({"idx": idx, "llegada": t_lleg, "fin": t_fin})
        t, pos = t_fin, idx
    frio = (t - t0).total_seconds() / 60
    if frio > MAX_VIAJE_MIN:
        viol.append(f"Cadena de frío: {frio:.0f} min hasta la última entrega (máx {MAX_VIAJE_MIN})")
    dm, hw = ctx.dist[pos][0], ctx.hw[pos][0]
    t_ret = t + timedelta(minutes=_min_tramo(dm, hw, ctx.zona[pos], t))
    km += dm / 1000
    return {"eventos": eventos, "km": km, "t_ret": t_ret, "violaciones": viol, "frio_min": frio}


def evaluar_plan(ctx: Contexto, viajes: list[list[int]], salida, capacidad: int) -> dict:
    t, detalle, costo, km, viol = salida, [], 0.0, 0.0, []
    for k, orden in enumerate(viajes, 1):
        s = simular_viaje(ctx, orden, t, capacidad)
        dur = (s["t_ret"] - t).total_seconds() / 60
        c = s["km"] * COSTO_KM + dur / 60 * COSTO_HORA_CONDUCTOR + COSTO_FIJO_VIAJE
        s.update(viaje=k, orden=orden, salida=t, duracion_min=dur, costo=c)
        detalle.append(s)
        t, costo, km, viol = s["t_ret"], costo + c, km + s["km"], viol + s["violaciones"]
    jornada = (t - salida).total_seconds() / 60
    if jornada > MAX_JORNADA_MIN:
        viol.append(f"Jornada de {jornada:.0f} min supera {MAX_JORNADA_MIN}: repartir entre dos camiones")
    return {"viajes": detalle, "costo": costo, "km": km, "minutos": jornada, "violaciones": viol,
            "objetivo": costo + PENALIZACION * len(viol)}


# ------------------------------------------------------------------ heurística
def _dist_ruta(ctx: Contexto, ruta: list[int]) -> float:
    cam = [0] + ruta + [0]
    return sum(ctx.dist[a][b] for a, b in zip(cam[:-1], cam[1:]))


def vecino_mas_cercano(ctx: Contexto, paradas: list[int]) -> list[int]:
    pendientes, ruta, pos = set(paradas), [], 0
    while pendientes:
        sig = min(pendientes, key=lambda j: ctx.dist[pos][j])
        ruta.append(sig)
        pendientes.remove(sig)
        pos = sig
    return ruta


def dos_opt(ctx: Contexto, ruta: list[int]) -> list[int]:
    mejor, mejor_d, mejora = ruta[:], _dist_ruta(ctx, ruta), True
    while mejora:
        mejora = False
        for i in range(len(mejor) - 1):
            for j in range(i + 1, len(mejor)):
                cand = mejor[:i] + mejor[i:j + 1][::-1] + mejor[j + 1:]
                d = _dist_ruta(ctx, cand)
                if d < mejor_d - 1e-6:
                    mejor, mejor_d, mejora = cand, d, True
    return mejor


def clarke_wright(ctx: Contexto, capacidad: int, salida) -> list[list[int]]:
    ids = range(1, ctx.n + 1)
    rutas = {i: [i] for i in ids}
    carga = {i: ctx.cajas[i] for i in ids}
    ruta_de = {i: i for i in ids}
    ahorros = sorted(((ctx.dist[0][i] + ctx.dist[j][0] - ctx.dist[i][j], i, j)
                      for i in ids for j in ids if i < j), reverse=True)
    for s, i, j in ahorros:
        if s <= 0:
            break
        ri, rj = ruta_de[i], ruta_de[j]
        if ri == rj or carga[ri] + carga[rj] > capacidad:
            continue
        a, b = rutas[ri], rutas[rj]
        if a[-1] == i and b[0] == j:
            nueva = a + b
        elif a[0] == i and b[-1] == j:
            nueva = b + a
        elif a[0] == i and b[0] == j:
            nueva = a[::-1] + b
        elif a[-1] == i and b[-1] == j:
            nueva = a + b[::-1]
        else:
            continue
        if simular_viaje(ctx, nueva, salida, capacidad)["frio_min"] > MAX_VIAJE_MIN:
            continue
        rutas[ri], carga[ri] = nueva, carga[ri] + carga[rj]
        for x in rutas[rj]:
            ruta_de[x] = ri
        del rutas[rj], carga[rj]
    return list(rutas.values())


def ordenar_viajes(ctx: Contexto, viajes: list[list[int]]) -> list[list[int]]:
    """Prioridad (política §9): urgentes primero, luego Zona A, luego mayor carga."""
    return sorted(viajes, key=lambda v: (0 if any(ctx.urgente[i] for i in v) else 1,
                                         0 if any(ctx.zona[i] == "A" for i in v) else 1,
                                         -sum(ctx.cajas[i] for i in v)))


def heuristica(ctx: Contexto, capacidad: int, salida) -> list[list[int]]:
    viajes = [dos_opt(ctx, vecino_mas_cercano(ctx, v)) for v in clarke_wright(ctx, capacidad, salida)]
    return ordenar_viajes(ctx, viajes)


# ------------------------------------------------------------------ búsqueda exhaustiva
def _particiones(items: list[int], cap: int, cajas: list[int]):
    if not items:
        yield []
        return
    primero, resto = items[0], items[1:]
    for p in _particiones(resto, cap, cajas):
        yield [[primero]] + p
        for i, g in enumerate(p):
            if sum(cajas[x] for x in g) + cajas[primero] <= cap:
                yield p[:i] + [[primero] + g] + p[i + 1:]


def exacto(ctx: Contexto, capacidad: int, salida) -> tuple[list[list[int]], dict]:
    """Fuerza bruta: todas las particiones x orden de viajes x permutaciones. Solo para n pequeño."""
    if ctx.n > MAX_EXACTO:
        raise ValueError(f"La búsqueda exhaustiva se limita a {MAX_EXACTO} paradas")
    mejor = None
    for part in _particiones(list(range(1, ctx.n + 1)), capacidad, ctx.cajas):
        for orden_g in itertools.permutations(range(len(part))):
            grupos = [part[i] for i in orden_g]
            for ordenes in itertools.product(*[itertools.permutations(g) for g in grupos]):
                viajes = [list(o) for o in ordenes]
                ev = evaluar_plan(ctx, viajes, salida, capacidad)
                if mejor is None or ev["objetivo"] < mejor[1]["objetivo"]:
                    mejor = (viajes, ev)
    return mejor


# ------------------------------------------------------------------ salida
def _formatear(ctx: Contexto, ev: dict, algoritmo: str, notas: list[str]) -> dict:
    viajes_out, viajes_mapa = [], []
    for s in ev["viajes"]:
        cam_idx = [0] + s["orden"] + [0]
        nodos = []
        for a, b in zip(cam_idx[:-1], cam_idx[1:]):
            tramo = ctx.camino[(a, b)]
            nodos += tramo if not nodos else tramo[1:]
        paradas = [{"orden": k, "mercado": ctx.puntos[e["idx"]]["mercado"], "zona": ctx.zona[e["idx"]],
                    "cajas": ctx.cajas[e["idx"]], "llegada": e["llegada"].strftime("%H:%M"),
                    "fin_descarga": e["fin"].strftime("%H:%M"), "lat": ctx.puntos[e["idx"]]["lat"],
                    "lon": ctx.puntos[e["idx"]]["lon"]} for k, e in enumerate(s["eventos"], 1)]
        viajes_mapa.append({"viaje": s["viaje"], "nodos": nodos, "paradas": paradas})
        viajes_out.append({
            "viaje": s["viaje"], "salida": s["salida"].strftime("%H:%M"), "regreso": s["t_ret"].strftime("%H:%M"),
            "cajas": sum(ctx.cajas[i] for i in s["orden"]), "km": round(s["km"], 2),
            "minutos": round(s["duracion_min"]), "costo_usd": round(s["costo"], 2),
            "paradas": [{k: v for k, v in p.items() if k not in ("lat", "lon")} for p in paradas],
            "advertencias": s["violaciones"]})
    planta = {"lat": ctx.puntos[0]["lat"], "lon": ctx.puntos[0]["lon"]}
    total = {"cajas": sum(v["cajas"] for v in viajes_out), "viajes": len(viajes_out),
             "km": round(ev["km"], 2), "minutos_jornada": round(ev["minutos"]),
             "costo_usd": round(ev["costo"], 2)}
    ULTIMO_PLAN.clear()
    ULTIMO_PLAN.update({"planta": planta, "viajes": viajes_mapa, "total": total})
    return {"ok": True, "algoritmo": algoritmo, "viajes": viajes_out, "total": total,
            "advertencias": ev["violaciones"], "notas": notas}


def planificar_despacho(paradas: list[dict], capacidad_cajas: int, hora_salida: str,
                        algoritmo: str = "heuristica", generar_mapa: bool = True) -> dict:
    ULTIMO_PLAN.clear()  # un cálculo fallido no debe dejar un plan viejo disponible para registrar
    errores = validar_paradas(paradas, capacidad_cajas)
    if errores:
        return {"ok": False, "errores": errores}
    try:
        salida = parse_fecha_hora(hora_salida)
    except ValueError as e:
        return {"ok": False, "errores": [str(e)]}
    G = cargar_grafo()
    ctx = Contexto(G, buscar_planta(), paradas)
    notas = []
    if algoritmo == "exacto":
        viajes, ev = exacto(ctx, capacidad_cajas, salida)
    else:
        viajes = heuristica(ctx, capacidad_cajas, salida)
        ev = evaluar_plan(ctx, viajes, salida, capacidad_cajas)
        if ev["violaciones"] and ctx.n <= MAX_EXACTO:
            v2, ev2 = exacto(ctx, capacidad_cajas, salida)
            if ev2["objetivo"] < ev["objetivo"]:
                viajes, ev = v2, ev2
                notas.append("La heurística dejaba infracciones; se reordenó/reagrupó por búsqueda exhaustiva.")
    resultado = _formatear(ctx, ev, algoritmo, notas)
    ULTIMO_PLAN.update({
        "capacidad": capacidad_cajas,
        "fecha": salida.date().isoformat(),
        "fecha_explicita": bool(re.match(r"^\s*\d{4}-\d{2}-\d{2}", hora_salida)),
        "advertencias": list(ev["violaciones"]),
    })
    if generar_mapa:
        try:
            from tools.mapa import generar_mapa as dibujar
            resultado["mapa"] = dibujar(ULTIMO_PLAN, G, MAPA_PATH)
        except Exception as e:  # el mapa no debe tumbar el cálculo
            resultado["notas"].append(f"No se pudo generar el mapa: {e}")
    return resultado


@tool
def calcular_ruta_despacho(paradas: list[dict], capacidad_cajas: int, hora_salida: str) -> str:
    """Calcula el plan de despacho (CVRP) desde la planta: agrupa pedidos en viajes según la capacidad del
    camión, ordena cada viaje, aplica velocidades por zona, tiempos de descarga, ventanas de la Zona A,
    cadena de frío (4 h/viaje) y jornada (8 h), y devuelve JSON con orden, km, minutos y costo por viaje.
    paradas: [{"mercado": str, "lat": float, "lon": float, "cajas": int, "urgente": bool,
    "hora_limite": "HH:MM" (opcional)}]. capacidad_cajas: 200 (mediano) o 120 (liviano).
    hora_salida: "AAAA-MM-DD HH:MM". Genera mapa_despacho.html."""
    return json.dumps(planificar_despacho(paradas, capacidad_cajas, hora_salida), ensure_ascii=False)
