# tests/test_agente_ignorar.py
"""La salida `ignorar` del agente, sin llamar a la API real (se simula la respuesta del modelo)."""
from types import SimpleNamespace

from app.models.models import Aclaracion
from app.services import agente


def _respuesta(*tool_calls):
    """Imita lo mínimo de la respuesta de Anthropic que usa procesar_mensaje_con_agente."""
    bloques = [SimpleNamespace(type="tool_use", id=f"t{i}", name=n, input=a)
               for i, (n, a) in enumerate(tool_calls)]
    uso = SimpleNamespace(input_tokens=1, output_tokens=1,
                          cache_creation_input_tokens=0, cache_read_input_tokens=0)
    return SimpleNamespace(content=bloques, stop_reason="tool_use", usage=uso)


def _modelo_falso(monkeypatch, *tool_calls):
    monkeypatch.setattr(agente, "obtener_catalogo_para_prompt", lambda db: {
        "productos_servicios": "", "tipos_membresia": "", "montos_unicos": ""})
    cliente_falso = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: _respuesta(*tool_calls)))
    monkeypatch.setattr(agente, "client", cliente_falso)


def test_ignorar_devuelve_tipo_ignorado(db, monkeypatch):
    _modelo_falso(monkeypatch, ("ignorar", {"motivo": "saludo"}))
    resultado = agente.procesar_mensaje_con_agente(db, "Buenos días", reportado_por="Guillén")
    assert resultado["tipo"] == "ignorado"
    assert resultado["contenido"] == "saludo"


def test_una_duda_gana_sobre_ignorar_en_el_mismo_turno(db, monkeypatch):
    _modelo_falso(monkeypatch,
                  ("ignorar", {"motivo": "parece charla"}),
                  ("pedir_aclaracion", {"pregunta": "¿Cuánto pagó Mario?"}))
    resultado = agente.procesar_mensaje_con_agente(db, "ya pagó Mario jaja", reportado_por="Guillén")
    assert resultado["tipo"] == "ambigua"


def test_ignorado_no_genera_respuesta_ni_guarda_nada(db):
    resultado = agente.manejar_resultado_agente(
        db, {"tipo": "ignorado", "contenido": "saludo"},
        telefono="573001234567", contenido="Buenos días", reportado_por="Guillén",
    )
    assert resultado["status"] == "ignorado"
    assert "mensaje_bot" not in resultado
    assert db.query(Aclaracion).count() == 0
