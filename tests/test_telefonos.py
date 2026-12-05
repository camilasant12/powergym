"""Un teléfono que viaja con el cliente nuevo no es un monto ni una línea de pago."""
import pytest
from types import SimpleNamespace

from app.services.agente import _lineas_sin_atender
from app.services.agente_tools import montos_en_texto, restaurar_monto, sin_telefonos


@pytest.mark.parametrize("telefono", [
    "3189183515", "318 918 3515", "318-918-3515", "+57 318 918 3515", "573189183515", "(318) 918 3515",
])
def test_un_celular_no_es_un_monto(telefono):
    assert montos_en_texto(f"Kevin Cardona pagó semana por qr, este es el número de contacto {telefono}") == []


def test_un_telefono_fijo_detras_de_la_etiqueta_tampoco():
    assert montos_en_texto("Ana pagó mensualidad. Teléfono 604 123 4567") == []
    assert montos_en_texto("Ana pagó mensualidad. Tel: 6041234567") == []


def test_los_montos_de_verdad_se_conservan():
    assert montos_en_texto("Kevin pagó 18.000 por qr, cel 3189183515") == [18000]
    assert montos_en_texto("Ana pagó 50 mil, whatsapp 3214592060") == [50000]
    assert montos_en_texto("Cliente nuevo Danna $50,000 mes en efectivo\nTeléfono 3214592060") == [50000]
    assert montos_en_texto("Luis 300.000 y Pedro 3500") == [300000, 3500]


def test_sin_telefonos_deja_el_resto_del_texto():
    assert sin_telefonos("Kevin pagó semana 3189183515 por qr").split() == ["Kevin", "pagó", "semana", "por", "qr"]


def test_el_telefono_no_se_pone_como_monto_de_la_linea():
    """El caso de Kevin: el único «monto» del mensaje era el teléfono y se ponía como monto del pago."""
    args = {"cliente_nombre": "Kevin Cardona", "metodo_pago": "QR",
            "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": 3}]}
    r = restaurar_monto("registrar_pago", args, "Kevin Cardona pagó semana hoy 24 de noviembre por qr, este es el número de contacto 3189183515")
    assert r["lineas"][0].get("monto") is None


def test_una_linea_de_telefono_no_genera_duda():
    texto = "Cliente nuevo Danna roncancio $50,000 mes en efectivo\nTeléfono 3214592060"
    assert _lineas_sin_atender(texto, buscados=[], escrituras=[SimpleNamespace(input={"cliente_nombre": "Danna roncancio"})],
                               dudas=[]) == []


@pytest.mark.parametrize("linea", ["Cel 3214592060", "Tel 321 459 2060", "WhatsApp 3214592060", "Cédula 1020304050", "3214592060"])
def test_las_etiquetas_de_datos_y_los_numeros_sueltos_no_son_pagos(linea):
    texto = f"Danna Roncancio 50 mil efectivo\n{linea}"
    assert _lineas_sin_atender(texto, buscados=[("Danna", [1])], escrituras=[], dudas=[]) == []


def test_un_pago_olvidado_junto_a_un_telefono_sigue_detectandose():
    texto = "Cesar 5 rutina efectivo\nTeléfono 3214592060"
    assert [d["texto_afectado"] for d in _lineas_sin_atender(texto, buscados=[], escrituras=[], dudas=[])] == ["Cesar 5 rutina efectivo"]
