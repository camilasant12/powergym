# app/services/confirmaciones.py
import json
import os
import re
from decimal import Decimal
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session
from app.models.models import AccionPendiente, EstadoAccionPendiente
from app.services.agente_tools import describir_accion, ejecutar_tool
from app.services.aclaraciones import formatear_preguntas, guardar_dudas, preguntar_dudas

def confirmar_acciones() -> bool:
    """
    CONFIRMAR_ACCIONES=false: los mensajes claros se registran directo, sin pedir sí/no
    (el bot no escribe nada; queda en el reporte del día y se puede anular con 'anular P45').
    Por defecto (true) siempre se pide confirmación: apagarla es una decisión de María Camila
    cuando el modelo ya demostró que acierta con mensajes reales.
    """
    return os.getenv("CONFIRMAR_ACCIONES", "true").strip().lower() not in {"false", "0", "no", "off"}


PALABRAS_CONFIRMACION = {"si", "sí", "confirmo", "dale", "ok", "listo", "correcto"}
PALABRAS_RECHAZO = {"no", "cancela", "cancelar", "mal", "incorrecto"}

# Cuando el admin responde por OTRA persona usamos palabras más estrictas: en un grupo
# "ok" o "dale" son charla normal ("ok, entendido") y no deben registrar un pago ajeno.
PALABRAS_CONFIRMACION_ADMIN = {"si", "sí", "confirmo"}
PALABRAS_RECHAZO_ADMIN = {"no", "cancela", "cancelar"}


# Si la propuesta nació de responder una duda, aquí se guarda cuál: la duda solo se da por resuelta
# cuando la propuesta se confirma (si se rechaza, sigue pendiente).
MARCA_DUDA = "_duda"


def _sin_marca_de_duda(argumentos: dict) -> dict:
    return {k: v for k, v in argumentos.items() if k != MARCA_DUDA}


def _resolver_duda_de(db: Session, accion: AccionPendiente) -> None:
    duda = (accion.argumentos or {}).get(MARCA_DUDA)
    if duda:
        from app.services.aclaraciones import resolver_aclaracion
        from app.models.models import Aclaracion, EstadoAclaracion
        for id_duda in [duda["id"], *duda.get("otras", [])]:
            a = db.get(Aclaracion, id_duda)
            if a is not None and a.estado == EstadoAclaracion.PENDIENTE:
                resolver_aclaracion(db, id_duda, respuesta=duda.get("respuesta") or "")


def guardar_accion_pendiente(db: Session, telefono: str, tool: str, argumentos: dict,
                               mensaje_original: str, reportado_por: str) -> AccionPendiente:
    # Pueden convivir varias propuestas de la misma persona (3 reportes seguidos): cada una conserva su
    # texto y vence sola a los ACCION_PENDIENTE_MINUTOS. Un «sí» sin cita las confirma todas; con cita, una.
    accion = AccionPendiente(
        telefono=telefono, tool=tool, argumentos=argumentos,
        mensaje_original=mensaje_original, reportado_por=reportado_por,
    )
    db.add(accion)
    db.commit()
    db.refresh(accion)
    return accion


def minutos_vigencia() -> int:
    """Cuánto espera una propuesta el sí/no de quien la reportó (ACCION_PENDIENTE_MINUTOS, 30 por defecto)."""
    try:
        return int(os.getenv("ACCION_PENDIENTE_MINUTOS", "30"))
    except ValueError:
        return 30


def _utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def expirar_vencidas(db: Session, telefono: str, ahora: datetime | None = None) -> list[AccionPendiente]:
    """
    Marca EXPIRADA las propuestas de este número que llevan más de ACCION_PENDIENTE_MINUTOS esperando
    el sí/no, y las devuelve. Sin esto, un «ok» de charla horas después confirmaría un pago viejo.
    """
    ahora = ahora or datetime.now(timezone.utc)
    limite = ahora - timedelta(minutes=minutos_vigencia())
    vencidas = [
        a for a in db.query(AccionPendiente)
        .filter_by(telefono=telefono, estado=EstadoAccionPendiente.ESPERANDO_CONFIRMACION).all()
        if _utc(a.timestamp) < limite
    ]
    for a in vencidas:
        a.estado = EstadoAccionPendiente.EXPIRADA
    if vencidas:
        db.commit()
    return vencidas


