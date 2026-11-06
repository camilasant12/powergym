# app/services/aclaraciones.py
import os
import re

from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
from app.models.models import Aclaracion, EstadoAclaracion


def guardar_aclaracion(db: Session, telefono: str, mensaje_original: str,
                        pregunta_generada: str, reportado_por: str) -> Aclaracion:
    aclaracion = Aclaracion(
        telefono=telefono, mensaje_original=mensaje_original,
        pregunta_generada=pregunta_generada, reportado_por=reportado_por,
    )
    db.add(aclaracion)
    db.commit()
    db.refresh(aclaracion)
    return aclaracion


def hay_aclaracion_pendiente(db: Session, telefono: str) -> Aclaracion | None:
    return (
        db.query(Aclaracion)
        .filter_by(telefono=telefono, estado=EstadoAclaracion.PENDIENTE)
        .order_by(Aclaracion.timestamp.desc())
        .first()
    )


def resolver_aclaracion(db: Session, aclaracion_id: int, respuesta: str) -> Aclaracion:
    aclaracion = db.query(Aclaracion).filter_by(id=aclaracion_id).first()
    aclaracion.respuesta = respuesta
    aclaracion.estado = EstadoAclaracion.RESUELTA
    aclaracion.resuelto_timestamp = datetime.now(timezone.utc)
    db.commit()
    db.refresh(aclaracion)
    return aclaracion


def get_aclaraciones_pendientes_del_dia(db: Session) -> list[Aclaracion]:
    """Para el resumen diario -- todo lo que sigue sin resolver."""
    return (
        db.query(Aclaracion)
        .filter_by(estado=EstadoAclaracion.PENDIENTE)
        .order_by(Aclaracion.timestamp.asc())
        .all()
    )

def formatear_resumen_diario(aclaraciones: list) -> str:
    """Las dudas pendientes, cada una con su número (D12) para responderla sin ambigüedad."""
    if not aclaraciones:
        return "No hay dudas pendientes 🎉"
    lineas = [
        f"D{a.id} · {a.reportado_por}: \"{a.mensaje_original}\" → {a.pregunta_generada}"
        for a in aclaraciones
    ]
    return ("Dudas pendientes (responde con su número, ej: D12 50 mil mensualidad):\n"
            + "\n".join(lineas))


def preguntar_dudas() -> bool:
    """
    PREGUNTAR_DUDAS=true (por defecto): cuando un mensaje queda dudoso, el bot lo pregunta al momento
    en el grupo, con el número de la duda para responder "D12 <respuesta>". La duda además queda guardada.
    PREGUNTAR_DUDAS=false: modelo original, en silencio hasta el reporte de la noche.
    """
    return os.getenv("PREGUNTAR_DUDAS", "true").strip().lower() not in {"false", "0", "no", "off"}


def ventana_respuesta_minutos() -> int:
    """Tiempo (min) en que quien reportó puede contestar la pregunta sin escribir D<n>. Después, solo con D<n>."""
    try:
        return int(os.getenv("ACLARACION_VENTANA_MINUTOS", "10"))
    except ValueError:
        return 10


def formatear_preguntas(creadas: list) -> str:
    """El texto que el bot escribe en el grupo para dudas recién guardadas."""
    minutos = ventana_respuesta_minutos()
    if len(creadas) == 1:
        a = creadas[0]
        return (f"❓ D{a.id}: {a.pregunta_generada}\n"
                f"Responde aquí en los próximos {minutos} min; después, con D{a.id} <respuesta>")
    lineas = [f"D{a.id}: {a.pregunta_generada}" for a in creadas]
    return ("❓ Necesito aclarar:\n" + "\n".join(lineas)
            + f"\nResponde con su número, ej: D{creadas[0].id} <respuesta>")


