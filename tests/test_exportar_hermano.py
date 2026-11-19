from scripts.exportar_clientes_hermano import leer_tabla, limpiar, resumen


def test_pagina_hasta_que_llega_un_lote_incompleto():
    llamadas = []

    def pedir(endpoint, llave, desde, hasta):
        llamadas.append((desde, hasta))
        return [{"id": i} for i in range(desde, min(hasta + 1, 2300))]

    filas = leer_tabla("https://x.supabase.co/", "k", "clients", pedir=pedir)
    assert len(filas) == 2300 and llamadas == [(0, 999), (1000, 1999), (2000, 2999)]


def test_quita_los_datos_que_el_bot_no_usa():
    c = {"id": 1, "first_name": "Ana", "phone": "57300", "email": "a@x.com", "birth_date": "1990-01-01",
         "address": "calle 1", "gender": "F", "metadata": {}}
    assert limpiar("clients", [c]) == [{"id": 1, "first_name": "Ana", "phone": "57300"}]
    assert limpiar("subscriptions", [{"id": 1, "status": "active"}]) == [{"id": 1, "status": "active"}]


def test_resumen_cuenta_estados_y_telefonos():
    t = resumen({"clients": [{"phone": None}, {"phone": "1"}], "subscriptions": [{"status": "active"}, {"status": "expired"}, {"status": "active"}]})
    assert "membresías por estado: active=2, expired=1" in t and "clientes sin teléfono: 1" in t
