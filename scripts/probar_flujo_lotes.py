# scripts/probar_flujo_lotes.py
"""
Pruebas end-to-end del flujo de lotes y clientes nuevos, contra la BD de
desarrollo y la API real de Claude. Los mensajes entran por el webhook real
(igual que desde WhatsApp), y después se revisa la BD.

    python -m scripts.probar_flujo_lotes            # todas
    python -m scripts.probar_flujo_lotes 3 9        # solo las pruebas 3 y 9

Escribe en la BD de desarrollo (pagos y clientes de prueba), pero al terminar
borra todo lo que creó: lo que dejaran las pruebas cambiaría el resultado de
los evals (ej. un cliente con membresía pagada hasta marzo). Cada corrida usa
teléfonos nuevos y nombres inventados que no existen en la BD.
La prueba 7 (eval completo) se corre aparte: python -m evals.run_eval

El primer mensaje de cada prueba también está en evals/casos_clientes_lotes.py
(set "clientes" del eval), que es más barato: no confirma ni escribe en la BD.
Este script cubre lo que el eval no puede: confirmar con "sí"/"no", responder
la aclaración, el doble "sí" y los casos que preparan datos antes.
"""
import random
import sys
import time
import traceback

from fastapi.testclient import TestClient
from rapidfuzz import fuzz
from sqlalchemy import func, or_

from app.database import SessionLocal
from app.main import app
from app.models.models import (
    AccionPendiente, Aclaracion, Cliente, Deuda, EstadoAccionPendiente, Evento,
    MensajeRaw, Membresia, Pago, PagoLinea,
)
from app.services.agente_tools import ejecutar_tool
from app.services.clientes import buscar_cliente

client = TestClient(app)
db = SessionLocal()
CORRIDA = str(int(time.time()))[-6:]

NOMBRES = ["Eustaquio", "Filomena", "Gumersindo", "Hermenegilda", "Leocadio", "Petronila",
           "Rigoberta", "Segismundo", "Teodomira", "Wenceslao", "Clotilde", "Anacleto"]
APELLIDOS = ["Arboleda", "Benavides", "Cifuentes", "Galeano", "Montoya", "Quintero",
             "Restrepo", "Zuluaga", "Villegas", "Ospina", "Echeverri", "Sarmiento"]
_usados: list[str] = []
_telefonos: set[str] = set()

# lo que ya existía antes de correr: todo lo que tenga un id mayor lo creó esta corrida
MAX_ID_INICIAL = {
    modelo: db.query(func.coalesce(func.max(modelo.id), 0)).scalar()
    for modelo in (Cliente, Membresia)
}


# ---------------------------------------------------------------- helpers

def telefono(n: int) -> str:
    tel = f"57300{CORRIDA}{n:02d}"
    _telefonos.add(tel)
    return tel


def enviar(tel: str, texto: str) -> dict:
    """Manda un mensaje de texto al webhook con el formato de WhatsApp."""
    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "from": tel, "type": "text", "timestamp": str(int(time.time())),
        "text": {"body": texto},
    }]}}]}]}
    r = client.post("/webhook", json=payload)
    r.raise_for_status()
    respuesta = r.json()
    print(f"    [{tel[-2:]}] >> {texto!r}\n         << {respuesta}")
    return respuesta


def nombre_nuevo() -> str:
    """Un nombre que no se parece a ningún cliente ni a otro nombre de esta corrida."""
    while True:
        nombre = f"{random.choice(NOMBRES)} {random.choice(APELLIDOS)}"
        if buscar_cliente(db, nombre):
            continue
        if any(fuzz.WRatio(nombre, otro) >= 80 for otro in _usados):
            continue
        _usados.append(nombre)
        return nombre


def clientes_llamados(nombre: str) -> list[Cliente]:
    db.expire_all()
    return db.query(Cliente).filter(Cliente.nombre.ilike(nombre)).all()


def accion_pendiente(tel: str) -> AccionPendiente | None:
    db.expire_all()
    return (db.query(AccionPendiente)
            .filter_by(telefono=tel, estado=EstadoAccionPendiente.ESPERANDO_CONFIRMACION)
            .order_by(AccionPendiente.timestamp.desc()).first())


def ultima_aclaracion(tel: str) -> Aclaracion | None:
    db.expire_all()
    return db.query(Aclaracion).filter_by(telefono=tel).order_by(Aclaracion.id.desc()).first()


def pagos_de(cliente_id: int) -> int:
    db.expire_all()
    return db.query(Pago).filter_by(cliente_id=cliente_id).count()