def aclaracion_para_respuesta_implicita(db: Session, telefono: str,
                                        ahora: datetime | None = None) -> Aclaracion | None:
    """
    La duda a la que probablemente responde este mensaje SIN escribir D<n>: la única duda pendiente de
    esta persona preguntada hace menos de ACLARACION_VENTANA_MINUTOS. Con varias dudas abiertas no se
    adivina cuál (hay que escribir D<n>), y pasada la ventana tampoco: la duda sigue en el reporte.
    Solo aplica si el bot pregunta en el grupo (PREGUNTAR_DUDAS=true).
    """
    if not preguntar_dudas():
        return None
    ahora = ahora or datetime.now(timezone.utc)
    limite = ahora - timedelta(minutes=ventana_respuesta_minutos())

    def _utc(ts):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

    recientes = [
        a for a in db.query(Aclaracion).filter_by(telefono=telefono, estado=EstadoAclaracion.PENDIENTE).all()
        if _utc(a.timestamp) >= limite
    ]
    return recientes[0] if len(recientes) == 1 else None


def _normalizar(texto: str) -> str:
    return " ".join((texto or "").split()).casefold()


_NUMEROS_D = re.compile(r"\bD(\d+)\b")


def dudas_de_la_cita(db: Session, texto_citado: str | None) -> list[Aclaracion]:
    """
    Dudas ABIERTAS a las que responde alguien que citó un mensaje en WhatsApp:
      - si el citado trae números D<n> (la pregunta del bot): esas dudas;
      - si no, las dudas que salieron de ese mismo mensaje (se citó el reporte original).
    Vacía si el texto no corresponde a ninguna duda abierta.
    """
    if not texto_citado:
        return []
    abiertas = db.query(Aclaracion).filter_by(estado=EstadoAclaracion.PENDIENTE).order_by(Aclaracion.id).all()
    ids = {int(n) for n in _NUMEROS_D.findall(texto_citado)}
    if ids:
        return [a for a in abiertas if a.id in ids]
    objetivo = _normalizar(texto_citado)
    # una duda guarda solo el fragmento dudoso del reporte: basta con que esté dentro de lo citado
    return [a for a in abiertas if _normalizar(a.mensaje_original) and _normalizar(a.mensaje_original) in objetivo]


# Verbos de reporte: con uno de estos el mensaje es un reporte nuevo, no la respuesta a una pregunta.
_VERBOS_DE_REPORTE = re.compile(
    r"\b(pag[oó]|pagaron|pago|abon[oó]|abonaron|abono|debe|deben|deb[ií]a|deuda|compr[oó]|vend[ií]|vendieron|registr\w*)\b",
    re.IGNORECASE)


# Una pregunta ("¿Cuándo se le vence a Laura?") es una consulta nueva, no la respuesta a la duda
_PREGUNTA = re.compile(r"^\s*(?:cu[aá]ndo|cu[aá]nto|cu[aá]nta|cu[aá]ntos|qui[eé]n|qu[eé]|c[oó]mo|d[oó]nde|cu[aá]l|por\s+qu[eé])\b|\?",
                       re.IGNORECASE)

# "D26 resuelta", "D26 cerrar", "D26 ignorar": cerrar la duda a mano, sin registrar nada
_CIERRE_MANUAL = re.compile(
    r"^\s*(?:la\s+)?(?:duda\s+)?(?:resuelta|resuelto|cerrada|cerrar|cierra|ignorar|ignora|cancelar|cancela|descartar|descarta|"
    r"olvidar|olvida)(?:\s+(?:la\s+)?duda)?\s*[.!]?\s*$", re.IGNORECASE)


def es_cierre_manual(texto: str) -> bool:
    return bool(_CIERRE_MANUAL.match(texto or ""))


_RESPUESTA_CON_CONCEPTO = re.compile(
    r"^\s*(?:es\s+|fue\s+|era\s+)?(?:un\s+|una\s+)?(?:abono|pag[oó]|pago|deuda|debe)\b", re.IGNORECASE)


