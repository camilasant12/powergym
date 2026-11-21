# tests/test_dudas.py
"""Dudas diferidas: cada una con su número (D12) y su estado, sin preguntar en el grupo."""
import pytest

from app.models.models import Aclaracion, EstadoAclaracion
from app.services import agente, confirmaciones
from app.services.aclaraciones import (
    detectar_respuesta_duda, formatear_resumen_diario, get_aclaraciones_pendientes_del_dia, guardar_dudas,
)

TEL = "573001111111"


@pytest.mark.parametrize("texto,esperado", [
    ("D12 50 mil mensualidad", (12, "50 mil mensualidad")),
    ("d12: sí", (12, "sí")),
    ("  D3 - Camilo Prueba", (3, "Camilo Prueba")),
    ("D12", (12, "")),
    ("D12\nSegunda línea", (12, "Segunda línea")),
    ("Dame 50 mil", None), ("D 12 hola", None), ("dos pagos", None), ("hoy pagó D12", None), ("", None),
])
def test_detectar_respuesta_duda(texto, esperado):
    assert detectar_respuesta_duda(texto) == esperado


def test_cada_duda_tiene_su_propio_numero_y_fragmento(db):
    creadas = guardar_dudas(db, TEL, reportado_por="Guillén", mensaje_por_defecto="mensaje completo", dudas=[
        {"pregunta": "¿Cuánto pagó Mario?", "texto_afectado": "Mario pagó"},
        {"pregunta": "¿Cuál Laura?", "texto_afectado": None},
    ])
    assert len({a.id for a in creadas}) == 2
    assert [a.mensaje_original for a in creadas] == ["Mario pagó", "mensaje completo"]
    assert all(a.estado == EstadoAclaracion.PENDIENTE for a in creadas)


def test_una_ambigua_se_guarda_en_silencio_con_su_numero(db):
    r = agente.manejar_resultado_agente(
        db, {"tipo": "ambigua", "contenido": "Necesito aclarar: ...", "dudas": [
            {"pregunta": "¿Cuánto pagó Mario?", "texto_afectado": "Mario pagó"},
            {"pregunta": "¿Cuál Laura?", "texto_afectado": "Laura debe"}]},
        telefono=TEL, contenido="Mario pagó y Laura debe", reportado_por="Guillén")
    assert r["status"] == "ambigua_guardada"
    assert "mensaje_bot" not in r                                   # no se pregunta en el grupo
    assert len(r["aclaraciones"]) == 2
    assert len(get_aclaraciones_pendientes_del_dia(db)) == 2


def test_una_ambigua_sin_lista_de_dudas_guarda_una(db):
    r = agente.manejar_resultado_agente(
        db, {"tipo": "ambigua", "contenido": "¿Cuánto pagó?"}, telefono=TEL, contenido="Mario pagó",
        reportado_por="Guillén")
    assert len(r["aclaraciones"]) == 1
    assert db.get(Aclaracion, r["aclaraciones"][0]).mensaje_original == "Mario pagó"


def test_si_el_agente_no_pudo_procesar_se_avisa_al_momento(db):
    r = agente.manejar_resultado_agente(
        db, {"tipo": "ambigua", "inmediata": True, "contenido": "No logré completar la interpretación de este mensaje."},
        telefono=TEL, contenido="x", reportado_por="Guillén")
    assert r["status"] == "no_procesado" and "No logré" in r["mensaje_bot"]
    assert get_aclaraciones_pendientes_del_dia(db) == []             # no es una duda sobre los datos


def test_el_resumen_muestra_el_numero_de_cada_duda(db):
    a, = guardar_dudas(db, TEL, reportado_por="Guillén", dudas=[{"pregunta": "¿Cuánto?", "texto_afectado": "Mario pagó"}])
    texto = formatear_resumen_diario(get_aclaraciones_pendientes_del_dia(db))
    assert f"D{a.id}" in texto and "Mario pagó" in texto and "¿Cuánto?" in texto


def _duda(db):
    return guardar_dudas(db, TEL, reportado_por="Guillén",
                         dudas=[{"pregunta": "¿Cuánto pagó Mario?", "texto_afectado": "Mario pagó"}])[0]


def test_responder_una_duda_inexistente_o_ya_resuelta(db):
    assert "No encuentro la duda D999" in agente.resolver_duda(db, 999, "50", TEL, "Guillén")["mensaje_bot"]
    a = _duda(db)
    a.estado = EstadoAclaracion.RESUELTA
    db.commit()
    assert "ya estaba resuelta" in agente.resolver_duda(db, a.id, "50", TEL, "Guillén")["mensaje_bot"]


def test_responder_sin_texto_explica_como(db):
    a = _duda(db)
    assert f"D{a.id} 50 mil" in agente.resolver_duda(db, a.id, "", TEL, "Guillén")["mensaje_bot"]