def acciones_de(pendiente: AccionPendiente) -> list[dict]:
    """Las operaciones de una acción pendiente, sea individual o lote."""
    if pendiente.tool == "lote":
        return pendiente.argumentos["acciones"]
    return [{"tool": pendiente.tool, "argumentos": pendiente.argumentos}]


def camilo_id() -> int:
    encontrados = clientes_llamados("Camilo Prueba Nuevo")
    if not encontrados:
        raise AssertionError("No existe 'Camilo Prueba Nuevo' en la BD")
    return encontrados[0].id


def check(condicion: bool, mensaje: str):
    if not condicion:
        raise AssertionError(mensaje)


# ---------------------------------------------------------------- pruebas

def prueba_1():
    """Nada a medias: tipo_membresia_id inexistente -> falla y no queda el cliente."""
    s = SessionLocal()
    fallo = False
    try:
        ejecutar_tool(s, "registrar_pago", {
            "cliente_id": None, "cliente_nombre": "Zeta Prueba Fallida",
            "monto_total": 50000, "metodo_pago": "EFECTIVO",
            "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "monto": 50000, "tipo_membresia_id": 999999}],
            "reportado_por": "prueba",
        }, mensaje_original="prueba 1: nada a medias")
    except Exception as e:
        fallo = True
        print(f"    falló como se esperaba: {type(e).__name__}")
        s.rollback()
    finally:
        s.close()
    check(fallo, "registrar_pago no falló con un tipo_membresia_id inexistente")
    zeta = clientes_llamados("Zeta%")
    print(f"    clientes 'Zeta': {len(zeta)}")
    check(len(zeta) == 0, f"quedó creado el cliente: {[c.nombre for c in zeta]}")


def prueba_2():
    """El 'no' con un lote: dos clientes nuevos, 'no' -> rechazada y nadie creado."""
    tel, a, b = telefono(2), nombre_nuevo(), nombre_nuevo()
    r = enviar(tel, f"{a} pagó mensualidad en efectivo. {b} pagó quincena por nequi")
    p = accion_pendiente(tel)
    check(p is not None and p.tool == "lote", f"esperaba un lote pendiente; quedó {p and p.tool} ({r})")
    r = enviar(tel, "no")
    check(r.get("status") == "accion_rechazada", f"esperaba accion_rechazada, llegó {r}")
    for n in (a, b):
        check(not clientes_llamados(n), f"se creó el cliente {n} aunque se rechazó")


def prueba_3():
    """Cliente que ya existe: usa su cliente_id, sin 'cliente nuevo' ni duplicado."""
    tel, cid = telefono(3), camilo_id()
    pagos_antes = pagos_de(cid)
    r = enviar(tel, "Camilo Prueba Nuevo pagó mensualidad en efectivo")
    check("cliente nuevo" not in r.get("mensaje_bot", ""), f"dice 'cliente nuevo': {r.get('mensaje_bot')}")
    p = accion_pendiente(tel)
    check(p is not None, f"no quedó acción pendiente ({r})")
    args = acciones_de(p)[0]["argumentos"]
    check(args.get("cliente_id") == cid and not args.get("cliente_nombre"),
          f"no usó el cliente_id {cid}: {args}")
    r = enviar(tel, "si")
    check(r.get("status") == "accion_ejecutada", f"no se ejecutó: {r}")
    check(len(clientes_llamados("Camilo Prueba Nuevo")) == 1, "se duplicó Camilo Prueba Nuevo")
    check(pagos_de(cid) == pagos_antes + 1, "no se registró el pago de Camilo")


def prueba_4():
    """Mezcla: 'cliente nuevo, se crea' solo en la línea del cliente nuevo."""
    tel, nuevo = telefono(4), nombre_nuevo()
    r = enviar(tel, f"Camilo Prueba Nuevo pagó quincena por QR. {nuevo} pagó semana en efectivo")
    bot = r.get("mensaje_bot", "")
    lineas = bot.splitlines()
    linea_camilo = next((l for l in lineas if "Camilo" in l), None)
    linea_nuevo = next((l for l in lineas if nuevo.split()[0] in l), None)
    check(linea_camilo is not None and linea_nuevo is not None, f"no aparecen las dos líneas:\n{bot}")
    check("cliente nuevo" not in linea_camilo, f"Camilo marcado como nuevo: {linea_camilo}")
    check("(cliente nuevo, se crea)" in linea_nuevo, f"falta '(cliente nuevo, se crea)': {linea_nuevo}")
    enviar(tel, "no")  # solo se probaba el mensaje; no registramos nada


