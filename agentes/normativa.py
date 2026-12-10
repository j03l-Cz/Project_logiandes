"""Agente de Normativa (RAG). Chunking por sección numerada, citas por número de sección."""
from __future__ import annotations
import re
from functools import lru_cache
from pathlib import Path
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.tools import tool
from config import CHROMA_DIR, REGLAMENTO_PATH, POLITICA_PATH, TOP_K_NORMATIVA
from modelos import get_embeddings, get_llm, texto_de
from prompts import NORMATIVA_PROMPT

SEC_RE = re.compile(r"^(\d{1,2})\.\s+([A-ZÁÉÍÓÚÑ0-9 ,/\-()]+?)\s*$", re.M)
DOCS = [(REGLAMENTO_PATH, "Reglamento"), (POLITICA_PATH, "Política")]
SIN_INFO = "No tengo esa información"


def trocear_por_seccion(texto: str, etiqueta: str) -> list[Document]:
    """Un Document por sección numerada (no por número de caracteres)."""
    texto = texto.replace("\r\n", "\n")
    marcas = list(SEC_RE.finditer(texto))
    docs = []
    for i, m in enumerate(marcas):
        fin = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        cuerpo = texto[m.start():fin].strip()
        docs.append(Document(
            page_content=f"{etiqueta} — Sección {m.group(1)}: {cuerpo}",
            metadata={"documento": etiqueta, "seccion": int(m.group(1)),
                      "titulo": m.group(2).strip(), "cita": f"{etiqueta} §{m.group(1)}"},
        ))
    return docs


@lru_cache(maxsize=1)
def get_coleccion() -> Chroma:
    vs = Chroma(collection_name="normativa", embedding_function=get_embeddings(),
                persist_directory=str(CHROMA_DIR), collection_metadata={"hnsw:space": "cosine"})
    if vs._collection.count() == 0:
        docs = []
        for ruta, etiqueta in DOCS:
            docs += trocear_por_seccion(Path(ruta).read_text(encoding="utf-8"), etiqueta)
        vs.add_documents(docs, ids=[f"{d.metadata['documento']}-{d.metadata['seccion']}" for d in docs])
    return vs


def consultar_normativa(pregunta: str, top_k: int = TOP_K_NORMATIVA) -> list[dict]:
    """Devuelve las top_k secciones con su cita y similitud (1 - distancia coseno)."""
    res = get_coleccion().similarity_search_with_score(pregunta, k=top_k)
    return [{"cita": d.metadata["cita"], "titulo": d.metadata["titulo"],
             "texto": d.page_content, "similitud": round(1 - s, 4)} for d, s in res]


def responder_normativa(pregunta: str, top_k: int = TOP_K_NORMATIVA) -> str:
    secciones = consultar_normativa(pregunta, top_k)
    contexto = "\n\n".join(f"[{s['cita']}] {s['texto']}" for s in secciones)
    msg = get_llm().invoke(NORMATIVA_PROMPT.format(contexto=contexto, pregunta=pregunta))
    return texto_de(msg).strip()


@tool
def consultar_normativa_tool(pregunta: str, top_k: int = TOP_K_NORMATIVA) -> str:
    """Responde preguntas sobre el reglamento de circulación de carga y la política de despacho/flota de
    LogiAndes (multas, horarios, zonas, pico y placa, capacidades, costos, jornada, cadena de frío).
    Devuelve la respuesta con cita de sección. Si no está en la normativa responde 'No tengo esa información'."""
    return responder_normativa(pregunta, top_k)
