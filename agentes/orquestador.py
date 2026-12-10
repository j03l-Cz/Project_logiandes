"""Orquestador: create_agent (LangChain 1.x) con las tools de todos los agentes + memoria por thread_id."""
from __future__ import annotations
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from agentes.accion import registrar_despacho
from agentes.lugares import buscar_lugar_tool
from agentes.multimodal import leer_nota_pedido_tool
from agentes.normativa import consultar_normativa_tool
from modelos import get_llm, texto_de
from prompts import ORQUESTADOR_PROMPT
from tools.pico_placa import verificar_pico_placa
from tools.rutas import calcular_ruta_despacho

TOOLS = [consultar_normativa_tool, buscar_lugar_tool, calcular_ruta_despacho,
         leer_nota_pedido_tool, registrar_despacho, verificar_pico_placa]


def crear_orquestador():
    return create_agent(model=get_llm(), tools=TOOLS, system_prompt=ORQUESTADOR_PROMPT,
                        checkpointer=InMemorySaver())


def conversar(agente, texto: str, thread_id: str = "usuario-1", callbacks=None) -> str:
    """Un turno de conversación; la memoria se guarda por thread_id."""
    config = {"configurable": {"thread_id": thread_id}}
    if callbacks:
        config["callbacks"] = callbacks
    res = agente.invoke({"messages": [{"role": "user", "content": texto}]}, config=config)
    return texto_de(res["messages"][-1])