def test_si_sigue_sin_quedar_claro_la_duda_sigue_pendiente_con_la_pregunta_nueva(db, monkeypatch):
    a = _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion",
                        lambda db, aclaracion, texto, reportado_por: {"tipo": "ambigua", "contenido": "¿Y el concepto?", "uso": {}})
    r = agente.resolver_duda(db, a.id, "50 mil", TEL, "Guillén")
    db.refresh(a)
    assert a.estado == EstadoAclaracion.PENDIENTE and a.pregunta_generada == "¿Y el concepto?"
    assert r["mensaje_bot"].startswith(f"D{a.id} sigue pendiente: ¿Y el concepto?")
    assert f"D{a.id} descartar" in r["mensaje_bot"]


def test_una_respuesta_que_no_tiene_que_ver_deja_la_duda_pendiente(db, monkeypatch):
    a = _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion",
                        lambda db, aclaracion, texto, reportado_por: {"tipo": "ignorado", "contenido": "charla", "uso": {}})
    agente.resolver_duda(db, a.id, "jaja ya voy", TEL, "Guillén")
    db.refresh(a)
    assert a.estado == EstadoAclaracion.PENDIENTE


def _accion_resuelta():
    return {"tipo": "accion_pendiente_confirmacion", "uso": {}, "contenido": {
        "tool": "registrar_pago", "argumentos": {"monto_total": 50000}, "mensaje_original": "Mario pagó 50 mensualidad",
        "reportado_por": "Guillén"}}


def test_al_resolverse_la_duda_queda_resuelta_y_se_pide_confirmacion(db, monkeypatch):
    a = _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda db, aclaracion, texto, reportado_por: _accion_resuelta())
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "Voy a registrar... ¿Confirmas? (sí/no)")
    r = agente.resolver_duda(db, a.id, "50 mil mensualidad", TEL, "Guillén")
    db.refresh(a)
    # con sí/no de por medio, la duda se cierra al CONFIRMAR, no antes
    assert a.estado == EstadoAclaracion.PENDIENTE
    assert r["status"] == "esperando_confirmacion"
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda db, tool, args, mensaje_original: {"ok": True})
    confirmaciones.procesar_respuesta_confirmacion(db, TEL, "sí")
    db.refresh(a)
    assert a.estado == EstadoAclaracion.RESUELTA and a.respuesta == "50 mil mensualidad"


def test_si_se_rechaza_la_propuesta_la_duda_sigue_pendiente(db, monkeypatch):
    a = _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda db, aclaracion, texto, reportado_por: _accion_resuelta())
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "¿Confirmas? (sí/no)")
    agente.resolver_duda(db, a.id, "50 mil mensualidad", TEL, "Guillén")
    r = confirmaciones.procesar_respuesta_confirmacion(db, TEL, "no")
    db.refresh(a)
    assert r["tipo"] == "rechazada" and r["duda_id"] == a.id
    assert a.estado == EstadoAclaracion.PENDIENTE


def test_la_marca_de_la_duda_no_llega_a_la_herramienta(db, monkeypatch):
    a = _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda db, aclaracion, texto, reportado_por: _accion_resuelta())
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "¿Confirmas? (sí/no)")
    recibidos = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda db, tool, args, mensaje_original: recibidos.append(args) or {})
    agente.resolver_duda(db, a.id, "50 mil mensualidad", TEL, "Guillén")
    confirmaciones.procesar_respuesta_confirmacion(db, TEL, "sí")
    assert "_duda" not in recibidos[0]


def test_con_confirmacion_apagada_la_duda_se_resuelve_y_registra_directo(db, monkeypatch):
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "false")
    llamadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda db, tool, args, mensaje_original: llamadas.append(tool) or {"ok": True})
    a = _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda db, aclaracion, texto, reportado_por: _accion_resuelta())
    r = agente.resolver_duda(db, a.id, "50 mil mensualidad", TEL, "Guillén")
    db.refresh(a)
    assert llamadas == ["registrar_pago"]
    assert a.estado == EstadoAclaracion.RESUELTA
    assert r["mensaje_bot"] == f"✅ D{a.id} resuelta."


def test_desde_el_dashboard_la_duda_se_registra_directo_aunque_la_confirmacion_este_prendida(db, monkeypatch):
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "true")
    llamadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda db, tool, args, mensaje_original: llamadas.append(tool) or {"ok": True})
    a = _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda db, aclaracion, texto, reportado_por: _accion_resuelta())
    r = agente.resolver_duda(db, a.id, "50 mil mensualidad", TEL, "Guillén", forzar_directo=True)
    db.refresh(a)
    assert llamadas == ["registrar_pago"] and a.estado == EstadoAclaracion.RESUELTA
    assert r["status"] == "accion_ejecutada"
