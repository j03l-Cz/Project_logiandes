from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
import trazabilidad as T


def _respuesta(entrada, salida):
    msg = AIMessage(content="x", usage_metadata={"input_tokens": entrada, "output_tokens": salida,
                                                  "total_tokens": entrada + salida})
    return LLMResult(generations=[[ChatGeneration(message=msg)]])


def test_resumen_cuenta_herramientas_y_tokens():
    r = T.ResumenTurno()
    r.on_tool_start({"name": "calcular_ruta_despacho"}, "{}")
    r.on_tool_start({"name": "calcular_ruta_despacho"}, "{}")
    r.on_tool_start({"name": "verificar_pico_placa"}, "{}")
    r.on_llm_end(_respuesta(1000, 200))
    r.on_llm_end(_respuesta(500, 40))
    assert r.llamadas == 2 and r.tokens == 1740
    texto = r.texto()
    assert "calcular_ruta_despacho, verificar_pico_placa" in texto
    assert "1.740 tokens (1.500 entrada, 240 salida)" in texto and "2 llamadas al modelo" in texto


def test_resumen_sin_tokens_ni_herramientas():
    r = T.ResumenTurno()
    r.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(content="x"))]], llm_output=None))
    texto = r.texto()
    assert "Herramientas: ninguna" in texto and "tokens no informados" in texto


def test_puerto_inactivo_y_url():
    assert T.puerto_activo(1) is False
    assert T.PHOENIX_URL.startswith("http://localhost:")


def test_resumen_incluye_tokens_por_segundo():
    r = T.ResumenTurno()
    r.on_llm_end(_respuesta(100, 50))
    assert "tokens/s" in r.texto()
