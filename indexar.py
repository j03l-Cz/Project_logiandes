"""Construye (una sola vez) las colecciones Chroma 'normativa' y 'lugares'."""
from agentes import normativa, lugares

if __name__ == "__main__":
    n = normativa.get_coleccion()._collection.count()
    l = lugares.get_coleccion()._collection.count()
    print(f"normativa: {n} secciones | lugares: {l} fichas")
