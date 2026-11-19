# El cierre lo redacta el programa y los audios no se pierden en silencio.
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app.models.models import MensajeRaw
from app.services import fechas
from app.services.comandos import ComandoConocido, detectar_comando
from app.services.reportes import generar_reporte_dia, texto_cierre

CIERRE = {
    "fecha": date(2026, 11, 12), "total_general": Decimal("250000"), "cantidad_pagos": 3,
    "por_metodo_pago": {"EFECTIVO": Decimal("100000"), "NEQUI": Decimal("150000")},
    "por_categoria": {"GYM": Decimal("230000"), "PRODUCTO": Decimal("20000")},
    "pendientes_de_aclaracion": 0,
}


def test_texto_cierre_sale_siempre_igual_y_con_las_cifras_de_la_base():
    t = texto_cierre(CIERRE)
    assert t.splitlines()[0] == "💰 Cierre de caja — 12/11/2026"
    assert "Total: $250.000 · 3 movimientos" in t
    assert "Efectivo $100.000" in t and "Nequi $150.000" in t
    assert "Membresías $230.000" in t and "Productos $20.000" in t
    assert "por aclarar" not in t
    assert texto_cierre(CIERRE) == t


def test_texto_cierre_sin_pagos_y_con_pendientes():
    assert "ningún pago" in texto_cierre({**CIERRE, "cantidad_pagos": 0, "total_general": 0})
    assert "2 pagos por aclarar" in texto_cierre({**CIERRE, "pendientes_de_aclaracion": 2})


def test_detectar_comando_tolera_tildes_signos_y_variantes():
    for t in ("Cierre", "¡cierre!", "cierre de hoy", "Cierre de caja.", "  caja  de hoy "):
        assert detectar_comando(t) == ComandoConocido.CIERRE, t
    assert detectar_comando("¿quién debe?") == ComandoConocido.DEUDORES
    assert detectar_comando("cierre de la caja de Juan 20 mil") is None


def test_reporte_del_dia_avisa_de_los_audios(db):
    dia = fechas.hoy()
    inicio, _ = fechas.limites_del_dia(dia)
    ts = inicio.replace(tzinfo=None) if inicio.tzinfo else inicio
    db.add(MensajeRaw(telefono="57300", tipo="audio", mensaje="{}", timestamp=ts,
                              payload_raw="{}", mensaje_id="AUD1"))
    db.commit()
    assert "🎧 1 audio sin procesar" in generar_reporte_dia(db, dia)


def test_comando_membresias_activas(db, monkeypatch):
    from datetime import date
    from app.services import comandos
    monkeypatch.setattr(comandos, "obtener_membresias_por_vencer", lambda db, days: [
        {"cliente_nombre": "Ana Ruiz", "fecha_fin": date(2026, 11, 12)},
        {"cliente_nombre": "Luis Paz", "fecha_fin": date(2026, 12, 3)}])
    for t in ("Membresías activas", "Todas las membresías activas", "todas las activas"):
        assert detectar_comando(t) == ComandoConocido.ACTIVAS, t
    out = comandos.ejecutar_comando(db, ComandoConocido.ACTIVAS)
    assert out.splitlines() == ["✅ Membresías activas (2)", "1. Ana Ruiz · vence 12/11/2026",
                                "2. Luis Paz · vence 03/12/2026"]


def test_comando_pagos_del_dia(db):
    from datetime import timedelta
    from app.services import comandos
    hoy = fechas.hoy()
    assert detectar_comando("Quién pagó ayer") == ComandoConocido.PAGOS
    assert comandos._fecha_pedida("quien pago ayer") == hoy - timedelta(days=1)
    assert comandos._fecha_pedida("todos los pagos del 11") == comandos._a_fecha("11")
    assert detectar_comando("pagos de hoy") == ComandoConocido.PAGOS
    assert detectar_comando("reporte de ayer") == ComandoConocido.REPORTE
    assert detectar_comando("Juan pagó ayer 50 mil") is None      # un pago, no una consulta
    texto = comandos.ejecutar_comando(db, ComandoConocido.PAGOS, "pagos de ayer")
    assert texto.startswith("💰 No se registraron pagos del ")


def test_reporte_del_dia_cuenta_las_imagenes_por_verificar(db):
    dia = fechas.hoy()
    inicio, _ = fechas.limites_del_dia(dia)
    ts = inicio.replace(tzinfo=None) if inicio.tzinfo else inicio
    for n in range(3):
        db.add(MensajeRaw(telefono="57300", tipo="image", mensaje="{}", timestamp=ts,
                          payload_raw="{}", mensaje_id=f"IMG{n}"))
    db.commit()
    texto = generar_reporte_dia(db, dia)
    assert "🧾 3 imágenes por verificar" in texto
    assert "SI ALGUNO DE ESTOS PAGOS NO ENTRÓ A LA CUENTA, ANÚLALO, PORQUE YA ESTÁ REGISTRADO." in texto
    assert "Para anular un pago: anular P<número> o Anular pago de: <nombre>" in texto
    assert "imágenes por verificar" not in generar_reporte_dia(db, dia - timedelta(days=1))


def test_anular_pago_de_nombre_acepta_dos_puntos():
    from app.services.anulaciones import detectar_anulacion_por_nombre
    assert detectar_anulacion_por_nombre("Anular pago de: Laura Juliana Trujillo") == "Laura Juliana Trujillo"
    assert detectar_anulacion_por_nombre("anular pago de Laura Trujillo") == "Laura Trujillo"
    assert detectar_anulacion_por_nombre("anular P45") is None
