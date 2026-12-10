"""Clase 1: tamaño en tokens de las fichas y el grafo vs. el prompt real. Ejecutar y copiar la tabla al README."""
import _ruta  # noqa
from config import FICHAS_PATH, GRAFO_PATH, REGLAMENTO_PATH, POLITICA_PATH
from modelos import get_llm
from prompts import ORQUESTADOR_PROMPT

if __name__ == "__main__":
    llm = get_llm()
    def tokens(texto): return llm.get_num_tokens(texto)  # requiere API; alternativa aprox: len(texto)//4
    filas = {
        "51 fichas de mercados": FICHAS_PATH.read_text(encoding="utf-8"),
        "Grafo GraphML (24 459 nodos / 58 458 aristas)": GRAFO_PATH.read_text(encoding="utf-8", errors="ignore"),
        "Reglamento": REGLAMENTO_PATH.read_text(encoding="utf-8"),
        "Política": POLITICA_PATH.read_text(encoding="utf-8"),
        "System prompt del orquestador": ORQUESTADOR_PROMPT,
    }
    print("| Contenido | Caracteres | Tokens |\n|---|---|---|")
    for k, v in filas.items():
        print(f"| {k} | {len(v):,} | {tokens(v):,} |")
