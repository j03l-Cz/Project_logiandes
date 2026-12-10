"""Configuración central de LogiAndes: rutas, modelos, parámetros y reglas de negocio."""
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

RAIZ = Path(__file__).resolve().parent

# --- Archivos de entrada ---
REGLAMENTO_PATH = RAIZ / "base_conocimiento" / "01_Reglamento_Circulacion_Carga.txt"
POLITICA_PATH = RAIZ / "base_conocimiento" / "02_Politica_Despacho_y_Flota.txt"
FICHAS_PATH = RAIZ / "datos_mapa" / "fichas_mercados_quito.txt"
GRAFO_PATH = RAIZ / "datos_mapa" / "grafo_logiandes_drive.graphml"
NOTA_PATH = RAIZ / "imagenes" / "nota_pedido_san_roque.png"

# --- Archivos de salida ---
CHROMA_DIR = RAIZ / ".chroma"
REGISTRO_PATH = RAIZ / "registro_despachos.txt"
MAPA_PATH = RAIZ / "mapa_despacho.html"

# --- Modelos ---
MODELO_LLM = "gemini-3.1-flash-lite"
MODELO_EMBEDDINGS = "gemini-embedding-2-preview"
TEMPERATURE = 0  # salidas deterministas: extracción JSON, reglas y uso de tools

# --- RAG ---
TOP_K_NORMATIVA = 3
TOP_K_LUGARES = 3
UMBRAL_DESAMBIGUACION = 0.03  # si top1 - top2 < umbral -> preguntar al usuario
UMBRAL_FUZZY_NOMBRE = 0.88    # coincidencia difusa de nombre (mitiga typos)

# --- Flota (política §3) ---
FLOTA = {
    "LA-01": {"placa": "PBA-1234", "capacidad": 200, "tipo": "mediano"},
    "LA-02": {"placa": "PBC-5671", "capacidad": 200, "tipo": "mediano"},
    "LA-03": {"placa": "PBD-9088", "capacidad": 120, "tipo": "liviano"},
}
CAPACIDAD_MAXIMA = 200

# --- Reglas de negocio (política §5-8 y reglamento §6) ---
MAX_VIAJE_MIN = 4 * 60       # cadena de frío
MAX_JORNADA_MIN = 8 * 60
DESCARGA_BASE_MIN = 15
DESCARGA_MIN_POR_10_CAJAS = 1
COSTO_KM = 0.85
COSTO_HORA_CONDUCTOR = 6.50
COSTO_FIJO_VIAJE = 12.00
VEL_ZONA_A = 12
VEL_ZONA_B = 20
VEL_ZONA_B_PICO = 12
VEL_ZONA_C = 35
VEL_AUTOPISTA = 50
