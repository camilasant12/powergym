"""Un cliente nuevo confirmado se crea aunque existan clientes con nombre PARECIDO; solo se reutiliza uno idéntico."""
from decimal import Decimal

import pytest

from app.models.models import Cliente, Pago, TipoMembresia, TipoMembresiaEnum
from app.services import confirmaciones
from app.services.clientes import asegurar_cliente, limpiar_nombre_cliente


@pytest.mark.parametrize("entrada,esperado", [
    ("Diana Victoria Martinez hija", "Diana Victoria Martinez"),
    ("Nohelis sierra Ramírez mama", "Nohelis sierra Ramírez"),
    ("Nohelis sierra Ramírez mamá", "Nohelis sierra Ramírez"),
    ("Ana Gómez", "Ana Gómez"),
    ("Ana Hija", "Ana Hija"),            # solo dos palabras: podría ser un apellido
    (None, None),
])
def test_limpia_el_parentesco(entrada, esperado):
    assert limpiar_nombre_cliente(entrada) == esperado


def test_se_crea_aunque_haya_parecidos(db):
    db.add_all([Cliente(nombre="Diana Núñez"), Cliente(nombre="Sofia Martinez"), Cliente(nombre="María Martinez")])
    db.commit()
    nuevo = asegurar_cliente(db, None, "Diana victoria Martinez hija")
    db.commit()
    assert db.get(Cliente, nuevo).nombre == "Diana victoria Martinez"
    assert db.query(Cliente).count() == 4


def test_un_nombre_identico_se_reutiliza(db):
    primero = asegurar_cliente(db, None, "Nohelis Sierra Ramírez")
    db.commit()
    assert asegurar_cliente(db, None, "nohelis sierra ramirez mamá") == primero
    assert db.query(Cliente).count() == 1


def test_el_lote_de_dos_clientes_nuevos_con_parecidos_se_registra(db, monkeypatch):
    """El caso del grupo: 100 mil por transferencia, dos clientas nuevas, y existen otras Martinez/Ramírez."""
    db.add_all([Cliente(nombre="Diana Núñez"), Cliente(nombre="María Martinez"), Cliente(nombre="Consuelo Ramírez"),
                Cliente(nombre="Nohelia")])
    mensualidad = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad)
    db.commit()

    def pago(nombre):
        return {"tool": "registrar_pago", "argumentos": {
            "cliente_nombre": nombre, "metodo_pago": "TRANSFERENCIA", "monto_total": 50000,
            "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "monto": 50000, "tipo_membresia_id": mensualidad.id}],
            "reportado_por": "Camila"}}

    accion = confirmaciones.guardar_accion_pendiente(
        db, "4915210387761", "lote",
        {"acciones": [pago("Diana victoria Martinez hija"), pago("Nohelis sierra Ramírez mama")], "dudas": []},
        "Diana ... Nohelis ... transferencia de 100 mil", "Camila")
    r = confirmaciones.procesar_respuesta_confirmacion(db, "4915210387761", "sí", accion=accion)
    assert r["registradas"] == 2 and r["fallidas"] == 0
    assert db.query(Pago).count() == 2
    nombres = {c.nombre for c in db.query(Cliente)}
    assert {"Diana victoria Martinez", "Nohelis sierra Ramírez"} <= nombres
