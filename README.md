# LogiAndes — Asistente multiagente de despacho

**Integrantes:**  · **Empresa:** LogiAndes S.A. (lácteos, Quito)

Asistente de logística con orquestador LangChain 1.x + Gemini que responde normativa (RAG), ubica mercados (RAG),
lee notas de pedido (multimodal), calcula rutas CVRP sobre el grafo vial, registra despachos y dibuja el mapa.

## Instalación
```bash
pip install -r requirements.txt
cp .env.example .env        # y escribe GOOGLE_API_KEY=...
python indexar.py           # crea las colecciones Chroma (normativa, lugares)
python run_escenario.py     # escenario completo del enunciado
python run_casos_control.py # casos de control 1-6
pytest tests/               # controles sin LLM
```
El grafo (`datos_mapa/grafo_logiandes_drive.graphml`) se carga desde disco: la ruta funciona sin internet.

## Arquitectura
```mermaid
flowchart LR
  U[Usuario + imagen] --> O[Orquestador<br/>create_agent + InMemorySaver]
  O --> N[consultar_normativa<br/>RAG normativa]
  O --> L[buscar_lugar<br/>RAG lugares]
  O --> M[leer_nota_pedido<br/>Gemini multimodal]
  O --> P[verificar_pico_placa]
  O --> R[calcular_ruta_despacho<br/>CVRP + grafo]
  O --> A[registrar_despacho<br/>control de campos]
  R --> F[mapa_despacho.html<br/>folium]
```

| Módulo | Archivo | Qué hace |
|---|---|---|
| Normativa | `agentes/normativa.py` | Chunk por sección numerada, metadata `seccion`/`cita`, prompt con "No tengo esa información" |
| Lugares | `agentes/lugares.py` | 1 chunk por ficha, lat/lon en metadata, desambiguación por umbral 0.03, respaldo por nombre exacto/difuso |
| Multimodal | `agentes/multimodal.py` | Few-Shot → JSON; rechaza notas sin `mercado` o `cajas` (política §11) |
| Acción | `agentes/accion.py` | Valida los 8 campos de política §10; devuelve `{"falta": [...]}` sin escribir |
| Rutas | `tools/rutas.py` | CVRP: Dijkstra + Clarke-Wright + NN + 2-opt + simulación horaria + reparación exhaustiva |
| Pico y placa | `tools/pico_placa.py` | Restricción por placa y camión alternativo |
| Mapa | `tools/mapa.py` | `PolyLine` sobre nodos del grafo, marcadores numerados, color por viaje |
| Orquestador | `agentes/orquestador.py` | 6 tools, memoria por `thread_id`, reglas de decisión en el system prompt |

## Algoritmo de rutas
1. Cada parada se ancla al nodo más cercano (`ox.distance.nearest_nodes`); matriz con `nx.single_source_dijkstra(weight="length")`.
2. **Clarke-Wright** agrupa en viajes (capacidad 120/200, rechazando uniones que rompan 4 h de frío); cada viaje se ordena con **vecino más cercano + 2-opt**.
3. **Simulación horaria**: velocidades por zona (A 12, B 20/12 pico, C 35, autopista 50 km/h por tag `highway` o nombre de vía), descarga 15 min + 1 min/10 cajas, ventanas de la Zona A (05–09, 20–22), descarga prohibida en Zona B en horas pico, límite de urgentes, 4 h por viaje, 8 h por jornada. Costo = km·0,85 + horas·6,50 + 12 por viaje.
4. Prioridad (política §9): viajes con urgentes primero, luego Zona A, luego mayor carga.
5. Si la heurística deja infracciones y hay ≤ 6 paradas, se repara con búsqueda exhaustiva penalizada (`algoritmo="exacto"` también la fuerza para comparar).

**Comparación heurística vs fuerza bruta:** `python notebooks/comparacion_rutas.py` → pegar tabla aquí.

## Decisiones de diseño
- **Chunking:** por sección numerada, para que la cita (`Reglamento §8`) sea exacta y cada regla quede completa.
- **top_k:** 3 por defecto en normativa; comparar 3 vs 5 con `notebooks/experimento_top_k.py` y anotar resultados aquí.
- **temperature=0 y `gemini-3.1-flash-lite`:** extracción JSON y uso de tools deben ser deterministas; modelo ligero y barato para tareas de baja complejidad. Costo por conversación: _(estimar con tokens reales)_.
- **Tokens (Clase 1):** `python notebooks/tokens_clase1.py`. Las fichas y el grafo no se envían completos al prompt: el grafo es inmanejable para un LLM y las fichas se recuperan por similitud (solo `top_k` entran al contexto).
- **Coordenadas fuera del embedding:** las coordenadas no tienen semántica útil en el texto y degradarían la similitud; van en metadata.
- **Caso de fallo semántico (Clase 4):** _(documentar tras probar)_ p. ej. nombres populares o typos ("Iñaquito" escrito "Inaquito"). Mitigación implementada: coincidencia exacta/difusa por nombre (`difflib`, umbral 0.88) antes de la búsqueda vectorial, más desambiguación.
- **Un solo tool de ruta con firma exacta:** `calcular_ruta_despacho(paradas, capacidad_cajas, hora_salida)`; el pico y placa vive en `verificar_pico_placa` porque la firma no incluye camión ni fecha.

## Limitaciones
- Velocidad por tramo según la zona del destino (no por nodo); feriados no modelados en pico y placa.
- Vías prohibidas para camiones medianos (reglamento §7) no se excluyen del grafo.
- Tiempo de recarga en planta entre viajes se asume 0 (la política no lo define).
- Búsqueda exhaustiva limitada a 6 paradas.
- Umbral de desambiguación y de coincidencia difusa a calibrar con los datos reales.
- El código se entregó sin ejecutar: validar con `pytest` y los scripts `run_*` antes de grabar el video.
