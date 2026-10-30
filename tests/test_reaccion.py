"""Sin texto que escribir, el webhook pide reaccionar al mensaje (✅ registrado, ❓ duda guardada)."""
from app.routers.webhook import _con_respuesta


def test_registrado_en_silencio_reacciona_con_check():
    assert _con_respuesta({"status": "accion_ejecutada", "resultado": {}})["reaccion"] == "✅"


def test_duda_guardada_en_silencio_reacciona_con_interrogacion():
    assert _con_respuesta({"status": "ambigua_guardada", "aclaraciones": [3]})["reaccion"] == "❓"


def test_si_hay_texto_no_se_reacciona():
    r = _con_respuesta({"status": "ambigua_guardada", "mensaje_bot": "❓ D3: ¿cuál?"})
    assert r["respuesta"] and r["reaccion"] is None


def test_ignorado_no_reacciona():
    assert _con_respuesta({"status": "ignorado"})["reaccion"] is None
