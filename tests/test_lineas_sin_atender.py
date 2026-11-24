"""Red de seguridad: una línea de un reporte con nombre y cifras no puede perderse en silencio."""
from types import SimpleNamespace

from app.services.agente import _lineas_sin_atender

REPORTE = """Reporte del 25 de nov
Diana pago los 45 restantes de la mensualidad
Cesar 5 rutina efectivo
5 aguas"""


def _escritura(nombre):
    return SimpleNamespace(input={"cliente_nombre": nombre})


def test_una_linea_con_nombre_y_cifra_que_nadie_atendio_se_pregunta():
    olvidadas = _lineas_sin_atender(REPORTE, buscados=[("Diana", [1, 2])], escrituras=[],
                                    dudas=[{"pregunta": "¿Cuál Diana?", "texto_afectado": "Diana pago los 45"}])
    assert [d["texto_afectado"] for d in olvidadas] == ["Cesar 5 rutina efectivo"]
    assert "Cesar 5 rutina efectivo" in olvidadas[0]["pregunta"] and olvidadas[0]["es_consulta"] is False


def test_las_aguas_el_encabezado_y_lo_ya_atendido_se_dejan_en_paz():
    # «5 aguas» no empieza con nombre; «Reporte del 25 de nov» tampoco; Cesar ya fue buscado
    assert _lineas_sin_atender(REPORTE, buscados=[("Diana", [1]), ("Cesar", [9])], escrituras=[],
                               dudas=[]) == []


def test_una_escritura_con_ese_nombre_tambien_cuenta_como_atendida():
    assert _lineas_sin_atender(REPORTE, buscados=[("Diana", [1])], escrituras=[_escritura("Cesar")],
                               dudas=[]) == []


def test_un_mensaje_de_una_sola_linea_no_se_toca():
    assert _lineas_sin_atender("Cesar 5 rutina efectivo", buscados=[], escrituras=[], dudas=[]) == []


def test_lineas_de_totales_y_conceptos_no_son_nombres():
    texto = "Reporte de la noche\nTotal 250000\nEfectivo 100 mil\nMensualidad 50 mil"
    assert _lineas_sin_atender(texto, buscados=[], escrituras=[], dudas=[]) == []


def test_dos_lineas_olvidadas_dan_dos_dudas():
    texto = "Reporte\nLuis Perez 50 efectivo\nMaria Gomez 5 rutina"
    olvidadas = _lineas_sin_atender(texto, buscados=[], escrituras=[], dudas=[])
    assert [d["texto_afectado"] for d in olvidadas] == ["Luis Perez 50 efectivo", "Maria Gomez 5 rutina"]