def prueba_5():
    """Doble 'sí': el segundo no duplica y se trata como mensaje nuevo."""
    tel, cid, nuevo = telefono(5), camilo_id(), nombre_nuevo()
    enviar(tel, f"Camilo Prueba Nuevo pagó semana en efectivo. {nuevo} pagó semana por nequi")
    p = accion_pendiente(tel)
    check(p is not None and p.tool == "lote", f"esperaba un lote pendiente; quedó {p and p.tool}")
    r = enviar(tel, "si")
    check(r.get("status") == "accion_ejecutada", f"no se ejecutó el lote: {r}")
    creados = clientes_llamados(nuevo)
    check(len(creados) == 1, f"esperaba 1 cliente {nuevo}, hay {len(creados)}")
    pagos_camilo, pagos_nuevo = pagos_de(cid), pagos_de(creados[0].id)

    r = enviar(tel, "si")
    check(r.get("status") != "accion_ejecutada", f"el segundo 'sí' ejecutó algo: {r}")
    check(pagos_de(cid) == pagos_camilo and pagos_de(creados[0].id) == pagos_nuevo,
          "el segundo 'sí' duplicó pagos")
    check(len(clientes_llamados(nuevo)) == 1, f"se duplicó el cliente {nuevo}")


def prueba_6():
    """Lote con una duda: registra las claras, pregunta solo la ambigua, no repite."""
    tel, cid, nuevo = telefono(6), camilo_id(), nombre_nuevo()
    pagos_camilo = pagos_de(cid)
    r = enviar(tel, f"Camilo Prueba Nuevo pagó semana en efectivo. {nuevo} pagó mensualidad "
                    f"por nequi. Mario Gómez pagó")
    p = accion_pendiente(tel)
    check(p is not None and p.tool == "lote", f"esperaba un lote pendiente; quedó {p and p.tool} ({r})")
    check(len(p.argumentos["acciones"]) == 2 and len(p.argumentos["dudas"]) >= 1,
          f"esperaba 2 acciones y al menos 1 duda: {p.argumentos}")

    r = enviar(tel, "si")
    check(r.get("status") == "accion_ejecutada", f"no se ejecutó el lote: {r}")
    creados = clientes_llamados(nuevo)
    check(pagos_de(cid) == pagos_camilo + 1 and len(creados) == 1 and pagos_de(creados[0].id) == 1,
          "no se registraron las dos operaciones claras")
    acl = ultima_aclaracion(tel)
    check(acl is not None and "Mario" in (acl.mensaje_original + acl.pregunta_generada),
          f"no quedó la aclaración de Mario: {acl and (acl.mensaje_original, acl.pregunta_generada)}")
    print(f"    aclaración guardada: {acl.mensaje_original!r} -> {acl.pregunta_generada!r}")

    enviar(tel, f"D{acl.id} 50 mil en efectivo")  # las dudas se responden por su número, no por "el siguiente mensaje"
    p = accion_pendiente(tel)
    check(p is not None, "tras responder la aclaración no quedó ninguna acción para confirmar")
    for a in acciones_de(p):
        args = a["argumentos"]
        check(args.get("cliente_id") != cid and args.get("cliente_nombre") != nuevo
              and args.get("cliente_id") not in [c.id for c in creados],
              f"repite una operación ya registrada: {a}")
    enviar(tel, "no")  # no registramos el pago de Mario


def prueba_9():
    """Error de tipeo: 'Prueva' encuentra a Camilo Prueba Nuevo, no crea duplicado."""
    tel, cid = telefono(9), camilo_id()
    r = enviar(tel, "Camilo Prueva Nuevo pagó 50 mil efectivo")
    p = accion_pendiente(tel)
    check(p is not None, f"no quedó acción pendiente ({r})")
    args = acciones_de(p)[0]["argumentos"]
    check(args.get("cliente_id") == cid and not args.get("cliente_nombre"),
          f"no usó a Camilo (id {cid}): {args}")
    enviar(tel, "no")
    check(not clientes_llamados("Camilo Prueva Nuevo"), "se creó 'Camilo Prueva Nuevo'")


def prueba_10():
    """Dos clientes con el mismo nombre: no adivina, pide aclaración."""
    tel, nombre = telefono(10), "Ofelia Prueba Gemela"
    existentes = clientes_llamados(nombre)
    for _ in range(2 - len(existentes)):
        db.add(Cliente(nombre=nombre))
    db.commit()
    check(len(clientes_llamados(nombre)) == 2, "no hay exactamente dos 'Ofelia Prueba Gemela'")
    r = enviar(tel, f"{nombre} pagó 50 mil efectivo")
    check(r.get("status") == "ambigua_guardada", f"esperaba aclaración, llegó {r}")
    check(accion_pendiente(tel) is None, "quedó una acción pendiente: adivinó el cliente")