def acciones_pendientes(db: Session, telefono: str, ahora: datetime | None = None) -> list[AccionPendiente]:
    """Las propuestas vigentes de este número, de la más vieja a la más nueva (las vencidas se descartan)."""
    expirar_vencidas(db, telefono, ahora)
    return (
        db.query(AccionPendiente)
        .filter_by(telefono=telefono, estado=EstadoAccionPendiente.ESPERANDO_CONFIRMACION)
        .order_by(AccionPendiente.id)
        .all()
    )


def hay_accion_pendiente(db: Session, telefono: str, ahora: datetime | None = None) -> AccionPendiente | None:
    """La propuesta vigente más reciente de este número, si la hay."""
    pendientes = acciones_pendientes(db, telefono, ahora)
    return pendientes[-1] if pendientes else None


def _normalizar(texto: str) -> str:
    return " ".join((texto or "").split()).casefold()


def _descripciones(db: Session, accion: AccionPendiente) -> list[str]:
    if accion.tool == "lote":
        return [describir_accion(a["tool"], a["argumentos"], db) for a in accion.argumentos["acciones"]]
    return [describir_accion(accion.tool, _sin_marca_de_duda(accion.argumentos), db)]


def acciones_de_la_cita(db: Session, telefono: str, texto_citado: str | None) -> list[AccionPendiente]:
    """
    Propuestas pendientes de esta persona a las que responde su mensaje cuando CITÓ otro mensaje en
    WhatsApp: el aviso del bot que la contiene, o el reporte original del que salió. Vacía si no coincide.
    """
    if not texto_citado:
        return []
    objetivo = _normalizar(texto_citado)
    encontradas = []
    for a in acciones_pendientes(db, telefono):
        if _normalizar(a.mensaje_original) == objetivo or any(_normalizar(d) in objetivo for d in _descripciones(db, a)):
            encontradas.append(a)
    return encontradas


def _dudas_abiertas_de(db: Session, accion: AccionPendiente) -> list:
    from app.models.models import Aclaracion, EstadoAclaracion
    ids = (accion.argumentos or {}).get("dudas_ids") or []
    abiertas = [db.get(Aclaracion, i) for i in ids]
    return [a for a in abiertas if a is not None and a.estado == EstadoAclaracion.PENDIENTE]


# «No, solo la mensualidad era de Camila»: un no que trae la corrección. Hace falta un signo después del
# «no» para no confundirlo con charla ("no entiendo", "no sé").
_RECHAZO_CON_CORRECCION = re.compile(r"^\s*no\s*[,.:;!\-–]+\s*(?P<correccion>\S.*)$", re.IGNORECASE | re.DOTALL)


def _describir_propuesta(db: Session, accion: AccionPendiente) -> str:
    if accion.tool == "lote":
        return "; ".join(describir_accion(a["tool"], a["argumentos"], db) for a in accion.argumentos["acciones"])
    return describir_accion(accion.tool, _sin_marca_de_duda(accion.argumentos), db)


def rechazar_con_correccion(db: Session, telefono: str, texto: str,
                            accion: AccionPendiente | None = None) -> str | None:
    """
    Si esta persona tiene una propuesta esperando sí/no y escribe «No, <corrección>»: la propuesta se
    cancela YA (que un «sí» posterior no confirme algo que ya corrigieron) y se devuelve el texto para
    reinterpretar: mensaje original + lo que se había entendido + la corrección. Sin corrección o sin
    propuesta pendiente, devuelve None y todo sigue como siempre.
    """
    m = _RECHAZO_CON_CORRECCION.match(texto)
    if not m:
        return None
    accion = accion or hay_accion_pendiente(db, telefono)
    if accion is None:
        return None
    if _dudas_abiertas_de(db, accion):
        # «No. cliente nueva» con una duda abierta de ESE reporte es la respuesta a la duda, no un rechazo
        return None
    descripcion = _describir_propuesta(db, accion)
    accion.estado = EstadoAccionPendiente.RECHAZADA
    db.commit()
    return (f"Mensaje original: \"{accion.mensaje_original}\"\n"
            f"Propuesta rechazada: {descripcion}\n"
            f"Corrección recibida: \"{m.group('correccion').strip()}\"")


def minutos_duplicado() -> int:
    """Cuánto cuenta una operación ya confirmada para reconocer una repetida (DUPLICADO_MINUTOS, 10 por defecto)."""
    try:
        return int(os.getenv("DUPLICADO_MINUTOS", "10"))
    except ValueError:
        return 10


# Lo que no define la operación: quién la reportó y las marcas internas de dudas. Dos personas que reportan el mismo
# pago (o la misma persona dos veces) son la MISMA operación.
_NO_DEFINE_LA_OPERACION = {MARCA_DUDA, "dudas", "dudas_ids", "reportado_por"}


