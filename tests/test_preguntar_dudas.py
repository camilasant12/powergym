# tests/test_preguntar_dudas.py
"""PREGUNTAR_DUDAS: la duda se guarda con su número Y se pregunta al momento en el grupo."""
from app.services import agente
from app.services.aclaraciones import get_aclaraciones_pendientes_del_dia

TEL = "573001111111"


def _ambigua(db):
    return agente.manejar_resultado_agente(
        db, {"tipo": "ambigua", "contenido": "x", "dudas": [
            {"pregunta": "¿A cuál cliente te refieres: Cliente Prueba Uno o Cliente Humo?", "texto_afectado": "Cliente prueba pagó"}]},
        telefono=TEL, contenido="Cliente prueba pagó", reportado_por="Camila")


def test_con_preguntar_dudas_el_bot_pregunta_en_el_grupo(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    r = _ambigua(db)
    assert r["status"] == "ambigua_guardada"
    assert "¿A cuál cliente" in r["mensaje_bot"] and f"D{r['aclaraciones'][0]}" in r["mensaje_bot"]
    assert len(get_aclaraciones_pendientes_del_dia(db)) == 1       # y además queda guardada


def test_varias_dudas_se_preguntan_juntas_con_su_numero(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    r = agente.manejar_resultado_agente(
        db, {"tipo": "ambigua", "contenido": "x", "dudas": [
            {"pregunta": "¿Cuánto pagó Mario?", "texto_afectado": "Mario pagó"},
            {"pregunta": "¿Cuál Laura?", "texto_afectado": "Laura debe"}]},
        telefono=TEL, contenido="Mario pagó y Laura debe", reportado_por="Camila")
    a, b = r["aclaraciones"]
    assert f"D{a}: ¿Cuánto pagó Mario?" in r["mensaje_bot"] and f"D{b}: ¿Cuál Laura?" in r["mensaje_bot"]


def test_con_preguntar_dudas_apagado_sigue_en_silencio(db):
    r = _ambigua(db)                                               # conftest lo deja en false
    assert r["status"] == "ambigua_guardada" and "mensaje_bot" not in r
