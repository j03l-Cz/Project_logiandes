# LogiAndes — Asistente multiagente de despacho

## **Integrantes:** 
- Thomas Cortez Villon
- Naholy Cantos Pluas
- Coyago Zambrano Joel
- Antonhy López Macías 

**Empresa:** LogiAndes S.A. (lácteos, Quito)

**Video de demostración:** https://www.dropbox.com/scl/fi/9t87awlp8rlxtiirgjuq4/lv_0_20261213011422.mp4?rlkey=zms5f97rvg6y5jxbo7r0t0ufa&st=lfw9eowl&dl=0

Asistente de logística con orquestador LangChain 1.x + Gemini que responde normativa (RAG), ubica mercados (RAG),
lee notas de pedido (multimodal), calcula rutas CVRP sobre el grafo vial, registra despachos y dibuja el mapa.

## Instalación y uso
```bash
pip install -r requirements.txt #  python -m pip install -r requirements.txt
cp .env.example .env        # GOOGLE_API_KEY=...
python indexar.py           # crea las colecciones Chroma (normativa, lugares)
python servidor.py          # abre la interfaz en http://127.0.0.1:8000
pytest tests/               # controles sin LLM (también disponibles desde la interfaz)
```

`python servidor.py --puerto 9000 --no-abrir` cambia el puerto y evita abrir el navegador. El servidor solo escucha en `127.0.0.1`.
El grafo (`datos_mapa/grafo_logiandes_drive.graphml`) se carga desde disco: la ruta funciona sin internet.

## Interfaz web (8 bits)
Pantalla única en blanco y negro con tipografía *Press Start 2P* y estética de videojuego.

| Control | Qué hace |
|---|---|
| Chat | Conversa con el orquestador; la memoria es por sesión (`thread_id` generado en el navegador) |
| Adjuntar nota | Sube la imagen de la nota de pedido (PNG/JPG/WEBP, máx. 8 MB, validada en el servidor) |
| Abrir mapa | Abre `mapa_despacho.html` (folium) en otra pestaña |
| Ver registro | Muestra `registro_despachos.txt` en el chat |
| **Casos de prueba** | Un panel permite elegir el escenario completo o un caso de control 1-6 (o todos); la conversación y las respuestas aparecen en el chat principal, con un veredicto `OK`/`REVISAR`. También corre los controles sin LLM con `pytest` |
| Panel Phoenix | Abre el panel de trazas (`http://localhost:6006`); al lado se ve el estado de Phoenix |
| Nueva sesión | Limpia el chat, genera otro `thread_id` y descarta el último plan calculado |

**Fuente sin internet:** la página pide la fuente a Google Fonts. Para usarla offline, descarga `PressStart2P-Regular.ttf` y guárdala en `web/fonts/`; se carga automáticamente. Sin fuente cae a monoespaciada.

**Casos de prueba:** definidos como datos en `casos.py`. Cada caso se escribe en el chat como si lo enviara el usuario, en una sesión nueva (memoria aislada), y termina con un veredicto por palabras clave (`OK` / `REVISAR`); si dice `REVISAR`, se lee la respuesta a mano. Si Gemini responde 503 (saturado), el servidor reintenta hasta 3 veces.

## Trazabilidad con Phoenix
- `python servidor.py` arranca Phoenix en segundo plano (`trazabilidad.py`) y lo apaga al detener el servidor con `Ctrl+C`. Cerrar la pestaña del navegador no detiene nada.
- Botón **Panel Phoenix** → proyecto *LogiAndes*: cada mensaje es una traza con las herramientas llamadas, los tokens de cada llamada a Gemini y los tiempos. Cada conversación es una sesión (`thread_id`).
- Bajo cada respuesta se muestra un resumen: herramientas, tokens (entrada/salida), llamadas al modelo, segundos y tokens por segundo. La misma línea se imprime en la consola del servidor; el log de Phoenix está en `.phoenix/phoenix.log`.
- El panel **Logs de trazabilidad** de la interfaz (HTMX, incluido en `web/htmx.min.js`) muestra los últimos 50 mensajes y sus errores.
- Las trazas se guardan en `.phoenix/`. Si Phoenix no está instalado, la app funciona igual, sin trazabilidad.
- El puerto se cambia con `PHOENIX_PORT` en `.env`.

## Arquitectura
```mermaid
flowchart LR
  W[Navegador<br/>web/index.html] -->|JSON /api/*| S[servidor.py<br/>http.server]
  S --> O[Orquestador<br/>create_agent + InMemorySaver]
  S --> C[casos.py<br/>casos de prueba]
  S --> T[pytest tests/]
  O --> N[consultar_normativa<br/>RAG normativa]
  O --> L[buscar_lugar<br/>RAG lugares]
  O --> M[leer_nota_pedido<br/>Gemini multimodal]
  O --> P[verificar_pico_placa]
  O --> R[calcular_ruta_despacho<br/>CVRP + grafo]
  O --> A[registrar_despacho<br/>control de campos]
  R --> F[mapa_despacho.html<br/>folium]
  F -->|GET /mapa| W
```