def _firma(tool: str, argumentos: dict) -> str:
    limpio = {k: v for k, v in (argumentos or {}).items() if k not in _NO_DEFINE_LA_OPERACION}
    return json.dumps([tool, limpio], sort_keys=True, default=str, ensure_ascii=False)


def _operaciones_de(accion: AccionPendiente) -> list[tuple[str, dict]]:
    if accion.tool == "lote":
        return [(a["tool"], a["argumentos"]) for a in accion.argumentos.get("acciones", [])]
    return [(accion.tool, accion.argumentos)]


def operacion_repetida(db: Session, tool: str, argumentos: dict, excepto_id: int | None = None,
                       ahora: datetime | None = None) -> AccionPendiente | None:
    """
    La propuesta ya CONFIRMADA hace poco con exactamente esta misma operación (mismo cliente, monto, método, concepto…),
    o None. Evita registrar dos veces lo mismo cuando dos propuestas iguales esperaban el sí (un reporte repetido,
    dos personas reportando lo mismo) y un solo «sí» las confirma a las dos.
    """
    ahora = ahora or datetime.now(timezone.utc)
    limite = ahora - timedelta(minutes=minutos_duplicado())
    firma = _firma(tool, argumentos)
    recientes = (
        db.query(AccionPendiente)
        .filter(AccionPendiente.estado == EstadoAccionPendiente.CONFIRMADA, AccionPendiente.timestamp >= limite)
        .order_by(AccionPendiente.id.desc())
        .all()
    )
    for otra in recientes:
        if otra.id == excepto_id:
            continue
        if any(_firma(t, a) == firma for t, a in _operaciones_de(otra)):
            return otra
    return None


def _confirmar_una(db: Session, accion: AccionPendiente, telefono: str) -> dict:
    if accion.tool == "lote":
        return _ejecutar_lote(db, accion, telefono)

    accion_id = accion.id
    if operacion_repetida(db, accion.tool, accion.argumentos, excepto_id=accion_id):
        accion.estado = EstadoAccionPendiente.EXPIRADA     # descartada: no se repite
        db.commit()
        _resolver_duda_de(db, accion)                       # la duda de la que salió ya quedó atendida
        return {"tipo": "ejecutada", "duplicada": True, "resultado": {"duplicada": True},
                "mensaje_bot": "↩️ Ya había registrado exactamente esto hace un momento: no lo repetí."}
    try:
        resultado = ejecutar_tool(
            db, accion.tool, _sin_marca_de_duda(accion.argumentos), mensaje_original=accion.mensaje_original
        )
    except Exception as e:
        # Si no se pudo registrar, hay que decirlo: el webhook traga los ValueError como
        # "ignored" y el equipo creería que el pago quedó. La acción se descarta para que
        # un "ok" posterior no la reintente por sorpresa.
        db.rollback()
        fallida = db.get(AccionPendiente, accion_id)
        fallida.estado = EstadoAccionPendiente.EXPIRADA
        db.commit()
        return {"tipo": "error", "mensaje_bot": (
            f"⚠️ No pude registrar eso ({e}). Repórtalo de nuevo o corrígelo en el dashboard.")}
    accion.estado = EstadoAccionPendiente.CONFIRMADA
    db.commit()
    _resolver_duda_de(db, accion)
    r = {"tipo": "ejecutada", "resultado": resultado}
    if accion.tool == "pagar_deuda":
        r["mensaje_bot"] = _mensaje_pago_deuda(db, accion.argumentos, resultado)
    return r


def _mensaje_pago_deuda(db: Session, argumentos: dict, resultado: dict) -> str:
    """'✅ Registrado.' + cuánto le queda debiendo a la persona (o que ya no debe nada)."""
    from app.services.gym import nombre_cliente
    try:
        saldo = Decimal(str(resultado.get("saldo_restante")))
    except Exception:
        return "✅ Registrado."
    nombre = nombre_cliente(db, argumentos.get("cliente_id")) or "Esa persona"
    if saldo <= 0:
        return f"✅ Registrado. {nombre} ya no debe nada."
    return f"✅ Registrado. {nombre} queda debiendo ${int(saldo):,}".replace(",", ".") + "."