def prueba_11():
    """Solo el primer nombre: hay varias Laura -> pregunta cuál."""
    tel = telefono(11)
    lauras = buscar_cliente(db, "Laura")
    print(f"    Lauras en la BD: {[c.nombre for c in lauras]}")
    r = enviar(tel, "Laura pagó 20 mil")
    if len(lauras) > 1:
        check(r.get("status") == "ambigua_guardada", f"esperaba que preguntara cuál Laura: {r}")
        check(accion_pendiente(tel) is None, "quedó una acción pendiente con alguna Laura")
    else:
        p = accion_pendiente(tel)
        check(p is not None and acciones_de(p)[0]["argumentos"].get("cliente_id") == lauras[0].id,
              f"no usó a la única Laura: {r}")
        enviar(tel, "no")


def prueba_12():
    """Persona sin pago: no crea cliente ni operación."""
    tel = telefono(12)
    r = enviar(tel, "Llegó Pedro Prueba Nuevo, quiere inscribirse")
    check(accion_pendiente(tel) is None, f"quedó una operación pendiente: {r}")
    check(not clientes_llamados("Pedro Prueba Nuevo"), "se creó el cliente Pedro Prueba Nuevo")


def limpiar():
    """Borra todo lo que creó esta corrida (identificado por sus teléfonos e ids)."""
    db.rollback()
    tels = list(_telefonos)
    pagos = [p.id for p in db.query(Pago).filter(Pago.reportado_por.in_(tels))]
    clientes = [c.id for c in db.query(Cliente).filter(Cliente.id > MAX_ID_INICIAL[Cliente])]
    clientes_tocados = {p.cliente_id for p in db.query(Pago).filter(Pago.id.in_(pagos))} | set(clientes)
    nuevo = lambda col: col.in_(tels)
    borrados = {
        "eventos": db.query(Evento).filter(or_(Evento.ref_pago_id.in_(pagos), nuevo(Evento.reportado_por),
                                               Evento.cliente_id.in_(clientes))),
        "deudas": db.query(Deuda).filter(or_(Deuda.pago_id.in_(pagos), nuevo(Deuda.reportado_por),
                                             Deuda.cliente_id.in_(clientes))),
        "lineas": db.query(PagoLinea).filter(PagoLinea.pago_id.in_(pagos)),
        "pagos": db.query(Pago).filter(Pago.id.in_(pagos)),
        # una membresía no guarda qué pago la creó: son las nuevas de los clientes con pagos de prueba
        "membresias": db.query(Membresia).filter(Membresia.id > MAX_ID_INICIAL[Membresia],
                                                 Membresia.cliente_id.in_(clientes_tocados)),
        "clientes": db.query(Cliente).filter(Cliente.id.in_(clientes)),
        "acciones": db.query(AccionPendiente).filter(nuevo(AccionPendiente.telefono)),
        "aclaraciones": db.query(Aclaracion).filter(nuevo(Aclaracion.telefono)),
        "mensajes": db.query(MensajeRaw).filter(nuevo(MensajeRaw.telefono)),
    }
    conteo = {k: q.delete(synchronize_session=False) for k, q in borrados.items()}
    db.commit()
    print(f"\nLimpieza: {conteo}")


PRUEBAS = {1: prueba_1, 2: prueba_2, 3: prueba_3, 4: prueba_4, 5: prueba_5, 6: prueba_6,
           9: prueba_9, 10: prueba_10, 11: prueba_11, 12: prueba_12}


def main():
    elegidas = [int(a) for a in sys.argv[1:]] or list(PRUEBAS)
    resultados = {}
    for n in elegidas:
        print(f"\n--- Prueba {n}: {PRUEBAS[n].__doc__.strip()}")
        try:
            PRUEBAS[n]()
            resultados[n] = "OK"
        except AssertionError as e:
            resultados[n] = f"FALLA: {e}"
        except Exception:
            resultados[n] = "ERROR:\n" + traceback.format_exc()
        print(f"    => {resultados[n]}")

    limpiar()

    print("\n=== RESUMEN ===")
    for n, r in resultados.items():
        print(f"  {n:>2}. {r.splitlines()[0]}")
    db.close()


if __name__ == "__main__":
    main()