def parece_respuesta(texto: str) -> bool:
    """
    ¿Este mensaje (sin número de duda y sin cita) puede ser la respuesta a la pregunta del bot? Una
    respuesta es corta, de una línea y no cuenta un pago, abono o deuda: eso es un reporte nuevo.
    """
    t = (texto or "").strip()
    if not t or "\n" in t or len(t.split()) > 12 or _PREGUNTA.search(t):
        return False
    if _VERBOS_DE_REPORTE.search(t) is None:
        return True
    # «Abono a su deuda», «Pagó mensualidad», «Fue un abono»: empiezan con el concepto y no traen
    # montos ni un nombre antes: es la respuesta a «¿qué concepto?», no un reporte nuevo
    return bool(_RESPUESTA_CON_CONCEPTO.match(t)) and not re.search(r"\d", t)


def aclaraciones_para_respuesta_implicita(db: Session, telefono: str,
                                          ahora: datetime | None = None) -> list[Aclaracion]:
    """
    Dudas a las que probablemente responde un mensaje SIN D<n> ni cita: las abiertas de esta persona
    preguntadas dentro de la ventana: las del último reporte por el que el bot preguntó (una sola, o varias
    que salieron juntas). Si hay dudas de reportes anteriores abiertas, no se tocan.
    """
    if not preguntar_dudas():
        return []
    ahora = ahora or datetime.now(timezone.utc)
    limite = ahora - timedelta(minutes=ventana_respuesta_minutos())

    def _utc(ts):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

    recientes = sorted(
        (a for a in db.query(Aclaracion).filter_by(telefono=telefono, estado=EstadoAclaracion.PENDIENTE).all()
         if _utc(a.timestamp) >= limite),
        key=lambda a: a.id)
    # una respuesta sin número contesta la ÚLTIMA pregunta que hizo el bot: se toman las dudas del último
    # reporte (salieron juntas, con segundos de diferencia). Las de reportes anteriores se contestan con D<n> o citando.
    grupo: list[Aclaracion] = []
    for a in reversed(recientes):
        if grupo and (_utc(grupo[0].timestamp) - _utc(a.timestamp)) > timedelta(seconds=30):
            break
        grupo.insert(0, a)
    return grupo


# "D12 50 mil mensualidad" / "d12: 50 mil". Sin espacio entre la D y el número, para no
# confundirlo con charla normal.
_RESPUESTA_DUDA = re.compile(r"^\s*d(\d+)\b[\s:.,;\-–]*(.*)$", re.IGNORECASE | re.DOTALL)


def detectar_respuesta_duda(texto: str) -> tuple[int, str] | None:
    """(id de la duda, texto de la respuesta) si el mensaje empieza con D<número>; si no, None."""
    m = _RESPUESTA_DUDA.match(texto)
    return (int(m.group(1)), m.group(2).strip()) if m else None


def guardar_dudas(db: Session, telefono: str, dudas: list[dict], reportado_por: str,
                  mensaje_por_defecto: str | None = None) -> list[Aclaracion]:
    """
    Una Aclaracion por cada duda, para que cada una tenga su propio número y su propio estado.
    Cada duda guarda el fragmento del mensaje al que se refiere (texto_afectado); si no lo
    trae, el mensaje completo. Al responderla solo se reprocesa ese fragmento, no lo que
    ya quedó registrado.
    """
    return [
        guardar_aclaracion(
            db, telefono=telefono,
            mensaje_original=d.get("texto_afectado") or mensaje_por_defecto or d["pregunta"],
            pregunta_generada=d["pregunta"], reportado_por=reportado_por,
        )
        for d in dudas
    ]

def unir_preguntas(dudas: list[dict]) -> str:
    """Junta varias dudas de un mismo mensaje en una sola pregunta."""
    if len(dudas) == 1:
        return dudas[0]["pregunta"]
    return "Necesito aclarar:\n" + "\n".join(f"{i}) {d['pregunta']}" for i, d in enumerate(dudas, 1))