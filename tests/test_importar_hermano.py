from scripts.importar_clientes_hermano import fusionar_repetidos, nombres_parecidos, nombres_repetidos, resumen_archivos, revisar


def _datos():
    clientes = [
        {"id": "c1", "first_name": "María", "last_name": "Pérez", "phone": "+573001", "is_active": True},
        {"id": "c2", "first_name": "Maria", "last_name": "Perez ", "phone": "+573001", "is_active": False},
        {"id": "c3", "first_name": "Ana", "last_name": "Gómez", "phone": None, "is_active": True},
    ]
    planes = [{"id": "p1", "name": "Mensualidad"}]
    subs = [
        {"id": "s1", "client_id": "c1", "plan_id": "p1", "status": "active", "end_date": "2026-12-01"},
        {"id": "s2", "client_id": "c2", "plan_id": "p1", "status": "expired", "end_date": "2026-01-01"},
    ]
    pagos = [{"id": "x1", "subscription_id": "s1"}]
    return {"clients": clientes, "plans": planes, "subscriptions": subs, "payments": pagos}


def test_sin_problemas_en_datos_consistentes():
    assert revisar(_datos()) == []


def test_detecta_referencias_rotas():
    d = _datos()
    d["subscriptions"].append({"id": "s9", "client_id": "nadie", "plan_id": "pX", "status": "active", "end_date": "2026-01-01"})
    d["payments"].append({"id": "x9", "subscription_id": "s_no_existe"})
    p = revisar(d)
    assert any("cliente inexistente" in x for x in p) and any("plan inexistente" in x for x in p)
    assert any("membresía inexistente" in x for x in p)


def test_nombres_repetidos_ignora_tildes_mayusculas_y_espacios():
    r = nombres_repetidos(_datos())
    assert {x["nombre"].strip() for x in r} == {"María Pérez", "Maria Perez"}
    assert all(x["mismo_telefono_que_otro"] == "sí" for x in r)
    assert {x["membresias"] for x in r} == {1}


def test_resumen():
    assert "3 clientes, 2 membresías (active=1, expired=1), 1 pagos" in resumen_archivos(_datos())


def _con_cedulas():
    d = _datos()
    d["clients"][0].update(dni_number="111", alternative_phone=None, created_at="2026-01-01")
    d["clients"][1].update(dni_number="222", alternative_phone=None, created_at="2026-02-01")
    d["clients"][2].update(dni_number="333", alternative_phone=None, created_at="2026-02-01")
    return d


def test_fusionar_deja_un_cliente_y_conserva_la_historia():
    d, informe = fusionar_repetidos(_con_cedulas())
    assert [c["id"] for c in d["clients"]] == ["c1", "c3"]          # se queda c1: su membresía vence más tarde
    assert {s["client_id"] for s in d["subscriptions"]} == {"c1"}    # la vencida de c2 pasó a c1
    assert len(d["subscriptions"]) == 2 and len(d["payments"]) == 1
    assert d["clients"][0]["is_active"] is True and "cédula 111" in informe[0] and "cédula 222" in informe[0]


def test_el_fusionado_queda_con_la_cedula_en_blanco_y_los_demas_no():
    d, _ = fusionar_repetidos(_con_cedulas())
    fusionado, otro = d["clients"]
    assert fusionado["dni_number"] is None and fusionado["dni_type"] is None
    assert otro["dni_number"] == "333"


def test_el_telefono_es_el_del_registro_con_la_membresia_mas_reciente():
    d = _con_cedulas()
    d["clients"][0]["phone"] = "+573111"          # c1: membresía vence 2026-12-01 (la más reciente)
    d["clients"][1]["phone"] = "+573222"          # c2: vence 2026-01-01
    d2, _ = fusionar_repetidos(d)
    assert d2["clients"][0]["phone"] == "+573111" and d2["clients"][0]["alternative_phone"] == "+573222"
    d = _con_cedulas()
    d["clients"][0]["phone"], d["clients"][1]["phone"] = "+573111", "+573222"
    d["subscriptions"][1]["end_date"] = "2027-01-01"      # ahora la más reciente es la de c2
    d3, _ = fusionar_repetidos(d)
    assert d3["clients"][0]["id"] == "c2" and d3["clients"][0]["phone"] == "+573222"


def test_fusionar_rescata_el_telefono_que_faltaba():
    d = _con_cedulas()
    d["clients"][0]["phone"] = None
    d["clients"][1]["phone"] = "+573009"
    d2, _ = fusionar_repetidos(d)
    assert d2["clients"][0]["phone"] == "+573009"


def test_fusionar_guarda_el_otro_telefono_como_alterno():
    d = _con_cedulas()
    d["clients"][1]["phone"] = "+573999"
    d2, _ = fusionar_repetidos(d)
    assert d2["clients"][0]["phone"] == "+573001" and d2["clients"][0]["alternative_phone"] == "+573999"


def test_fusionar_solo_mismo_telefono_respeta_los_distintos():
    d = _con_cedulas()
    d["clients"][1]["phone"] = "+573999"
    d2, informe = fusionar_repetidos(d, solo_mismo_telefono=True)
    assert len(d2["clients"]) == 3 and "NO se fusionó" in informe[0]
    d3, _ = fusionar_repetidos(_con_cedulas(), solo_mismo_telefono=True)     # mismo teléfono: sí
    assert len(d3["clients"]) == 2


def test_fusionar_no_junta_dos_membresias_activas():
    d = _con_cedulas()
    d["subscriptions"][1]["status"] = "active"
    d2, informe = fusionar_repetidos(d)
    assert len(d2["clients"]) == 3 and "los dos tienen una membresía activa" in informe[0]


def test_nombres_parecidos_detecta_errores_de_escritura_pero_no_los_exactos():
    d = {"clients": [{"first_name": "Karen", "last_name": "García"}, {"first_name": "Karmen", "last_name": "Garcia"},
                     {"first_name": "Luis", "last_name": "Pérez"}, {"first_name": "Luis", "last_name": "Perez"}]}
    assert nombres_parecidos(d) == [("karen garcia", "karmen garcia")]
