from app.services.telefonos import corregir_telefonos


def test_un_digito_perdido_se_restaura_en_la_duda():
    salida = {"tipo": "ambigua", "dudas": [{"pregunta": "¿Es cliente nuevo? Tel 314223315", "texto_afectado": "Ana 314223315 rutina"}]}
    r = corregir_telefonos(salida, "Ana 3142223315 rutina")
    assert r["dudas"][0]["pregunta"] == "¿Es cliente nuevo? Tel 3142223315"
    assert r["dudas"][0]["texto_afectado"] == "Ana 3142223315 rutina"


def test_el_campo_telefono_de_un_argumento_tambien():
    salida = {"tipo": "accion_pendiente_confirmacion", "contenido": {"tool": "crear_cliente",
              "argumentos": {"nombre": "Ana", "telefono": "314223315"}, "mensaje_original": "Ana 3142223315"}}
    assert corregir_telefonos(salida, "Ana 3142223315")["contenido"]["argumentos"]["telefono"] == "3142223315"


def test_un_digito_cambiado_o_sobrante_tambien():
    assert corregir_telefonos({"x": "3142223316"}, "Ana 3142223315") == {"x": "3142223315"}
    assert corregir_telefonos({"x": "31422233155"}, "Ana 3142223315") == {"x": "3142223315"}


def test_si_ya_esta_bien_o_con_otro_formato_no_se_toca_lo_correcto():
    assert corregir_telefonos({"x": "Tel 3142223315"}, "Ana 3142223315") == {"x": "Tel 3142223315"}
    assert corregir_telefonos({"x": "Tel 314 222 3315"}, "Ana 3142223315") == {"x": "Tel 314 222 3315"}


def test_un_telefono_que_el_mensaje_no_dijo_no_se_inventa_ni_se_cambia():
    assert corregir_telefonos({"x": "3001112233"}, "Ana 3142223315") == {"x": "3001112233"}


def test_montos_y_fechas_no_se_confunden():
    s = {"x": "Pagó $50.000 el 12/12, plan de $1.500.000"}
    assert corregir_telefonos(s, "Ana 3142223315 pagó 50.000") == s


def test_con_dos_telefonos_parecidos_no_adivina():
    assert corregir_telefonos({"x": "314222331"}, "A 3142223315 B 3142223316") == {"x": "314222331"}


def test_sin_telefonos_en_el_mensaje_devuelve_lo_mismo():
    s = {"x": "314223315"}
    assert corregir_telefonos(s, "Ana rutina 5000") is s
