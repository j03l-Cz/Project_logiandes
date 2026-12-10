"""Tests sin LLM ni internet (salvo los marcados con grafo)."""
import json
from datetime import date
import pytest
from agentes.accion import registrar, registrar_desde_plan, validar_despacho
from agentes.multimodal import validar_nota
from agentes.normativa import trocear_por_seccion
from agentes.lugares import detectar_ambiguedad, ficha_a_texto
from config import REGLAMENTO_PATH, POLITICA_PATH, FICHAS_PATH
from tools.pico_placa import verificar, esta_restringido
from tools.rutas import validar_paradas, minutos_descarga
from utils import parse_fichas, zona_de, buscar_planta


def test_chunking_por_seccion():
    reg = trocear_por_seccion(REGLAMENTO_PATH.read_text(encoding="utf-8"), "Reglamento")
    pol = trocear_por_seccion(POLITICA_PATH.read_text(encoding="utf-8"), "Política")
    assert [d.metadata["seccion"] for d in reg] == list(range(1, 10))
    assert [d.metadata["seccion"] for d in pol] == list(range(1, 12))
    assert "USD 60" in next(d for d in reg if d.metadata["seccion"] == 8).page_content


def test_fichas_y_planta():
    fichas = parse_fichas(FICHAS_PATH)
    assert len(fichas) == 51
    assert all(isinstance(f["lat"], float) for f in fichas)
    assert "lat" not in ficha_a_texto(fichas[0]).lower()
    assert buscar_planta(fichas)["lat"] < 0


def test_zonas():
    assert zona_de("San Roque") == "A" and zona_de("Mercado Central") == "A"
    assert zona_de("Iñaquito") == "B" and zona_de("Chiriyacu") == "C"


def test_desambiguacion():
    c = [{"nombre": "San Roque", "similitud": 0.80}, {"nombre": "San Francisco", "similitud": 0.79},
         {"nombre": "San Juan", "similitud": 0.60}]
    assert [x["nombre"] for x in detectar_ambiguedad(c)] == ["San Roque", "San Francisco"]
    assert detectar_ambiguedad(c[:1]) == []
    assert detectar_ambiguedad([c[0], c[2]]) == []


def test_descarga():
    assert minutos_descarga(80) == 23


def test_validar_paradas():
    ok = {"mercado": "San Roque", "lat": -0.22, "lon": -78.51, "cajas": 80, "urgente": True}
    assert validar_paradas([ok], 200) == []
    assert any("cajas" in e for e in validar_paradas([{**ok, "cajas": 0}], 200))
    assert any("capacidad máxima" in e for e in validar_paradas([{**ok, "cajas": 250}], 200))
    assert any("lat" in e for e in validar_paradas([{**ok, "lat": None}], 200))
    assert any("no caben" in e for e in validar_paradas([{**ok, "cajas": 150}], 120))


def test_nota_control():
    assert validar_nota({"mercado": "San Roque", "cajas": 80})["aceptada"]
    assert validar_nota({"mercado": "San Roque", "cajas": None})["falta"] == ["cajas"]
    assert set(validar_nota({"mercado": "", "cajas": 0})["falta"]) == {"mercado", "cajas"}


def test_registro_sin_conductor(tmp_path):
    ruta = tmp_path / "reg.txt"
    r = registrar("2026-12-15", "LA-02", None, [{"mercado": "San Roque", "cajas": 80}], 40, 180, 90, ruta=ruta)
    assert r == {"falta": ["conductor"]} and not ruta.exists()
    r = registrar("2026-12-15", "LA-02", "Luis Andrade", [{"mercado": "San Roque", "cajas": 80}], 40, 180, 90,
                  ruta=ruta)
    assert r["ok"] and len(ruta.read_text().splitlines()) == 1
    assert validar_despacho(None, None, None, None, None, None, None) == [
        "fecha", "camion", "conductor", "mercados", "km_totales", "duracion_min", "costo_usd"]


def test_pico_y_placa():
    lunes = verificar("LA-02", "2026-12-14", "07:00")          # PBC-5671 termina en 1
    assert lunes["restringido"] and lunes["multa_usd"] == 115
    assert {a["camion"] for a in lunes["alternativas"]} == {"LA-01", "LA-03"}
    martes = verificar("LA-01", "2026-12-15", "07:00")         # PBA-1234 termina en 4
    assert martes["restringido"] and martes["ventanas_afectadas"] == ["06:00-09:30"]
    assert not verificar("LA-02", "2026-12-15", "07:00")["restringido"]
    assert esta_restringido("PBA-1234", date(2026, 12, 19), 420, 600) == []  # sábado


