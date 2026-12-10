"""Agente Multimodal: lee la nota de pedido (imagen) y devuelve JSON validado (política §11)."""
from __future__ import annotations
import base64
import io
import json
import re
from PIL import Image
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from modelos import get_llm, texto_de
from prompts import MULTIMODAL_SYSTEM

ESPERADO_SAN_ROQUE = {"mercado": "San Roque", "cajas": 80, "urgente": True, "hora_limite": "08:00"}


def _imagen_a_data_uri(ruta: str) -> str:
    img = Image.open(ruta).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _parse_json(texto: str) -> dict:
    texto = re.sub(r"^```(?:json)?|```$", "", texto.strip(), flags=re.M).strip()
    return json.loads(texto)


def validar_nota(nota: dict) -> dict:
    """Sistema de control: sin mercado o sin cajas la nota no se acepta."""
    falta = []
    if not str(nota.get("mercado") or "").strip():
        falta.append("mercado")
    cajas = nota.get("cajas")
    if not isinstance(cajas, int) or isinstance(cajas, bool) or cajas <= 0:
        falta.append("cajas")
    if falta:
        return {"aceptada": False, "falta": falta,
                "motivo": "Una nota sin número de cajas o sin nombre del mercado no se acepta (política §11).",
                "nota": nota}
    return {"aceptada": True, "nota": nota}


def leer_nota_pedido(ruta_imagen: str) -> dict:
    mensaje = HumanMessage(content=[
        {"type": "text", "text": "Extrae los campos de esta nota de pedido y responde solo con el JSON."},
        {"type": "image_url", "image_url": {"url": _imagen_a_data_uri(ruta_imagen)}},
    ])
    respuesta = get_llm(temperature=0).invoke([SystemMessage(content=MULTIMODAL_SYSTEM), mensaje])
    try:
        nota = _parse_json(texto_de(respuesta))
    except json.JSONDecodeError:
        return {"aceptada": False, "falta": ["json_ilegible"], "motivo": "No se pudo interpretar la nota."}
    return validar_nota(nota)


def comparar_con_esperado(nota: dict, esperado: dict = ESPERADO_SAN_ROQUE) -> dict:
    return {k: {"esperado": v, "obtenido": nota.get(k), "ok": nota.get(k) == v} for k, v in esperado.items()}


@tool
def leer_nota_pedido_tool(ruta_imagen: str) -> str:
    """Lee una nota de pedido (imagen PNG/JPG) y devuelve JSON con mercado, cajas, producto, urgente y
    hora_limite. Si falta el mercado o las cajas devuelve aceptada=false y la lista 'falta'."""
    return json.dumps(leer_nota_pedido(ruta_imagen), ensure_ascii=False)
