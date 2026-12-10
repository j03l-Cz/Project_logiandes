"""Clase 5: compara top_k=3 vs top_k=5 en el agente de Normativa. Ejecutar: python notebooks/experimento_top_k.py"""
import _ruta  # noqa
from agentes.normativa import consultar_normativa, responder_normativa

PREGUNTAS = [
    "¿Cuál es la multa por doble fila en la Amazonas?",
    "¿Hasta qué hora puedo descargar en el Centro Histórico?",
    "¿Qué camiones no pueden circular el martes por la mañana?",
    "¿Cuánto cuesta un viaje de 20 km que dura 2 horas?",
    "¿Cuál es el precio de la leche?",
]

if __name__ == "__main__":
    for q in PREGUNTAS:
        print(f"\n## {q}")
        for k in (3, 5):
            citas = [f"{s['cita']} ({s['similitud']})" for s in consultar_normativa(q, k)]
            print(f"- top_k={k} | recuperado: {citas}")
            print(f"  respuesta: {responder_normativa(q, k)}")