def _rechazar_una(db: Session, accion: AccionPendiente) -> dict:
    accion.estado = EstadoAccionPendiente.RECHAZADA
    db.commit()
    # las dudas que esta propuesta trajo aparte ya no tienen sentido: el reporte se descartó
    from app.services.aclaraciones import resolver_aclaracion
    for duda in _dudas_abiertas_de(db, accion):
        resolver_aclaracion(db, duda.id, respuesta="(propuesta rechazada)")
    # la duda de la que salió esta propuesta NO se da por resuelta: sigue pendiente
    duda = (accion.argumentos or {}).get(MARCA_DUDA)
    return {"tipo": "rechazada", "duda_id": duda["id"] if duda else None}


def _confirmar_varias(db: Session, acciones: list[AccionPendiente], telefono: str) -> dict:
    """Un «sí» a varias propuestas pendientes: se confirman todas, en orden, y se responde con un solo resumen."""
    lineas, resultados = [], []
    registradas = fallidas = repetidas = 0
    for accion in acciones:
        descripcion = "; ".join(_descripciones(db, accion))     # antes de ejecutar: después puede cambiar
        r = _confirmar_una(db, accion, telefono)
        if r["tipo"] == "error":
            fallidas += 1
            lineas.append(f"⚠️ {descripcion}: {r['mensaje_bot']}")
            continue
        resultados.append(r["resultado"])
        if r.get("duplicada"):
            repetidas += 1
            lineas.append(f"↩️ {descripcion}: ya estaba registrado, no lo repetí")
        elif accion.tool == "lote":
            registradas += r["registradas"]
            fallidas += r["fallidas"]
            lineas.append(r["mensaje_bot"])
        else:
            registradas += 1
            lineas.append(f"✅ {descripcion}")
    encabezado = (f"Listo: {registradas} operaciones registradas." if registradas or not repetidas
                  else "Ya estaba registrado: no repetí nada.")
    return {"tipo": "ejecutada", "resultado": resultados, "registradas": registradas, "fallidas": fallidas,
            "mensaje_bot": encabezado + "\n" + "\n".join(lineas)}


def procesar_respuesta_confirmacion(db: Session, telefono: str, texto: str,
                                    accion: AccionPendiente | None = None,
                                    acciones: list[AccionPendiente] | None = None) -> dict:
    """
    Se llama SOLO cuando ya se confirmó que hay una acción pendiente para este
    número. Interpreta la respuesta como sí/no y actúa en consecuencia.
    `accion` solo se pasa cuando el admin responde por otra persona (ver abajo).
    `acciones`: las propuestas a las que se refiere (cuando citó una); sin eso, todas las vigentes de esta persona.
    """
    if accion is not None:
        lista = [accion]
    else:
        lista = list(acciones) if acciones else acciones_pendientes(db, telefono)
    if not lista:
        return {"tipo": "no_es_respuesta"}
    texto_normalizado = texto.strip().lower()

    if texto_normalizado in PALABRAS_CONFIRMACION:
        if len(lista) == 1:
            return _confirmar_una(db, lista[0], telefono)
        return _confirmar_varias(db, lista, telefono)

    elif texto_normalizado in PALABRAS_RECHAZO:
        resultados = [_rechazar_una(db, a) for a in lista]
        duda_id = next((r["duda_id"] for r in resultados if r["duda_id"]), None)
        return {"tipo": "rechazada", "duda_id": duda_id, "cantidad": len(lista)}

    else:
        # No fue ni sí ni no -- probablemente es una corrección o un mensaje nuevo,
        # no una respuesta a la confirmación. La dejamos pendiente y tratamos esto
        # como un mensaje nuevo normal.
        return {"tipo": "no_es_respuesta"}


def acciones_pendientes_de_otros(db: Session, telefono_admin: str,
                                 ahora: datetime | None = None) -> list[AccionPendiente]:
    """
    Acciones de OTRAS personas que siguen esperando confirmación y son recientes.
    Solo las recientes: una pendiente de la mañana no debe poder confirmarse de noche
    con un "sí" suelto. La ventana se configura con CONFIRMACION_ADMIN_MINUTOS (60 por defecto).
    """
    ahora = ahora or datetime.now(timezone.utc)
    limite = ahora - timedelta(minutes=int(os.getenv("CONFIRMACION_ADMIN_MINUTOS", "60")))
    return (
        db.query(AccionPendiente)
        .filter(
            AccionPendiente.estado == EstadoAccionPendiente.ESPERANDO_CONFIRMACION,
            AccionPendiente.telefono != telefono_admin,
            AccionPendiente.timestamp >= limite,
        )
        .order_by(AccionPendiente.timestamp.desc())
        .all()
    )


