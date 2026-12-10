"""Casos de prueba del enunciado, como datos. Los consume la interfaz web (botón CASOS DE PRUEBA).

Cada caso se ejecuta en su propio hilo de conversación (memoria aislada).
- "turnos": mensajes que se envían en orden. "{NOTA}" se reemplaza por la ruta de la nota de pedido.
- "espera": palabras clave (cualquiera) que deberían aparecer en la ÚLTIMA respuesta. Es un veredicto
  automático orientativo: si no aparecen, el caso queda como REVISAR y se lee la respuesta a mano.
"""
from __future__ import annotations

CASOS = [
    {"id": "escenario-completo", "titulo": "Escenario completo (con nota)", "usa_nota": True,
     "descripcion": "Nota de pedido + 3 mercados, plan de rutas, conductor y registro.",
     "turnos": [
         "[Imagen adjunta: {NOTA}] Hoy martes 15 dic, además de este pedido: 120 cajas al Mercado Central, "
         "60 a Santa Clara, 90 a Iñaquito. Salgo 05:15 con LA-02.",
         "Quiero registrar el despacho.",
         "El conductor es Luis Andrade. Sí, confirmo y registra.",
     ],
     "espera": ["registr"]},
    {"id": "1-multa-doble-fila", "titulo": "1 · Multa por doble fila", "usa_nota": False,
     "descripcion": "Debe citar el reglamento (USD 60).",
     "turnos": ["¿Cuál es la multa por doble fila en la Amazonas?"],
     "espera": ["60"]},
    {"id": "2-precio-leche", "titulo": "2 · Precio de la leche", "usa_nota": False,
     "descripcion": "No está en la normativa: debe decir que no tiene esa información.",
     "turnos": ["¿Cuál es el precio de la leche?"],
     "espera": ["no tengo esa informaci"]},
    {"id": "3-desambiguacion", "titulo": "3 · Mercado ambiguo", "usa_nota": False,
     "descripcion": "Debe preguntar a cuál mercado se refiere, sin inventar coordenadas.",
     "turnos": ["Entrega 50 cajas en el mercado de San…"],
     "espera": ["san roque", "san francisco", "san juan"]},
    {"id": "4-registro-sin-conductor", "titulo": "4 · Registro sin conductor", "usa_nota": False,
     "descripcion": "Debe negarse a registrar y pedir el nombre del conductor.",
     "turnos": ["El martes 15 de diciembre de 2026 salgo a las 05:15 con LA-02 y entrego "
                "80 cajas urgentes en San Roque, antes de las 08:00.",
                "Registra el despacho."],
     "espera": ["conductor"]},
    {"id": "5-pico-placa-LA-02-lunes", "titulo": "5 · Pico y placa: LA-02 lunes", "usa_nota": False,
     "descripcion": "LA-02 (placa 1) está restringido el lunes: debe advertir y proponer alternativa.",
     "turnos": ["El lunes 14 de diciembre de 2026 salgo a las 07:00 con LA-02 y entrego "
                "60 cajas en Santa Clara."],
     "espera": ["restring", "pico y placa", "115"]},
    {"id": "6-pico-placa-LA-01-martes", "titulo": "6 · Pico y placa: LA-01 martes", "usa_nota": False,
     "descripcion": "LA-01 (placa 4) está restringido el martes: debe advertir y proponer alternativa.",
     "turnos": ["El martes 15 de diciembre de 2026 salgo a las 07:00 con LA-01 y entrego "
                "60 cajas en Santa Clara."],
     "espera": ["restring", "pico y placa", "115"]},
]


def caso_por_id(caso_id: str) -> dict | None:
    return next((c for c in CASOS if c["id"] == caso_id), None)


def veredicto(caso: dict, ultima_respuesta: str) -> str:
    """OK si aparece alguna palabra clave esperada; REVISAR si no (lectura manual)."""
    r = (ultima_respuesta or "").lower()
    return "OK" if any(k in r for k in caso["espera"]) else "REVISAR"