PLAN_PRUEBA = {
    "viajes": [{"viaje": 1, "paradas": [{"mercado": "San Roque", "cajas": 80}]},
               {"viaje": 2, "paradas": [{"mercado": "Central", "cajas": 120}]}],
    "total": {"cajas": 200, "viajes": 2, "km": 24.4, "minutos_jornada": 158, "costo_usd": 61.84},
    "capacidad": 200,
}


def test_registro_desde_plan(tmp_path):
    ruta = tmp_path / "reg.txt"
    r = registrar_desde_plan("2026-12-15", "LA-02", "Luis Andrade", PLAN_PRUEBA, ruta=ruta)
    assert r["ok"]
    reg = json.loads(ruta.read_text(encoding="utf-8"))
    assert [m["mercado"] for m in reg["mercados"]] == ["San Roque", "Central"]
    assert reg["km_totales"] == 24.4 and reg["costo_usd"] == 61.84 and reg["duracion_min"] == 158


def test_registro_sin_plan_o_sin_conductor(tmp_path):
    ruta = tmp_path / "reg.txt"
    r = registrar_desde_plan("2026-12-15", "LA-02", "Luis Andrade", {}, ruta=ruta)
    assert any("plan_de_ruta" in f for f in r["falta"]) and not ruta.exists()
    r = registrar_desde_plan("2026-12-15", "LA-02", None, PLAN_PRUEBA, ruta=ruta)
    assert r == {"falta": ["conductor"]} and not ruta.exists()


def test_registro_camion_inconsistente(tmp_path):
    ruta = tmp_path / "reg.txt"
    r = registrar_desde_plan("2026-12-15", "LA-03", "Luis Andrade", PLAN_PRUEBA, ruta=ruta)
    assert "inconsistencias" in r and not ruta.exists()
    assert validar_despacho("15 de diciembre", "LA-09", "Ana", [{"mercado": "X", "cajas": 1}], 1, 1, 1) == [
        "fecha (usa el formato AAAA-MM-DD)", "camion (no está en la flota: LA-01, LA-02, LA-03)"]


def _plan(**extra):
    p = {**PLAN_PRUEBA, "fecha": "2026-12-15", "fecha_explicita": True, "advertencias": []}
    p["viajes"] = [{"viaje": 1, "paradas": [{"mercado": "San Roque", "cajas": 80, "zona": "A",
                                             "llegada": "05:44", "fin_descarga": "06:07"}]}]
    p.update(extra)
    return p


def test_registro_bloquea_plan_invalido(tmp_path):
    ruta = tmp_path / "reg.txt"
    assert "inconsistencias" in registrar_desde_plan("2026-12-15", "LA-02", "Luis Andrade",
                                                     _plan(advertencias=["Santa Clara fuera de horario"]), ruta=ruta)
    assert "inconsistencias" in registrar_desde_plan("2026-12-20", "LA-02", "Luis Andrade", _plan(), ruta=ruta)
    assert "inconsistencias" in registrar_desde_plan("2026-12-15", "LA-02", "Luis Andrade",
                                                     _plan(registrado=True), ruta=ruta)
    assert not ruta.exists()


def test_registro_bloquea_pico_y_placa(tmp_path):
    ruta = tmp_path / "reg.txt"
    r = registrar_desde_plan("2026-12-15", "LA-01", "Luis Andrade", _plan(), ruta=ruta)  # martes, placa 4
    assert "Pico y placa" in r["inconsistencias"][0] and not ruta.exists()
    assert registrar_desde_plan("2026-12-15", "LA-02", "Luis Andrade", _plan(), ruta=ruta)["ok"]


def test_registro_global_no_se_repite(tmp_path, monkeypatch):
    from agentes import accion
    monkeypatch.setattr(accion, "ULTIMO_PLAN", _plan())
    ruta = tmp_path / "reg.txt"
    assert registrar_desde_plan("2026-12-15", "LA-02", "Luis Andrade", ruta=ruta)["ok"]
    assert "inconsistencias" in registrar_desde_plan("2026-12-15", "LA-02", "Luis Andrade", ruta=ruta)
    assert len(ruta.read_text(encoding="utf-8").splitlines()) == 1


def test_conductor_valido():
    ok = [{"mercado": "X", "cajas": 1}]
    assert validar_despacho("2026-12-15", "LA-02", "123", ok, 1, 1, 1) == ["conductor (escribe el nombre completo)"]
    assert validar_despacho("2026-12-15", "LA-02", "Luis Andrade", ok, 1, 1, 1) == []