def procesar_confirmacion_admin(db: Session, telefono_admin: str, texto: str,
                                ahora: datetime | None = None) -> dict:
    """
    El admin (Betty) confirma o cancela lo que reportó otra persona. Solo actúa si:
      - dijo una palabra explícita (sí / confirmo / no / cancela), y
      - hay UNA sola acción reciente de otro esperando confirmación.
    Con varias no adivina cuál: avisa. Todo lo demás se trata como mensaje normal.
    """
    t = texto.strip().lower()
    if t not in PALABRAS_CONFIRMACION_ADMIN | PALABRAS_RECHAZO_ADMIN:
        return {"tipo": "no_es_respuesta"}

    pendientes = acciones_pendientes_de_otros(db, telefono_admin, ahora=ahora)
    if not pendientes:
        return {"tipo": "no_es_respuesta"}
    if len(pendientes) > 1:
        quienes = ", ".join(sorted({p.reportado_por for p in pendientes}))
        return {"tipo": "varias_pendientes", "mensaje_bot": (
            f"Hay {len(pendientes)} acciones esperando confirmación ({quienes}). "
            "Que cada quien confirme la suya desde su teléfono."
        )}

    accion = pendientes[0]
    # se resuelve a nombre del dueño de la acción (su teléfono), no del admin
    return procesar_respuesta_confirmacion(db, accion.telefono, texto, accion=accion)


def _ejecutar_lote(db: Session, accion: AccionPendiente, telefono: str) -> dict:
    # Reclamamos la acción ANTES de ejecutar: si llega un segundo "sí" (reintento
    # del webhook), hay_accion_pendiente ya no la encuentra y no se duplica nada.
    accion.estado = EstadoAccionPendiente.CONFIRMADA
    db.commit()

    resultados = []
    for item in accion.argumentos["acciones"]:
        if operacion_repetida(db, item["tool"], item["argumentos"], excepto_id=accion.id):
            resultados.append({"tool": item["tool"], "ok": True, "duplicada": True, "resultado": {"duplicada": True}})
            continue
        try:
            r = ejecutar_tool(db, item["tool"], item["argumentos"], mensaje_original=accion.mensaje_original)
            resultados.append({"tool": item["tool"], "ok": True, "resultado": r})
        except Exception as e:
            db.rollback()   # un ítem que falla no arrastra a los demás
            resultados.append({"tool": item["tool"], "ok": False, "error": str(e)})

    repetidas = sum(1 for r in resultados if r.get("duplicada"))
    registradas = sum(r["ok"] for r in resultados) - repetidas
    if registradas or repetidas:
        _resolver_duda_de(db, accion)      # si todo falló, la duda de la que salió sigue pendiente
    dudas = accion.argumentos.get("dudas", [])
    partes = [f"Listo: {registradas} operaciones registradas."]
    if repetidas:
        partes.append(f"↩️ {repetidas} ya {'estaba registrada' if repetidas == 1 else 'estaban registradas'}: no {'la' if repetidas == 1 else 'las'} repetí.")
    abiertas = _dudas_abiertas_de(db, accion)      # las que se mostraron junto con la propuesta
    if abiertas:
        partes.append("Siguen abiertas: " + ", ".join(f"D{a.id}" for a in abiertas) + ".")
    fallidas = [r for r in resultados if not r["ok"]]
    if fallidas:
        partes.append(f"No pude registrar {len(fallidas)}: " + "; ".join(f"{r['tool']} ({r['error']})" for r in fallidas))
    ids_dudas = []
    if dudas:
        # cada duda queda como su propia Aclaracion (con su número D12) y no se pregunta en el
        # grupo: va al reporte de la noche. Solo guarda el fragmento dudoso, para que al
        # responder no se vuelvan a proponer operaciones que ya quedaron registradas.
        creadas = guardar_dudas(db, telefono=telefono, dudas=dudas, reportado_por=accion.reportado_por)
        ids_dudas = [a.id for a in creadas]
        etiquetas = ", ".join(f"D{i}" for i in ids_dudas)
        if preguntar_dudas():
            # igual que cualquier duda: se pregunta al momento y se puede contestar sin número unos minutos
            partes.append("\n" + formatear_preguntas(creadas))
        else:
            partes.append(f"Quedan {len(ids_dudas)} {'duda' if len(ids_dudas) == 1 else 'dudas'} "
                          f"para el reporte de la noche ({etiquetas}).")
    return {"tipo": "ejecutada", "resultado": resultados, "mensaje_bot": " ".join(partes),
            "fallidas": len(fallidas), "registradas": registradas, "dudas_ids": ids_dudas}