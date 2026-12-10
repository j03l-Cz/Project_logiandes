"""Fábrica de modelos (LLM y embeddings) para todo el proyecto."""
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from config import MODELO_LLM, MODELO_EMBEDDINGS, TEMPERATURE


def get_llm(temperature: float = TEMPERATURE) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(model=MODELO_LLM, temperature=temperature)


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(model=MODELO_EMBEDDINGS)


def texto_de(mensaje) -> str:
    """Gemini puede devolver content como str o como lista de bloques."""
    c = mensaje.content
    if isinstance(c, str):
        return c
    return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in c)