| Módulo | Archivo | Qué hace |
|---|---|---|
| Interfaz | `web/index.html` | Chat, adjuntos, panel de casos de prueba; sin librerías externas |
| Servidor | `servidor.py` | API JSON (`/api/chat`, `/api/casos`, `/api/nota`, `/api/pytest`, `/api/registro`, `/api/reiniciar`, `/api/estado`) y archivos estáticos; un turno del agente a la vez |
| Trazabilidad | `trazabilidad.py` | Servidor Phoenix, registro de trazas y resumen por turno |
| Casos de prueba | `casos.py` | Escenario completo + casos de control 1-6 con su veredicto por palabras clave |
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
- La interfaz web se probó con un orquestador simulado; validar con la API key real (`pytest` y el botón CASOS DE PRUEBA) antes de grabar el video.
- La interfaz y el servidor son locales de un solo usuario: el servidor no tiene autenticación y por eso solo escucha en `127.0.0.1`.

---

## Análisis de resultados


```bash
python -X utf8 notebooks/comparacion_rutas.py > rutas.txt
python -X utf8 notebooks/experimento_top_k.py > top_k.txt
python -X utf8 notebooks/tokens_clase1.py > tokens.txt
```


### 1. Casos de prueba

| Caso | Resultado | Observación |
|---|---|---|
| Escenario completo | OK | 350 cajas, 3 viajes, 49,59 km, 299 min, USD 110,49. Registró tras recibir conductor y confirmación |
| 1. Multa por doble fila | OK | USD 60, citando Reglamento §8 |
| 2. Precio de la leche | OK | No inventó el dato |
| 3. Mercado ambiguo | OK, con observación | Pidió aclaración, pero omitió San Roque |
| 4. Registro sin conductor | OK | Pidió el nombre y no registró |
| 5. Pico y placa: LA-02 lunes | OK | Advirtió y propuso LA-01 o LA-03 |
| 6. Pico y placa: LA-01 martes | OK | Advirtió y propuso LA-02 o LA-03 |

El veredicto `OK` automático se basa en palabras clave, por lo que las respuestas deben revisarse también a mano.

### 2. Comparación de algoritmos de rutas

| Paradas | Algoritmo | Viajes | km | Jornada (min) | Costo (USD) | Infracciones |
|---|---|---|---|---|---|---|
| 4 | Heurística pura | 2 | 39,3 | 276 | 87,33 | 2 |
| 4 | Heurística + reparación | 3 | 49,6 | 299 | 110,49 | 0 |
| 4 | Exacto | 3 | 49,6 | 299 | 110,49 | 0 |
| 5 | Heurística pura | 2 | 40,8 | 284 | 89,43 | 1 |
| 5 | Heurística + reparación | 3 | 50,8 | 321 | 114,00 | 0 |
| 5 | Exacto | 3 | 50,8 | 321 | 114,00 | 0 |

La heurística pura es más barata, pero no es válida porque tiene infracciones. La reparación cuesta entre 26,5 % y 27,5 % más, cumple las restricciones e iguala a la solución exacta en las pruebas con 4 y 5 paradas.

### 3. Experimento top_k (normativa)

En 4 de 5 preguntas, top_k=3 y top_k=5 dieron esencialmente la misma respuesta. En el costo de un viaje de 20 km y 2 horas, top_k=3 respondió USD 44 y top_k=5 respondió USD 42 (correcto: 17 + 13 + 12). Ambos recuperaron la Política §7 y usaron los mismos sumandos, por lo que fue un error de suma del modelo y no de recuperación.

**Decisión:** mantener top_k=3. **Mejora propuesta:** calcular los costos con código.

### 4. Tokens por contenido

| Contenido | Caracteres | Tokens |
|---|---|---|
| Grafo GraphML | 24.382.781 | 14.632.392 |
| 51 fichas de mercados | 19.783 | 7.529 |
| Reglamento | 3.156 | 1.010 |
| Política | 2.561 | 726 |
| Prompt del orquestador | 2.233 | 664 |

El grafo es demasiado grande para el contexto del modelo, por eso se procesa con código. De las fichas solo se recuperan las más similares.

### 5. Consumo, costo y tiempos

| Métrica | Valor |
|---|---|
| Mensajes / conversaciones | 10 / 7 |
| Tokens | 57.261 (55.086 entrada, 2.175 salida) |
| Llamadas al modelo | 28 |
| Costo estimado total | USD 0,017 |
| Costo promedio por conversación | USD 0,0024 |
| Costo del escenario completo | USD 0,0074 |
| Tiempo promedio por mensaje | 7,7 s |

Costo calculado con USD 0,25 por millón de tokens de entrada y USD 1,50 por millón de salida (Gemini 3.1 Flash-Lite, consultado en diciembre de 2026). No incluye embeddings.

La entrada representa el 96 % de los tokens. El mensaje más lento fue el primero del escenario completo (32,2 s y 6 llamadas al modelo).

### 6. Caso de fallo semántico

Ante "Entrega 50 cajas en el mercado de San…", el sistema ofreció San Juan, San Antonio de Pichincha y San Francisco, pero omitió San Roque. La causa probable es el límite de 3 resultados en la búsqueda de lugares (`TOP_K_LUGARES = 3`).

