"""Notificaciones de Bancolombia por correo: se leen con reglas y solo se avisa lo del gimnasio."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import fechas
from app.services.transferencias import aviso_si_corresponde, leer_notificacion

# el formato real que llega por correo (la llave va tapada)
CORREO = ("¡Listo! Todo salió bien con tus movimientos Bancolombia: POWER GYM, recibiste un pago de SEBASTIAN CUMBE "
          "TORRES por $5,000.00 en tu cuenta *3560 conectado a la llave 0000000000 el 04/12/2026 a las 18:49. Con "
          "codigo QR es facil y de una. Dudas al 018000912345.")
AHORA = datetime(2026, 12, 4, 19, 0, tzinfo=fechas.ZONA_HORARIA)


@pytest.fixture(autouse=True)
def cuenta(monkeypatch):
    monkeypatch.setenv("CUENTA_GIMNASIO", "3560")


def test_se_lee_el_pago_recibido():
    t, motivo = leer_notificacion(CORREO)
    assert motivo is None
    assert (t.nombre, t.monto, t.cuenta) == ("SEBASTIAN CUMBE TORRES", 5000, "3560")
    assert t.momento == datetime(2026, 12, 4, 18, 49, tzinfo=fechas.ZONA_HORARIA)


def test_el_aviso_para_el_grupo_no_trae_cuenta_ni_llave():
    aviso, motivo = aviso_si_corresponde(CORREO, ahora=AHORA)
    assert motivo is None
    assert aviso == "💸 Llegó una transferencia de Sebastian Cumbe Torres por $5.000 (04/12 a las 18:49). ¿A qué corresponde?"
    assert "3560" not in aviso and "0000000000" not in aviso


@pytest.mark.parametrize("monto,esperado", [("5,000.00", 5000), ("50,000.00", 50000), ("1,250,000.50", 1250000),
                                            ("50000", 50000), ("5.000", 5000), ("18,000", 18000)])
def test_montos_con_coma_punto_y_centavos(monto, esperado):
    texto = CORREO.replace("$5,000.00", f"${monto}")
    assert leer_notificacion(texto)[0].monto == esperado


def test_otra_cuenta_se_omite():
    texto = CORREO.replace("*3560", "*7111")
    assert aviso_si_corresponde(texto, ahora=AHORA) == (None, "otra cuenta")


def test_las_salidas_se_omiten():
    assert aviso_si_corresponde("Bancolombia: transferiste $50,000.00 desde tu cuenta *7111 a Juan", ahora=AHORA)[0] is None
    assert aviso_si_corresponde("Bancolombia: transferiste $50,000.00 a la llave 123", ahora=AHORA)[0] is None


def test_un_correo_cualquiera_se_omite():
    assert aviso_si_corresponde("Tu extracto de noviembre ya está disponible", ahora=AHORA) == (None, "no es un pago recibido")
    assert aviso_si_corresponde("", ahora=AHORA)[0] is None


def test_una_notificacion_vieja_no_se_publica_como_nueva():
    assert aviso_si_corresponde(CORREO, ahora=AHORA + timedelta(hours=13)) == (None, "notificación vieja")
    assert aviso_si_corresponde(CORREO, ahora=AHORA + timedelta(hours=11))[0] is not None


def test_una_fecha_futura_se_omite():
    assert aviso_si_corresponde(CORREO, ahora=AHORA - timedelta(days=2)) == (None, "fecha en el futuro")


def test_correo_reenviado_con_encabezado_tambien_se_lee():
    reenviado = "---------- Forwarded message ---------\nFrom: Alertas <alertas@x>\nSubject: Alerta\n\n" + CORREO
    assert aviso_si_corresponde(reenviado, ahora=AHORA)[0] is not None


def test_sin_cuenta_configurada_acepta_cualquiera(monkeypatch):
    monkeypatch.delenv("CUENTA_GIMNASIO")
    assert leer_notificacion(CORREO.replace("*3560", "*9999"))[0] is not None


def test_la_ruta_responde_con_el_aviso_o_el_motivo(monkeypatch):
    monkeypatch.setenv("TRANSFERENCIA_MAX_HORAS", "100000")     # el correo de ejemplo es de una fecha fija
    cliente = TestClient(app)
    r = cliente.post("/transferencias/leer", json={"texto": CORREO}).json()
    assert r["respuesta"].startswith("💸 Llegó una transferencia de Sebastian Cumbe Torres por $5.000")
    r = cliente.post("/transferencias/leer", json={"texto": "hola"}).json()
    assert r == {"respuesta": None, "motivo": "no es un pago recibido"}


# segundo formato real de Bancolombia (6-dic): «Recibiste una transferencia por $… de NOMBRE en tu cuenta **3560, el dd/mm/aa …»
CORREO_TRANSFERENCIA = ("¡Listo! Todo salió bien con tus movimientos Bancolombia: Recibiste una transferencia por $20,000.00 de "
                        "OMAR AFANADOR en tu cuenta **3560, el 06/12/26 a las 16:01. Si tienes dudas, hablemos: 018000931987. "
                        "Siempre a tu lado.")
AHORA_6 = datetime(2026, 12, 6, 16, 10, tzinfo=fechas.ZONA_HORARIA)


def test_formato_de_transferencia_recibida():
    t, motivo = leer_notificacion(CORREO_TRANSFERENCIA)
    assert motivo is None
    assert (t.nombre, t.monto, t.cuenta) == ("OMAR AFANADOR", 20000, "3560")
    assert t.momento == datetime(2026, 12, 6, 16, 1, tzinfo=fechas.ZONA_HORARIA)
    aviso, _ = aviso_si_corresponde(CORREO_TRANSFERENCIA, ahora=AHORA_6)
    assert aviso == "💸 Llegó una transferencia de Omar Afanador por $20.000 (06/12 a las 16:01). ¿A qué corresponde?"


def test_formato_de_transferencia_con_otra_cuenta_se_omite():
    assert aviso_si_corresponde(CORREO_TRANSFERENCIA.replace("**3560", "**7111"), ahora=AHORA_6) == (None, "otra cuenta")


def test_formato_de_transferencia_reenviado_se_lee():
    reenviado = "From: Alertas y Notificaciones <a@b>\nSent: Sunday\nSubject: Alertas y Notificaciones\n\n" + CORREO_TRANSFERENCIA
    assert aviso_si_corresponde(reenviado, ahora=AHORA_6)[0] is not None


#Test 3
CORREO_TRANSFERENCIA_DE = ("Bancolombia: MARIA, recibiste una transferencia de JOEL ANGEL VERA HERRERA por $28,000.00 en tu cuenta "
                           "*3560 conectada a la llave @marias255602 el 12/12/26 a las 18:57. Con llaves es de una y gratis. "
                           "Dudas al 018000912345")
AHORA_12 = datetime(2026, 12, 12, 19, 0, tzinfo=fechas.ZONA_HORARIA)


def test_formato_transferencia_de_nombre_por_monto():
    t, motivo = leer_notificacion(CORREO_TRANSFERENCIA_DE)
    assert motivo is None
    assert (t.nombre, t.monto, t.cuenta) == ("JOEL ANGEL VERA HERRERA", 28000, "3560")
    aviso, _ = aviso_si_corresponde(CORREO_TRANSFERENCIA_DE, ahora=AHORA_12)
    assert aviso == "💸 Llegó una transferencia de Joel Angel Vera Herrera por $28.000 (12/12 a las 18:57). ¿A qué corresponde?"
    assert "marias255602" not in aviso and "3560" not in aviso


def test_formato_transferencia_de_otra_cuenta_se_omite():
    assert aviso_si_corresponde(CORREO_TRANSFERENCIA_DE.replace("*3560", "*7111"), ahora=AHORA_12) == (None, "otra cuenta")