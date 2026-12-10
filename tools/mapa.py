"""Mapa folium del despacho: polilíneas sobre nodos del grafo, marcadores numerados, color por viaje."""
from __future__ import annotations
import folium
from config import MAPA_PATH

# Mosaicos Esri World Street Map: gratuitos y SIN API key (CARTO ya la exige). Alternativa sin clave:
# "OpenStreetMap" (solo funciona si el mapa se abre desde http://, como hace servidor.py, no con doble clic).
TILES_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"
TILES_ATTR = "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, OpenStreetMap contributors"

COLORES = ["#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b"]


def generar_mapa(plan: dict, G, ruta=MAPA_PATH) -> str:
    planta = plan["planta"]
    m = folium.Map(location=[planta["lat"], planta["lon"]], zoom_start=12, tiles=TILES_URL, attr=TILES_ATTR, max_zoom=19)
    folium.Marker([planta["lat"], planta["lon"]], tooltip="Planta LogiAndes (Quito Sur)",
                  icon=folium.Icon(color="black", icon="home")).add_to(m)
    for k, viaje in enumerate(plan["viajes"]):
        color = COLORES[k % len(COLORES)]
        puntos = [(G.nodes[n]["y"], G.nodes[n]["x"]) for n in viaje["nodos"]]
        folium.PolyLine(puntos, color=color, weight=5, opacity=0.85,
                        tooltip=f"Viaje {viaje['viaje']}").add_to(m)
        for p in viaje["paradas"]:
            html = (f'<div style="background:{color};color:#fff;border-radius:50%;width:26px;height:26px;'
                    f'line-height:26px;text-align:center;font-weight:bold;border:2px solid #fff;">'
                    f'{p["orden"]}</div>')
            folium.Marker([p["lat"], p["lon"]], icon=folium.DivIcon(html=html, icon_size=(26, 26),
                          icon_anchor=(13, 13)),
                          popup=f'V{viaje["viaje"]}·{p["orden"]} {p["mercado"]} — {p["cajas"]} cajas, '
                                f'llegada {p["llegada"]}').add_to(m)
    m.save(str(ruta))
    return str(ruta)