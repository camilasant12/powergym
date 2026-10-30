# tests/test_confirmar_acciones.py
"""El interruptor CONFIRMAR_ACCIONES: con false, lo claro se registra directo y en silencio."""
import pytest

from app.models.models import AccionPendiente, EstadoAccionPendiente
from app.services import agente, agente_tools, confirmaciones
from app.services.aclaraciones import get_aclaraciones_pendientes_del_dia

TEL = "573001111111"


def _accion(tool="registrar_pago"):
    return {"tipo": "accion_pendiente_confirmacion", "uso": {}, "contenido": {
        "tool": tool, "argumentos": {"monto_total": 50000}, "mensaje_original": "Mario pagó 50", "reportado_por": "Guillén"}}


def _lote(dudas=()):
    acciones = [{"tool": "registrar_pago", "argumentos": {"n": 1}}, {"tool": "registrar_deuda", "argumentos": {"n": 2}}]
    return {"tipo": "lote_pendiente_confirmacion", "uso": {}, "contenido": {
        "acciones": acciones, "dudas": list(dudas), "mensaje_original": "reporte del turno", "reportado_por": "Guillén"}}


@pytest.fixture
def tool_falsa(monkeypatch):
    llamadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool",
                        lambda db, tool, args, mensaje_original: llamadas.append(tool) or {"ok": True})
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "Voy a registrar. ¿Confirmas? (sí/no)")
    return llamadas


def _manejar(db, resultado):
    return agente.manejar_resultado_agente(db, resultado, telefono=TEL, contenido="x", reportado_por="Guillén")


def _estado_unico(db):
    return db.query(AccionPendiente).one().estado


def test_por_defecto_se_pide_confirmacion(db, tool_falsa, monkeypatch):
    monkeypatch.delenv("CONFIRMAR_ACCIONES", raising=False)
    r = _manejar(db, _accion())
    assert r["status"] == "esperando_confirmacion" and "¿Confirmas?" in r["mensaje_bot"]
    assert tool_falsa == []
    assert _estado_unico(db) == EstadoAccionPendiente.ESPERANDO_CONFIRMACION


@pytest.mark.parametrize("valor", ["false", "FALSE", "0", "no", "off"])
def test_apagada_registra_directo_y_en_silencio(db, tool_falsa, monkeypatch, valor):
    monkeypatch.setenv("CONFIRMAR_ACCIONES", valor)
    r = _manejar(db, _accion())
    assert r["status"] == "accion_ejecutada"
    assert "mensaje_bot" not in r                                   # el bot no dice nada en el grupo
    assert tool_falsa == ["registrar_pago"]
    assert _estado_unico(db) == EstadoAccionPendiente.CONFIRMADA     # queda la traza de la acción


def test_apagada_si_falla_se_avisa_y_la_accion_no_queda_viva(db, monkeypatch):
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "false")
    def falla(db, tool, args, mensaje_original):
        raise ValueError("Una línea GYM debe indicar tipo_membresia_id")
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", falla)
    r = _manejar(db, _accion())
    assert r["status"] == "error_registro" and "No pude registrar" in r["mensaje_bot"]
    assert _estado_unico(db) == EstadoAccionPendiente.EXPIRADA       # un "ok" posterior no la revive


def test_con_confirmacion_activa_un_fallo_tras_el_si_tambien_se_avisa(db, monkeypatch):
    monkeypatch.delenv("CONFIRMAR_ACCIONES", raising=False)
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "¿Confirmas?")
    _manejar(db, _accion())
    def falla(db, tool, args, mensaje_original):
        raise ValueError("boom")
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", falla)
    r = confirmaciones.procesar_respuesta_confirmacion(db, TEL, "sí")
    assert r["tipo"] == "error" and "No pude registrar" in r["mensaje_bot"]
    assert _estado_unico(db) == EstadoAccionPendiente.EXPIRADA


def test_lote_apagado_registra_todo_y_deja_las_dudas_con_numero_sin_hablar(db, tool_falsa, monkeypatch):
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "false")
    r = _manejar(db, _lote(dudas=[{"pregunta": "¿Cuánto pagó Mario?", "texto_afectado": "Mario pagó"},
                                  {"pregunta": "¿Cuál Laura?", "texto_afectado": "Laura debe"}]))
    assert tool_falsa == ["registrar_pago", "registrar_deuda"]
    assert "mensaje_bot" not in r                                    # silencio
    assert len(get_aclaraciones_pendientes_del_dia(db)) == 2         # D<n> para cada duda


def test_lote_apagado_si_una_operacion_falla_se_avisa(db, monkeypatch):
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "false")
    def a_medias(db, tool, args, mensaje_original):
        if tool == "registrar_deuda":
            raise ValueError("cliente sin id")
        return {"ok": True}
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", a_medias)
    r = _manejar(db, _lote())
    assert "No pude registrar 1" in r["mensaje_bot"]


def test_lote_con_dudas_y_preguntar_dudas_las_pregunta_con_la_ventana(db, monkeypatch):
    monkeypatch.delenv("CONFIRMAR_ACCIONES", raising=False)
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    monkeypatch.setattr(agente_tools, "describir_accion", lambda tool, args, db=None: tool)
    r = _manejar(db, _lote(dudas=[{"pregunta": "¿Cuánto pagó Mario?", "texto_afectado": "Mario"}]))
    # con PREGUNTAR_DUDAS la duda sale YA, con su número, junto a la propuesta
    assert "¿Cuánto pagó Mario?" not in r["mensaje_bot"]
    assert "¿Cuánto pagó Mario?" in r["mensajes_extra"][0]
    assert len(get_aclaraciones_pendientes_del_dia(db)) == 1
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda db, tool, args, mensaje_original: {"ok": True})
    final = confirmaciones.procesar_respuesta_confirmacion(db, TEL, "sí")
    assert "Siguen abiertas: D" in final["mensaje_bot"]
    assert len(get_aclaraciones_pendientes_del_dia(db)) == 1      # no se creó otra al confirmar
    assert "reporte de la noche" not in final["mensaje_bot"]


def test_lote_con_confirmacion_activa_menciona_el_reporte_de_la_noche(db, monkeypatch):
    monkeypatch.delenv("CONFIRMAR_ACCIONES", raising=False)
    monkeypatch.setattr(agente, "formatear_confirmacion_lote",
                        lambda db, acciones, dudas, ids_dudas=None: "Entendí 2 operaciones. ¿Confirmas las 2? (sí/no)")
    r = _manejar(db, _lote(dudas=[{"pregunta": "¿Cuánto?", "texto_afectado": "Mario"}]))
    assert r["status"] == "esperando_confirmacion"
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda db, tool, args, mensaje_original: {"ok": True})
    final = confirmaciones.procesar_respuesta_confirmacion(db, TEL, "sí")
    assert "Quedan 1 duda para el reporte de la noche (D" in final["mensaje_bot"]
