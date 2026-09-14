# tests/test_comandos.py
from app.services.comandos import detectar_comando, ComandoConocido


def test_detecta_cierre():
    assert detectar_comando("cierre") == ComandoConocido.CIERRE
    assert detectar_comando("Cierre") == ComandoConocido.CIERRE  # normaliza mayúsculas
    assert detectar_comando("  cierre  ") == ComandoConocido.CIERRE  # normaliza espacios


def test_no_detecta_mensaje_transaccional():
    """Un reporte real de transacción NO debe confundirse con un comando."""
    assert detectar_comando("Juan queda debiendo 20") is None
    assert detectar_comando("Santiago 5000 QR rutina") is None


def test_detecta_variantes_deudores():
    assert detectar_comando("deudores") == ComandoConocido.DEUDORES
    assert detectar_comando("quien debe") == ComandoConocido.DEUDORES