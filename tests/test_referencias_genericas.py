"""«Ella», «ese chico»: no son nombres. El backend no los busca ni los registra."""
import pytest

from app.models.models import Cliente
from app.services.agente_tools import ejecutar_tool, validar_cliente_referencia
from app.services.clientes import asegurar_cliente, es_referencia_generica


@pytest.mark.parametrize("texto", ["Ella", "ella", "él", "Ese chico", "esa señora", "una chica", "alguien", "el mismo", "La otra"])
def test_son_referencias(texto):
    assert es_referencia_generica(texto)


@pytest.mark.parametrize("texto", ["Ella Fitzgerald", "Camilo Pena", "Sebastián", "Elena", "Chico Buarque", "", None, "  "])
def test_son_nombres_o_vacios(texto):
    assert not es_referencia_generica(texto)


def test_buscar_cliente_no_busca_un_pronombre(db):
    db.add(Cliente(nombre="Ella Mora"))
    db.commit()
    r = ejecutar_tool(db, "buscar_cliente", {"nombre": "Ella"}, "x")
    assert r["clientes"] == [] and "pedir_aclaracion" in r["aviso"]


def test_buscar_cliente_normal_sigue_funcionando(db):
    db.add(Cliente(nombre="Ella Mora"))
    db.commit()
    assert [c["nombre"] for c in ejecutar_tool(db, "buscar_cliente", {"nombre": "Ella Mora"}, "x")["clientes"]] == ["Ella Mora"]


def test_no_se_crea_un_cliente_llamado_ella(db):
    with pytest.raises(ValueError, match="no es el nombre"):
        asegurar_cliente(db, None, "ella")
    assert db.query(Cliente).count() == 0


def test_una_operacion_para_ella_se_convierte_en_pregunta():
    assert "¿Quién es «Ella»?" in validar_cliente_referencia({"cliente_nombre": "Ella"})
    assert validar_cliente_referencia({"cliente_nombre": "Ana Gómez"}) is None
    assert validar_cliente_referencia({"cliente_id": 4}) is None
