"""Agente de Lugares (RAG). Un chunk por ficha; lat/lon en metadata, no en el texto embebido."""
from __future__ import annotations
import difflib
import json
from functools import lru_cache
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.tools import tool
from config import CHROMA_DIR, TOP_K_LUGARES, UMBRAL_DESAMBIGUACION, UMBRAL_FUZZY_NOMBRE
from modelos import get_embeddings
from utils import parse_fichas, normalizar, quitar_prefijo_mercado


def ficha_a_texto(f: dict) -> str:
    """Texto descriptivo que se embebe (sin coordenadas)."""
    return (f"Mercado {f.get('Nombre','')} ({f.get('Tipo','')}). Dirección: {f.get('Dirección','')}. "
            f"Parroquia: {f.get('Parroquia','')}, {f.get('Administración zonal','')}. "
            f"Días de atención: {f.get('Días de atención','')}. Horario: {f.get('Horario','')}.")


@lru_cache(maxsize=1)
def get_coleccion() -> Chroma:
    vs = Chroma(collection_name="lugares", embedding_function=get_embeddings(),
                persist_directory=str(CHROMA_DIR), collection_metadata={"hnsw:space": "cosine"})
    if vs._collection.count() == 0:
        fichas = parse_fichas()
        docs = [Document(page_content=ficha_a_texto(f),
                         metadata={"id": f["ID"], "nombre": f["Nombre"], "lat": f["lat"], "lon": f["lon"]})
                for f in fichas]
        vs.add_documents(docs, ids=[f["ID"] for f in fichas])
    return vs


def _coincidencia_por_nombre(descripcion: str) -> dict | None:
    """Mitigación de fallos semánticos: nombre exacto o casi exacto (typos) gana a la búsqueda vectorial."""
    q = quitar_prefijo_mercado(descripcion)
    mejor, mejor_r = None, 0.0
    for f in parse_fichas():
        n = quitar_prefijo_mercado(f["Nombre"])
        r = 1.0 if n == q else difflib.SequenceMatcher(None, n, q).ratio()
        if r > mejor_r:
            mejor, mejor_r = f, r
    if mejor and mejor_r >= UMBRAL_FUZZY_NOMBRE:
        return {"nombre": mejor["Nombre"], "lat": mejor["lat"], "lon": mejor["lon"], "similitud": 1.0}
    return None


def buscar_lugar(descripcion: str, top_k: int = TOP_K_LUGARES) -> list[dict]:
    """Lista [{nombre, lat, lon, similitud}] ordenada de mayor a menor similitud."""
    directo = _coincidencia_por_nombre(descripcion)
    if directo:
        return [directo]
    res = get_coleccion().similarity_search_with_score(descripcion, k=top_k)
    return [{"nombre": d.metadata["nombre"], "lat": d.metadata["lat"], "lon": d.metadata["lon"],
             "similitud": round(1 - s, 4)} for d, s in res]


def detectar_ambiguedad(candidatos: list[dict], umbral: float = UMBRAL_DESAMBIGUACION) -> list[dict]:
    """Candidatos dentro del umbral respecto al mejor; si son >1 hay que desambiguar."""
    if len(candidatos) < 2:
        return []
    top = candidatos[0]["similitud"]
    cercanos = [c for c in candidatos if top - c["similitud"] < umbral]
    return cercanos if len(cercanos) > 1 else []


@tool
def buscar_lugar_tool(descripcion: str, top_k: int = TOP_K_LUGARES) -> str:
    """Ubica un mercado de Quito a partir de su nombre o descripción y devuelve nombre, lat y lon.
    Si hay varios candidatos casi igual de probables devuelve requiere_desambiguacion=true y la pregunta
    que debes hacerle al usuario."""
    cand = buscar_lugar(descripcion, top_k)
    amb = detectar_ambiguedad(cand)
    salida = {"candidatos": cand, "requiere_desambiguacion": bool(amb)}
    if amb:
        nombres = [c["nombre"] for c in amb]
        salida["pregunta"] = "¿Te refieres a " + ", ".join(nombres[:-1]) + f" o a {nombres[-1]}?"
    return json.dumps(salida, ensure_ascii=False)
